//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
	"github.com/lib/pq"
)

// scriptedRelayDeliverer returns one scripted error per delivery call, then
// reports success for every subsequent call.
type scriptedRelayDeliverer struct {
	mu    sync.Mutex
	errs  []error
	calls int
}

func (d *scriptedRelayDeliverer) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	return d.DeliverWithTombstoneFence(ctx, row, evidenceoutbox.TombstoneFence{})
}

func (d *scriptedRelayDeliverer) DeliverWithTombstoneFence(
	_ context.Context, _ evidenceoutbox.OutboxRow, _ evidenceoutbox.TombstoneFence,
) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	idx := d.calls
	d.calls++
	if idx < len(d.errs) {
		return d.errs[idx]
	}
	return nil
}

// cleanupObligationFixture bundles the seeded tenant, persisted outbox row, and
// role-pinned relay pool used by the cleanup-obligation integration tests.
type cleanupObligationFixture struct {
	t       *testing.T
	ctx     context.Context
	admin   *sql.DB
	pinned  *sql.DB
	orgID   uuid.UUID
	agentID uuid.UUID
	rowID   uuid.UUID
}

func newCleanupObligationFixture(t *testing.T, slug string) *cleanupObligationFixture {
	t.Helper()
	ctx := context.Background()
	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, slug)
	pinned, err := relayfence.OpenDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	persisted, err := store.PersistRun(ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		t.Fatalf("persist run: %v", err)
	}
	return &cleanupObligationFixture{
		t: t, ctx: ctx, admin: admin, pinned: pinned,
		orgID: orgID, agentID: agentID,
		rowID: requireSingleOutboxID(t, persisted),
	}
}

func (f *cleanupObligationFixture) newScriptedRelay(
	scripted *scriptedRelayDeliverer, maxAttempts int,
) *evidenceoutbox.Relay {
	f.t.Helper()
	relay, err := evidenceoutbox.NewRelay(f.pinned, scripted, evidenceoutbox.RelayConfig{
		BatchSize:   1,
		MaxAttempts: maxAttempts,
		Allowlist:   relayAllowlist(f.orgID, f.agentID),
	})
	if err != nil {
		f.t.Fatal(err)
	}
	return relay
}

func (f *cleanupObligationFixture) requireBatch(
	relay *evidenceoutbox.Relay, want evidenceoutbox.RelayBatchResult, label string,
) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, relay, label)
	requireRelayBatch(f.t, batch, want)
}

// poisonRowExpectation is the expected persisted state of a terminally poisoned
// cleanup-obligation row.
type poisonRowExpectation struct {
	attempts  int
	lastError string
	cleanup   bool
}

// rowStateExpectation is the shared persisted-row expectation for the
// cleanup-obligation status/last_error/cleanup-flag assertions.
type rowStateExpectation struct {
	status    string
	attempts  int
	lastError string
	cleanup   bool
}

func (f *cleanupObligationFixture) requireRowState(want rowStateExpectation) outboxRowState {
	f.t.Helper()
	state := requireOutboxState(f.t, f.admin, f.rowID, outboxStateExpectation{
		status: want.status, attempts: want.attempts, checkAttempts: true,
	})
	if state.lastError != want.lastError {
		f.t.Fatalf("last_error=%q want %q", state.lastError, want.lastError)
	}
	requireCleanupPending(f.t, f.admin, f.rowID, want.cleanup)
	return state
}

func (f *cleanupObligationFixture) requireFailedCleanupRow(
	wantAttempts int, wantLastError string,
) outboxRowState {
	f.t.Helper()
	return f.requireRowState(rowStateExpectation{
		status: "failed", attempts: wantAttempts, lastError: wantLastError, cleanup: true,
	})
}

func (f *cleanupObligationFixture) requirePoisonRow(want poisonRowExpectation) outboxRowState {
	f.t.Helper()
	return f.requireRowState(rowStateExpectation{
		status: "poison", attempts: want.attempts, lastError: want.lastError, cleanup: want.cleanup,
	})
}

func (f *cleanupObligationFixture) setRowInFlight() {
	f.t.Helper()
	if _, err := f.admin.ExecContext(f.ctx, `
		UPDATE ibex_core.evidence_outbox
		SET delivery_status = 'in_flight', claimed_at = NOW()
		WHERE id = $1`, f.rowID); err != nil {
		f.t.Fatalf("set row in_flight: %v", err)
	}
}

func readOutboxCleanupPending(t *testing.T, admin *sql.DB, id uuid.UUID) bool {
	t.Helper()
	var pending bool
	if err := admin.QueryRowContext(context.Background(),
		`SELECT projection_cleanup_pending FROM ibex_core.evidence_outbox WHERE id = $1`, id).
		Scan(&pending); err != nil {
		t.Fatalf("read projection_cleanup_pending id=%s: %v", id, err)
	}
	return pending
}

func requireCleanupPending(t *testing.T, admin *sql.DB, id uuid.UUID, want bool) {
	t.Helper()
	if got := readOutboxCleanupPending(t, admin, id); got != want {
		t.Fatalf("projection_cleanup_pending=%v want %v id=%s", got, want, id)
	}
}

