//go:build integration

package bootstrap

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/fence"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// TestIntegration_RelayTombstoneReplay persists the same (event_id,
// aggregate_seq) under two tenants (allowed because the unique constraints are
// org-scoped), projects both, then replays tenant A after session tombstoning.
// The replay poisons A and compensates only A's exact projection key while
// tenant B's delivered row and projection remain intact.
func TestIntegration_RelayTombstoneReplay(t *testing.T) {
	ctx := context.Background()
	chConn, _ := openClickHouseTestConn(t)
	truncateEvidenceEvents(t, chConn)

	admin := relaytest.OpenMigratedDB(t)
	orgA, agentA, sessionA := relaytest.SeedOrgWithSession(t, admin, "relay-replay-a")
	orgB, agentB, sessionB := relaytest.SeedOrgWithSession(t, admin, "relay-replay-b")
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}

	persistedA, err := store.PersistRun(ctx, fencedRunInput(orgA, agentA, sessionA, 1))
	if err != nil {
		t.Fatalf("persist A: %v", err)
	}
	persistedB, err := store.PersistRun(ctx, fencedRunInput(orgB, agentB, sessionB, 1))
	if err != nil {
		t.Fatalf("persist B: %v", err)
	}
	rowA := requireSingleOutboxID(t, persistedA)
	rowB := requireSingleOutboxID(t, persistedB)
	keyA := readOutboxKey(t, admin, rowA)

	// Cross-tenant identity collision: org-scoped constraints allow B to reuse
	// A's event_id/aggregate_seq. The payload digest excludes both columns.
	if _, err := admin.ExecContext(ctx,
		`UPDATE ibex_core.evidence_outbox SET event_id = $1, aggregate_seq = $2 WHERE id = $3`,
		keyA.eventID, keyA.seq, rowB); err != nil {
		t.Fatalf("collide B event identity with A: %v", err)
	}
	keyB := readOutboxKey(t, admin, rowB)
	if keyB.eventID != keyA.eventID || keyB.seq != keyA.seq {
		t.Fatalf("B key=%+v want event/seq matching A key=%+v", keyB, keyA)
	}
	if keyB.orgID == keyA.orgID {
		t.Fatalf("tenants must stay distinct: both org_id=%s", keyA.orgID)
	}
	var expectedBPayload string
	if err := admin.QueryRowContext(ctx,
		`SELECT payload::text FROM ibex_core.evidence_outbox WHERE id = $1`, rowB).
		Scan(&expectedBPayload); err != nil {
		t.Fatalf("read B payload: %v", err)
	}

	pinned, err := openRelayDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("openRelayDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	reg := ibexmetrics.NewRelay("relay-replay")
	checker, err := fence.NewSessionFenceChecker(pinned, reg)
	if err != nil {
		t.Fatal(err)
	}
	sink, err := clickhousesink.New(chConn, checker)
	if err != nil {
		t.Fatal(err)
	}
	relay, err := evidenceoutbox.NewRelay(pinned, newMetricsDeliverer(sink, reg, 0),
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: 3,
			Allowlist: evidenceoutbox.RelayAllowlist{
				OrgIDs:   []uuid.UUID{orgA, orgB},
				AgentIDs: []uuid.UUID{agentA, agentB},
			},
		})
	if err != nil {
		t.Fatal(err)
	}

	batch, err := relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("first process batch: %v", err)
	}
	if batch.Claimed != 2 || batch.Delivered != 2 || batch.Failed != 0 || batch.Poisoned != 0 {
		t.Fatalf("first batch = %+v, want claimed=2 delivered=2", batch)
	}
	for name, id := range map[string]uuid.UUID{"A": rowA, "B": rowB} {
		if state := readOutboxState(t, admin, id); state.status != "delivered" {
			t.Fatalf("%s status=%s want delivered", name, state.status)
		}
	}
	waitForFinalProjectionCount(t, chConn, keyA, 1)
	waitForFinalProjectionCount(t, chConn, keyB, 1)

	relaytest.SoftDeleteSession(t, admin, sessionA)
	if _, err := admin.ExecContext(ctx, `
		UPDATE ibex_core.evidence_outbox
		SET delivery_status = 'pending', delivered_at = NULL, claimed_at = NULL,
		    available_at = NOW() - INTERVAL '1 second', attempts = 0, last_error = ''
		WHERE id = $1`, rowA); err != nil {
		t.Fatalf("reset A row for replay: %v", err)
	}

	batch, err = relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("replay batch: %v", err)
	}
	if batch.Claimed != 1 || batch.Poisoned != 1 || batch.Delivered != 0 || batch.Failed != 0 {
		t.Fatalf("replay batch = %+v, want claimed=1 poisoned=1", batch)
	}
	stateA := readOutboxState(t, admin, rowA)
	if stateA.status != "poison" {
		t.Fatalf("A status=%s want poison", stateA.status)
	}
	if !strings.Contains(stateA.lastError, "resource is tombstoned or stale") {
		t.Fatalf("A last_error=%q want tombstone reason", stateA.lastError)
	}
	waitForFinalProjectionCount(t, chConn, keyA, 0)

	stateB := readOutboxState(t, admin, rowB)
	if stateB.status != "delivered" {
		t.Fatalf("B status=%s want delivered", stateB.status)
	}
	if got := finalProjectionCount(t, chConn, keyB); got != 1 {
		t.Fatalf("B FINAL rows=%d want 1", got)
	}
	if got := finalProjectionPayload(t, chConn, keyB); got != expectedBPayload {
		t.Fatalf("B FINAL payload=%q want %q", got, expectedBPayload)
	}

	batch, err = relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("post-poison process batch: %v", err)
	}
	if batch.Claimed != 0 {
		t.Fatalf("post-poison batch = %+v, want claimed=0", batch)
	}
}
