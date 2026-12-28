//go:build integration

package bootstrap

import (
	"context"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/fence"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// TestIntegration_RelayClaimOrdering exercises the claim ordering contract
// (available_at primary, created_at secondary) with BatchSize=1 so the
// per-batch intra-order is deterministic. The allowlist excludes tenant B so
// its earlier-available row must never be claimed.
func TestIntegration_RelayClaimOrdering(t *testing.T) {
	admin := relaytest.OpenMigratedDB(t)
	ctx := context.Background()
	orgA, agentA, sessionA := relaytest.SeedOrgWithSession(t, admin, "relay-order-a")
	orgB, agentB, sessionB := relaytest.SeedOrgWithSession(t, admin, "relay-order-b")

	pinned, err := openRelayDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("openRelayDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	checker, err := fence.NewSessionFenceChecker(pinned, ibexmetrics.NewRelay("relay-order"))
	if err != nil {
		t.Fatal(err)
	}
	recorder := &recordingFencedDeliverer{checker: checker}
	relay, err := evidenceoutbox.NewRelay(pinned, integrationFencedDeliverer{inner: recorder},
		evidenceoutbox.RelayConfig{BatchSize: 1, MaxAttempts: 3, Allowlist: relayAllowlist(orgA, agentA)})
	if err != nil {
		t.Fatal(err)
	}
	h := &relayHarness{admin: admin, pinned: pinned, store: store, relay: relay, recorder: recorder}

	persist := func(target relayRunTarget) uuid.UUID {
		t.Helper()
		return requireSingleOutboxID(t, h.persistFencedRun(t, ctx, target))
	}
	rowY := persist(relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA})
	rowX := persist(relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA})
	rowZ := persist(relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA})
	rowFuture := persist(relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA})
	rowOther := persist(relayRunTarget{orgID: orgB, agentID: agentB, sessionID: sessionB})

	// Primary key available_at, secondary key created_at. Z has the oldest
	// created_at but a later available_at than Y/X; Y and X share available_at
	// and Y has the earlier created_at. OtherTenant sorts first by available_at
	// but is outside the allowlist.
	setOutboxTimestamps(t, admin, rowY, -2*time.Hour, -4*time.Hour)
	setOutboxTimestamps(t, admin, rowX, -2*time.Hour, -3*time.Hour)
	setOutboxTimestamps(t, admin, rowZ, -1*time.Hour, -5*time.Hour)
	setOutboxTimestamps(t, admin, rowFuture, 1*time.Hour, -6*time.Hour)
	setOutboxTimestamps(t, admin, rowOther, -5*time.Hour, -6*time.Hour)

	wantOrder := []uuid.UUID{rowY, rowX, rowZ}
	for i, wantID := range wantOrder {
		batch, err := h.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("process batch %d: %v", i+1, err)
		}
		if batch.Claimed != 1 || batch.Delivered != 1 || batch.Failed != 0 || batch.Poisoned != 0 {
			t.Fatalf("batch %d = %+v, want claimed=1 delivered=1", i+1, batch)
		}
		delivered := h.recorder.delivered()
		if len(delivered) != i+1 {
			t.Fatalf("delivered rows=%v, want %d", delivered, i+1)
		}
		if got := delivered[i]; got != wantID.String() {
			t.Fatalf("delivered[%d]=%s want %s (full order=%v)", i, got, wantID, delivered)
		}
	}

	batch, err := h.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("fourth process batch: %v", err)
	}
	if batch != (evidenceoutbox.RelayBatchResult{}) {
		t.Fatalf("fourth batch = %+v, want empty (Future unavailable, OtherTenant disallowed)", batch)
	}

	for name, id := range map[string]uuid.UUID{"Future": rowFuture, "OtherTenant": rowOther} {
		state := readOutboxState(t, admin, id)
		if state.status != "pending" || state.attempts != 0 {
			t.Fatalf("%s row status=%s attempts=%d, want pending attempts=0", name, state.status, state.attempts)
		}
	}
}