// markFailureCall binds one direct evidence_outbox_mark_failure invocation with
// an explicit allowlist tuple.
type markFailureCall struct {
	id       uuid.UUID
	orgID    uuid.UUID
	agentID  uuid.UUID
	attempts int
	status   string
	errText  string
	cleanup  bool
}

func callMarkFailure(t *testing.T, db *sql.DB, c markFailureCall) int64 {
	t.Helper()
	var n int64
	if err := db.QueryRowContext(context.Background(),
		`SELECT ibex_core.evidence_outbox_mark_failure($1, $2, $3, $4, $5, $6, $7, $8)`,
		c.id, c.attempts, c.status, c.errText, 1, c.cleanup,
		pq.Array([]string{c.orgID.String()}), pq.Array([]string{c.agentID.String()}),
	).Scan(&n); err != nil {
		t.Fatalf("call mark_failure id=%s: %v", c.id, err)
	}
	return n
}

// TestIntegration_RelayCleanupObligationRetriesThenPoisons drives the durable
// cleanup obligation through a real PostgreSQL relay: a pending cleanup keeps
// retrying at and past MaxAttempts even when a later transient error overwrites
// last_error, and a terminal tombstone decision finally poisons and clears it.
func TestIntegration_RelayCleanupObligationRetriesThenPoisons(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-cleanup-lifecycle")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	sinkDownErr := errors.New("sink down")
	tombstoneErr := fmt.Errorf("fence: %w", evidenceoutbox.ErrTombstonedResource)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, sinkDownErr, sinkDownErr, tombstoneErr}}
	relay := f.newScriptedRelay(scripted, 2)

	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	state := f.requireFailedCleanupRow(1, cleanupErr.Error())
	requireContains(t, state.lastError, "projection cleanup pending")

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "sink down at ceiling")
	f.requireFailedCleanupRow(2, sinkDownErr.Error())

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "sink down past ceiling")
	f.requireFailedCleanupRow(3, sinkDownErr.Error())

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{Claimed: 1, Poisoned: 1}, "tombstoned")
	f.requirePoisonRow(poisonRowExpectation{
		attempts: 4, lastError: tombstoneErr.Error(), cleanup: false,
	})

	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{}, "post poison")
}

// TestIntegration_RelayCleanupObligationClearedOnDelivery verifies a later
// successful delivery clears the durable cleanup flag and last_error.
func TestIntegration_RelayCleanupObligationClearedOnDelivery(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-cleanup-delivered")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, nil}}
	relay := f.newScriptedRelay(scripted, 2)

	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1}, "deliver after cleanup")
	state := requireOutboxState(t, f.admin, f.rowID, outboxStateExpectation{
		status: "delivered", attempts: 2, checkAttempts: true,
	})
	if state.lastError != "" {
		t.Fatalf("delivered last_error=%q want empty", state.lastError)
	}
	requireCleanupPending(t, f.admin, f.rowID, false)
}

// TestIntegration_RelayCleanupObligationRetainedOnPermanentFailure verifies a
// permanent delivery failure still poisons immediately while preserving the
// previously recorded cleanup obligation.
func TestIntegration_RelayCleanupObligationRetainedOnPermanentFailure(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-cleanup-permanent")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	unsupportedErr := fmt.Errorf("fence: %w", evidenceoutbox.ErrUnsupportedFenceResource)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, unsupportedErr}}
	relay := f.newScriptedRelay(scripted, 5)

	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Poisoned: 1, CleanupPending: 1,
	}, "unsupported fence")
	f.requirePoisonRow(poisonRowExpectation{
		attempts: 2, lastError: unsupportedErr.Error(), cleanup: true,
	})
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{}, "post poison")
}

// TestIntegration_RelayCleanupObligationScopedByAllowlist verifies the filtered
// PostgreSQL mark_failure helper cannot change a row's status, flag, or error
// when called with a wrong org or wrong agent allowlist tuple.
func TestIntegration_RelayCleanupObligationScopedByAllowlist(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-cleanup-allowlist")
	otherOrg, otherAgent, _ := relaytest.SeedOrgWithSession(t, f.admin, "relay-cleanup-other")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr}}
	relay := f.newScriptedRelay(scripted, 5)

	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())
	f.setRowInFlight()

	cases := []struct {
		name    string
		orgID   uuid.UUID
		agentID uuid.UUID
	}{
		{name: "wrong-org", orgID: otherOrg, agentID: f.agentID},
		{name: "wrong-agent", orgID: f.orgID, agentID: otherAgent},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			n := callMarkFailure(t, f.pinned, markFailureCall{
				id: f.rowID, orgID: tc.orgID, agentID: tc.agentID,
				attempts: 1, status: "poison", errText: "allowlist escalation", cleanup: false,
			})
			if n != 0 {
				t.Fatalf("mark_failure affected=%d want 0", n)
			}
			state := requireOutboxState(t, f.admin, f.rowID, outboxStateExpectation{
				status: "in_flight", attempts: 1, checkAttempts: true,
			})
			if state.lastError != cleanupErr.Error() {
				t.Fatalf("last_error=%q want unchanged %q", state.lastError, cleanupErr.Error())
			}
			requireCleanupPending(t, f.admin, f.rowID, true)
		})
	}
}
