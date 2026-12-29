//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"fmt"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// TestIntegration_RelayClaimOrdering exercises the claim ordering contract
// (available_at primary, created_at secondary) with BatchSize=1 so the
// per-batch intra-order is deterministic. The allowlist excludes tenant B so
// its earlier-available row must never be claimed.
func TestIntegration_RelayClaimOrdering(t *testing.T) {
	f := newClaimOrderFixture(t)
	wantOrder := []uuid.UUID{f.rowY, f.rowX, f.rowZ}
	for i, wantID := range wantOrder {
		f.requireDeliveredInOrder(wantID, i)
	}
	f.requireNoFurtherClaims()
}

type claimOrderFixture struct {
	t         *testing.T
	ctx       context.Context
	h         *relayHarness
	rowY      uuid.UUID
	rowX      uuid.UUID
	rowZ      uuid.UUID
	rowFuture uuid.UUID
	rowOther  uuid.UUID
}

func newClaimOrderHarness(t *testing.T, admin *sql.DB, orgID, agentID uuid.UUID) *relayHarness {
	t.Helper()
	ctx := context.Background()
	pinned, err := relayfence.OpenDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	checker, err := relayfence.NewSessionFenceChecker(pinned, ibexmetrics.NewRelay("relay-order"))
	if err != nil {
		t.Fatal(err)
	}
	recorder := &recordingFencedDeliverer{checker: checker}
	relay, err := evidenceoutbox.NewRelay(pinned, integrationFencedDeliverer{inner: recorder},
		evidenceoutbox.RelayConfig{BatchSize: 1, MaxAttempts: 3, Allowlist: relayAllowlist(orgID, agentID)})
	if err != nil {
		t.Fatal(err)
	}
	return &relayHarness{admin: admin, pinned: pinned, store: store, relay: relay, recorder: recorder}
}

func persistRunID(
	t *testing.T, ctx context.Context, h *relayHarness, target relayRunTarget,
) uuid.UUID {
	t.Helper()
	return requireSingleOutboxID(t, h.persistFencedRun(t, ctx, target))
}

func newClaimOrderFixture(t *testing.T) *claimOrderFixture {
	t.Helper()
	admin := relaytest.OpenMigratedDB(t)
	ctx := context.Background()
	orgA, agentA, sessionA := relaytest.SeedOrgWithSession(t, admin, "relay-order-a")
	orgB, agentB, sessionB := relaytest.SeedOrgWithSession(t, admin, "relay-order-b")
	h := newClaimOrderHarness(t, admin, orgA, agentA)

	targetA := relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA}
	targetB := relayRunTarget{orgID: orgB, agentID: agentB, sessionID: sessionB}
	f := &claimOrderFixture{t: t, ctx: ctx, h: h}
	f.rowY = persistRunID(t, ctx, h, targetA)
	f.rowX = persistRunID(t, ctx, h, targetA)
	f.rowZ = persistRunID(t, ctx, h, targetA)
	f.rowFuture = persistRunID(t, ctx, h, targetA)
	f.rowOther = persistRunID(t, ctx, h, targetB)
	f.applyTimestamps()
	return f
}

func (f *claimOrderFixture) applyTimestamps() {
	// Primary key available_at, secondary key created_at. Z has the oldest
	// created_at but a later available_at than Y/X; Y and X share one exact
	// base timestamp for available_at and Y has the earlier created_at.
	// OtherTenant sorts first by available_at but is outside the allowlist.
	setter := outboxTimestampSetter{t: f.t, admin: f.h.admin, base: readDatabaseNow(f.t, f.h.admin)}
	setter.set(f.rowY, outboxTimestampShift{available: -2 * time.Hour, created: -4 * time.Hour})
	setter.set(f.rowX, outboxTimestampShift{available: -2 * time.Hour, created: -3 * time.Hour})
	setter.set(f.rowZ, outboxTimestampShift{available: -1 * time.Hour, created: -5 * time.Hour})
	setter.set(f.rowFuture, outboxTimestampShift{available: 1 * time.Hour, created: -6 * time.Hour})
	setter.set(f.rowOther, outboxTimestampShift{available: -5 * time.Hour, created: -6 * time.Hour})
	f.requireEqualAvailableAt()
}

type outboxTimestampSetter struct {
	t     *testing.T
	admin *sql.DB
	base  time.Time
}

func (s outboxTimestampSetter) set(id uuid.UUID, shift outboxTimestampShift) {
	s.t.Helper()
	_, err := s.admin.ExecContext(context.Background(), `
		UPDATE ibex_core.evidence_outbox
		SET available_at = $2, created_at = $3
		WHERE id = $1`,
		id, s.base.Add(shift.available), s.base.Add(shift.created))
	if err != nil {
		s.t.Fatalf("set outbox timestamps id=%s: %v", id, err)
	}
}

func (f *claimOrderFixture) requireEqualAvailableAt() {
	f.t.Helper()
	y := readOutboxState(f.t, f.h.admin, f.rowY).availableAt
	x := readOutboxState(f.t, f.h.admin, f.rowX).availableAt
	if !y.Equal(x) {
		f.t.Fatalf("Y available_at=%s, X available_at=%s; want exact equality", y, x)
	}
}

func (f *claimOrderFixture) requireDeliveredInOrder(wantID uuid.UUID, index int) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, f.h.relay,
		fmt.Sprintf("process batch %d", index+1))
	requireRelayBatch(f.t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1})
	delivered := f.h.recorder.delivered()
	if len(delivered) != index+1 {
		f.t.Fatalf("delivered rows=%v, want %d", delivered, index+1)
	}
	if got := delivered[index]; got != wantID.String() {
		f.t.Fatalf("delivered[%d]=%s want %s (full order=%v)", index, got, wantID, delivered)
	}
}

func (f *claimOrderFixture) requireNoFurtherClaims() {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, f.h.relay, "fourth process batch")
	if batch != (evidenceoutbox.RelayBatchResult{}) {
		f.t.Fatalf("fourth batch = %+v, want empty (Future unavailable, OtherTenant disallowed)", batch)
	}
	for _, id := range []uuid.UUID{f.rowFuture, f.rowOther} {
		requireOutboxState(f.t, f.h.admin, id, outboxStateExpectation{
			status: "pending", attempts: 0, checkAttempts: true,
		})
	}
}
