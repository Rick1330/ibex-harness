//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// firstRowAckBumpDeliverer simulates a stale acknowledgement on the first row
// it sees: it bumps that row's attempts out from under the relay's
// mark_delivered call, while later rows deliver normally.
type firstRowAckBumpDeliverer struct {
	admin   *sql.DB
	mu      sync.Mutex
	bumped  bool
	firstID uuid.UUID
	calls   int
}

func (d *firstRowAckBumpDeliverer) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	return d.DeliverWithTombstoneFence(ctx, row, evidenceoutbox.TombstoneFence{})
}

func (d *firstRowAckBumpDeliverer) DeliverWithTombstoneFence(
	ctx context.Context, row evidenceoutbox.OutboxRow, _ evidenceoutbox.TombstoneFence,
) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.calls++
	if d.bumped {
		return nil
	}
	d.bumped = true
	d.firstID = row.ID
	_, err := d.admin.ExecContext(ctx, `
		UPDATE ibex_core.evidence_outbox
		SET attempts = attempts + 1
		WHERE id = $1 AND delivery_status = 'in_flight'`, row.ID)
	return err
}

func (d *firstRowAckBumpDeliverer) snapshot() (uuid.UUID, int) {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.firstID, d.calls
}

// twoRowScope is the tenant/run identity for the per-row isolation fixture.
type twoRowScope struct {
	store     *evidenceoutbox.Store
	orgID     uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

func persistTwoFencedRows(t *testing.T, ctx context.Context, scope twoRowScope) []uuid.UUID {
	t.Helper()
	rowIDs := make([]uuid.UUID, 0, 2)
	for i := 0; i < 2; i++ {
		persisted, err := scope.store.PersistRun(ctx,
			fencedRunInput(scope.orgID, scope.agentID, scope.sessionID, 1))
		if err != nil {
			t.Fatalf("persist run %d: %v", i, err)
		}
		rowIDs = append(rowIDs, requireSingleOutboxID(t, persisted))
	}
	return rowIDs
}

func otherRowID(t *testing.T, rows []uuid.UUID, first uuid.UUID) uuid.UUID {
	t.Helper()
	if len(rows) != 2 {
		t.Fatalf("rows=%d want 2", len(rows))
	}
	if rows[0] == first {
		return rows[1]
	}
	if rows[1] == first {
		return rows[0]
	}
	t.Fatalf("first row id %s not in persisted rows %v", first, rows)
	return uuid.Nil
}

func backdateOutboxClaimedAt(t *testing.T, admin *sql.DB, id uuid.UUID) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(),
		`UPDATE ibex_core.evidence_outbox SET claimed_at = NOW() - INTERVAL '1 hour' WHERE id = $1`,
		id); err != nil {
		t.Fatalf("backdate claimed_at: %v", err)
	}
}

// TestIntegration_RelayProcessBatch_PerRowAckIsolation verifies one row's stale
// acknowledgement fails its ack without poisoning it or blocking the remaining
// row in the same batch, and that RecoverInFlight later replays it exactly once.
func TestIntegration_RelayProcessBatch_PerRowAckIsolation(t *testing.T) {
	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, "relay-row-isolation")
	ctx := context.Background()
	pinned, err := openRelayDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("openRelayDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	rowIDs := persistTwoFencedRows(t, ctx, twoRowScope{
		store: store, orgID: orgID, agentID: agentID, sessionID: sessionID,
	})

	deliverer := &firstRowAckBumpDeliverer{admin: admin}
	relay, err := evidenceoutbox.NewRelay(pinned, deliverer, evidenceoutbox.RelayConfig{
		BatchSize: 2, MaxAttempts: 5, Allowlist: relayAllowlist(orgID, agentID),
	})
	if err != nil {
		t.Fatal(err)
	}

	batch, err := relay.ProcessBatch(ctx)
	if err == nil || !strings.Contains(err.Error(), "stale claim") {
		t.Fatalf("first ProcessBatch err=%v want stale claim", err)
	}
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 2, Delivered: 1})
	firstID, calls := deliverer.snapshot()
	if calls != 2 {
		t.Fatalf("deliverer calls=%d want 2", calls)
	}
	otherID := otherRowID(t, rowIDs, firstID)
	requireOutboxState(t, admin, firstID, outboxStateExpectation{
		status: "in_flight", attempts: 2, checkAttempts: true,
	})
	requireOutboxState(t, admin, otherID, outboxStateExpectation{
		status: "delivered", attempts: 1, checkAttempts: true,
	})

	assertNoImmediateReclaim(t, ctx, relay)

	backdateOutboxClaimedAt(t, admin, firstID)
	recovered, err := relay.RecoverInFlight(ctx, time.Nanosecond)
	if err != nil || recovered != 1 {
		t.Fatalf("RecoverInFlight recovered=%d err=%v want 1, nil", recovered, err)
	}
	batch, err = relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("replay ProcessBatch: %v", err)
	}
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1})
	requireOutboxState(t, admin, firstID, outboxStateExpectation{
		status: "delivered", attempts: 3, checkAttempts: true,
	})
	requireOutboxState(t, admin, otherID, outboxStateExpectation{
		status: "delivered", attempts: 1, checkAttempts: true,
	})
	if _, replayCalls := deliverer.snapshot(); replayCalls != 3 {
		t.Fatalf("deliverer calls=%d want 3", replayCalls)
	}
}

func assertNoImmediateReclaim(t *testing.T, ctx context.Context, relay *evidenceoutbox.Relay) {
	t.Helper()
	batch, err := relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("third ProcessBatch: %v", err)
	}
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{})
}
