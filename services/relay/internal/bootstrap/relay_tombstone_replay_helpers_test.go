//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"testing"
	"time"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

type replayTenant struct {
	orgID     uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

// tombstoneReplayFixture bundles the two seeded tenants and persisted outbox
// identities used by the tombstone replay case.
type tombstoneReplayFixture struct {
	t                *testing.T
	ctx              context.Context
	chConn           driver.Conn
	admin            *sql.DB
	tenantA          replayTenant
	tenantB          replayTenant
	rowA             uuid.UUID
	rowB             uuid.UUID
	keyA             projectionKey
	keyB             projectionKey
	expectedBPayload string
}

func seedReplayTenant(t *testing.T, admin *sql.DB, slug string) replayTenant {
	t.Helper()
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, slug)
	return replayTenant{orgID: orgID, agentID: agentID, sessionID: sessionID}
}

func persistReplayRow(
	t *testing.T, ctx context.Context, store *evidenceoutbox.Store, tenant replayTenant,
) uuid.UUID {
	t.Helper()
	persisted, err := store.PersistRun(ctx,
		fencedRunInput(tenant.orgID, tenant.agentID, tenant.sessionID, 1))
	if err != nil {
		t.Fatalf("persist replay run: %v", err)
	}
	return requireSingleOutboxID(t, persisted)
}

func newTombstoneReplayFixture(t *testing.T) *tombstoneReplayFixture {
	t.Helper()
	ctx := context.Background()
	chConn, _ := openClickHouseTestConn(t)
	truncateEvidenceEvents(t, chConn)

	admin := relaytest.OpenMigratedDB(t)
	tenantA := seedReplayTenant(t, admin, "relay-replay-a")
	tenantB := seedReplayTenant(t, admin, "relay-replay-b")
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	rowA := persistReplayRow(t, ctx, store, tenantA)
	rowB := persistReplayRow(t, ctx, store, tenantB)
	keyA := readOutboxKey(t, admin, rowA)
	return &tombstoneReplayFixture{
		t: t, ctx: ctx, chConn: chConn, admin: admin,
		tenantA: tenantA, tenantB: tenantB, rowA: rowA, rowB: rowB, keyA: keyA,
	}
}

// collideTenantIdentity reuses A's event identity on B. Cross-tenant identity
// collision is allowed because the unique constraints are org-scoped, and the
// payload digest excludes both columns.
func (f *tombstoneReplayFixture) collideTenantIdentity() {
	f.t.Helper()
	if _, err := f.admin.ExecContext(f.ctx,
		`UPDATE ibex_core.evidence_outbox SET event_id = $1, aggregate_seq = $2 WHERE id = $3`,
		f.keyA.eventID, f.keyA.seq, f.rowB); err != nil {
		f.t.Fatalf("collide B event identity with A: %v", err)
	}
	f.keyB = readOutboxKey(f.t, f.admin, f.rowB)
	if f.keyB.eventID != f.keyA.eventID || f.keyB.seq != f.keyA.seq {
		f.t.Fatalf("B key=%+v want event/seq matching A key=%+v", f.keyB, f.keyA)
	}
	if f.keyB.orgID == f.keyA.orgID {
		f.t.Fatalf("tenants must stay distinct: both org_id=%s", f.keyA.orgID)
	}
	f.expectedBPayload = readOutboxPayload(f.t, f.admin, f.rowB)
}

func (f *tombstoneReplayFixture) openRelay() *evidenceoutbox.Relay {
	f.t.Helper()
	pinned, err := relayfence.OpenDB(f.ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		f.t.Fatalf("OpenDB: %v", err)
	}
	f.t.Cleanup(func() { _ = pinned.Close() })
	reg := ibexmetrics.NewRelay("relay-replay")
	checker, err := relayfence.NewSessionFenceChecker(pinned, reg)
	if err != nil {
		f.t.Fatal(err)
	}
	sink, err := clickhousesink.New(f.chConn, checker)
	if err != nil {
		f.t.Fatal(err)
	}
	relay, err := evidenceoutbox.NewRelay(pinned, newMetricsDeliverer(sink, reg, 0),
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: 3,
			Allowlist: evidenceoutbox.RelayAllowlist{
				OrgIDs:   []uuid.UUID{f.tenantA.orgID, f.tenantB.orgID},
				AgentIDs: []uuid.UUID{f.tenantA.agentID, f.tenantB.agentID},
			},
		})
	if err != nil {
		f.t.Fatal(err)
	}
	return relay
}

func (f *tombstoneReplayFixture) deliverInitial(relay *evidenceoutbox.Relay) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, relay, "first process batch")
	requireRelayBatch(f.t, batch, evidenceoutbox.RelayBatchResult{Claimed: 2, Delivered: 2})
	for _, id := range []uuid.UUID{f.rowA, f.rowB} {
		requireOutboxState(f.t, f.admin, id, outboxStateExpectation{status: "delivered"})
	}
	waitForFinalProjectionCount(f.t, f.chConn, f.keyA, 1)
	waitForFinalProjectionCount(f.t, f.chConn, f.keyB, 1)
}

func (f *tombstoneReplayFixture) softDeleteAndResetA() {
	f.t.Helper()
	relaytest.SoftDeleteSession(f.t, f.admin, f.tenantA.sessionID)
	if _, err := f.admin.ExecContext(f.ctx, `
		UPDATE ibex_core.evidence_outbox
		SET delivery_status = 'pending', delivered_at = NULL, claimed_at = NULL,
		    available_at = NOW() - INTERVAL '1 second', attempts = 0, last_error = ''
		WHERE id = $1`, f.rowA); err != nil {
		f.t.Fatalf("reset A row for replay: %v", err)
	}
}

func (f *tombstoneReplayFixture) requireReplayPoisonedA(relay *evidenceoutbox.Relay) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, relay, "replay batch")
	requireRelayBatch(f.t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Poisoned: 1})
	stateA := requireOutboxState(f.t, f.admin, f.rowA, outboxStateExpectation{status: "poison"})
	requireContains(f.t, stateA.lastError, "resource is tombstoned or stale")
	waitForFinalProjectionCount(f.t, f.chConn, f.keyA, 0)
}

func (f *tombstoneReplayFixture) requireTenantBPreserved() {
	f.t.Helper()
	requireOutboxState(f.t, f.admin, f.rowB, outboxStateExpectation{status: "delivered"})
	requireFinalProjectionCount(f.t, f.chConn, f.keyB, 1)
	if got := finalProjectionPayload(f.t, f.chConn, f.keyB); got != f.expectedBPayload {
		f.t.Fatalf("B FINAL payload=%q want %q", got, f.expectedBPayload)
	}
}

func (f *tombstoneReplayFixture) requireNoFurtherClaims(relay *evidenceoutbox.Relay) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, relay, "post-poison process batch")
	requireRelayBatch(f.t, batch, evidenceoutbox.RelayBatchResult{})
}
