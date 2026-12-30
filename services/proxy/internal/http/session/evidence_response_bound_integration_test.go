//go:build integration

package session

import (
	"context"
	"database/sql"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

type responseBoundEvidencePGFixtureE2E struct {
	admin     *sql.DB
	store     *evidenceoutbox.Store
	fenceRead *pkgsession.PostgresStore
}

func newResponseBoundEvidencePGFixtureE2E(t *testing.T) *responseBoundEvidencePGFixtureE2E {
	t.Helper()
	pgDSN := postgresDSNConfigE2E{dsn: postgresTestDSNE2E()}
	admin := openSkippedPostgresE2E(t, pgDSN.dsn)
	ensurePostgresEvidenceSchemaE2E(t, pgDSN, admin)
	return &responseBoundEvidencePGFixtureE2E{
		admin:     admin,
		store:     mustEvidenceStoreE2E(t, admin),
		fenceRead: mustFenceStoreE2E(t, admin),
	}
}

func (f *responseBoundEvidencePGFixtureE2E) seedTenant(t *testing.T) seededTenantE2E {
	t.Helper()
	ctx := context.Background()
	tx, err := f.admin.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin seed tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()
	ids := insertTenantRowsE2E(t, ctx, tx)
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit seed tx: %v", err)
	}
	t.Cleanup(func() {
		cleanupCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		f.cleanupTenant(t, cleanupCtx, ids.orgID)
	})
	return seededTenantE2E{orgID: ids.orgID, agentID: ids.agentID, sessionID: ids.sessionID}
}

func (f *responseBoundEvidencePGFixtureE2E) cleanupTenant(t *testing.T, ctx context.Context, orgID uuid.UUID) {
	t.Helper()
	// Children first because users and agents restrict organization deletion;
	// evidence tables cascade from organizations.
	statements := []string{
		`DELETE FROM ibex_core.sessions WHERE org_id = $1`,
		`DELETE FROM ibex_core.agents WHERE org_id = $1`,
		`DELETE FROM ibex_core.users WHERE org_id = $1`,
		`DELETE FROM ibex_core.organizations WHERE id = $1`,
	}
	for _, statement := range statements {
		if _, err := f.admin.ExecContext(ctx, statement, orgID); err != nil {
			t.Logf("cleanup postgres tenant %s: %v", orgID, err)
		}
	}
}

func responseBoundEvidenceInputE2E(orgID, agentID, sessionID uuid.UUID, reqID string) (httptrace.AssembleInput, SnapshotMeta, EvidenceExtras) {
	now := time.Now().UTC()
	snap := httptrace.AssembleInput{
		RequestID: reqID, OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: newE2ETraceID(), Model: "gpt-4o", Completeness: "complete",
		Timings: httptrace.RequestTimings{RequestedAt: now, CompletedAt: now.Add(time.Millisecond)},
		Outcome: httptrace.RequestOutcome{StatusCode: 200, IsComplete: true},
	}
	meta := SnapshotMeta{
		RequestID: reqID, OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: snap.TraceID,
	}
	extras := EvidenceExtras{Producer: metadataProducerE2E(sessionID)}
	return snap, meta, extras
}

func countResponseBoundEvidenceRowsE2E(
	t *testing.T, ctx context.Context, db *sql.DB, orgID uuid.UUID, requestID string,
) (runs int, outbox int) {
	t.Helper()
	if err := db.QueryRowContext(ctx, `
SELECT count(*) FROM ibex_core.evidence_runs WHERE org_id = $1 AND request_id = $2`,
		orgID, requestID).Scan(&runs); err != nil {
		t.Fatalf("count evidence_runs: %v", err)
	}
	if err := db.QueryRowContext(ctx, `
SELECT count(*) FROM ibex_core.evidence_outbox WHERE org_id = $1 AND aggregate_id = $2`,
		orgID, requestID).Scan(&outbox); err != nil {
		t.Fatalf("count evidence_outbox: %v", err)
	}
	return runs, outbox
}

func TestIntegration_ResponseBoundEvidencePersistsAndReplays(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	reqID := "req-e2e-response-bound-" + uuid.NewString()

	if err := PreflightResponseBoundEvidence(ctx, fx.store, fx.fenceRead, tenant.orgID, tenant.sessionID); err != nil {
		t.Fatalf("preflight active session: %v", err)
	}

	snap, meta, extras := responseBoundEvidenceInputE2E(
		tenant.orgID, tenant.agentID, tenant.sessionID, reqID,
	)
	first := PersistResponseBoundEvidence(
		ctx, fx.store, fx.fenceRead, snap, meta, extras, EvidenceAckProfile{Required: true},
	)
	if first.Status != EvidenceAckDurable || first.Err != nil {
		t.Fatalf("first persist outcome=%+v want durable", first)
	}
	if first.Result.RunID == uuid.Nil || len(first.Result.OutboxIDs) != 1 {
		t.Fatalf("first persist result=%+v want non-nil run id and one outbox id", first.Result)
	}
	if first.Result.Replayed {
		t.Fatalf("first persist unexpectedly replayed result=%+v", first.Result)
	}
	runs, outbox := countResponseBoundEvidenceRowsE2E(t, ctx, fx.admin, tenant.orgID, reqID)
	if runs != 1 || outbox != 1 {
		t.Fatalf("rows after first persist runs=%d outbox=%d want 1/1", runs, outbox)
	}
	assertResponseBoundPersistedRowIDsE2E(t, ctx, fx.admin, tenant.orgID, reqID, first.Result)

	replay := PersistResponseBoundEvidence(
		ctx, fx.store, fx.fenceRead, snap, meta, extras, EvidenceAckProfile{Required: true},
	)
	if replay.Status != EvidenceAckReplay || replay.Err != nil {
		t.Fatalf("replay outcome=%+v want replayed", replay)
	}
	if !replay.Result.Replayed || replay.Result.RunID != first.Result.RunID {
		t.Fatalf("replay result=%+v want replay of run %s", replay.Result, first.Result.RunID)
	}
	if len(replay.Result.OutboxIDs) != 1 || replay.Result.OutboxIDs[0] != first.Result.OutboxIDs[0] {
		t.Fatalf("replay outbox ids=%v want %v", replay.Result.OutboxIDs, first.Result.OutboxIDs)
	}
	runs, outbox = countResponseBoundEvidenceRowsE2E(t, ctx, fx.admin, tenant.orgID, reqID)
	if runs != 1 || outbox != 1 {
		t.Fatalf("rows after replay runs=%d outbox=%d want unchanged 1/1", runs, outbox)
	}
}

func assertResponseBoundPersistedRowIDsE2E(
	t *testing.T, ctx context.Context, db *sql.DB, orgID uuid.UUID, requestID string,
	result evidenceoutbox.PersistResult,
) {
	t.Helper()
	var runID, outboxID uuid.UUID
	if err := db.QueryRowContext(ctx, `
SELECT id FROM ibex_core.evidence_runs WHERE org_id = $1 AND request_id = $2`,
		orgID, requestID).Scan(&runID); err != nil {
		t.Fatalf("load evidence_run id: %v", err)
	}
	if err := db.QueryRowContext(ctx, `
SELECT id FROM ibex_core.evidence_outbox WHERE org_id = $1 AND aggregate_id = $2 AND id = $3`,
		orgID, requestID, result.OutboxIDs[0]).Scan(&outboxID); err != nil {
		t.Fatalf("load evidence_outbox id: %v", err)
	}
	if runID != result.RunID || outboxID != result.OutboxIDs[0] {
		t.Fatalf("persisted rows run=%s outbox=%s want run=%s outbox=%s",
			runID, outboxID, result.RunID, result.OutboxIDs[0])
	}
}

func TestIntegration_ResponseBoundEvidenceTombstonedSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	if err := PreflightResponseBoundEvidence(ctx, fx.store, fx.fenceRead, tenant.orgID, tenant.sessionID); err != nil {
		t.Fatalf("preflight active session: %v", err)
	}
	softDeleteSessionE2E(t, ctx, fx.admin, tenant)
	assertTombstonedSessionFenceE2E(t, ctx, fx.admin, tenant)
	assertResponseBoundFailsClosedE2E(t, ctx, fx, tenant.orgID, tenant.agentID, tenant.sessionID)
}

func TestIntegration_ResponseBoundEvidenceMissingSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	assertResponseBoundFailsClosedE2E(t, ctx, fx, tenant.orgID, tenant.agentID, uuid.New())
}

func TestIntegration_ResponseBoundEvidenceCrossTenantSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenantA := fx.seedTenant(t)
	tenantB := fx.seedTenant(t)
	ctx := context.Background()
	// Tenant B cannot read or certify Tenant A's session even when it presents
	// the exact session id.
	assertResponseBoundFailsClosedE2E(t, ctx, fx, tenantB.orgID, tenantB.agentID, tenantA.sessionID)
}

func assertResponseBoundFailsClosedE2E(
	t *testing.T,
	ctx context.Context,
	fx *responseBoundEvidencePGFixtureE2E,
	orgID, agentID, sessionID uuid.UUID,
) {
	t.Helper()
	reqID := "req-e2e-response-bound-denied-" + uuid.NewString()
	if err := PreflightResponseBoundEvidence(ctx, fx.store, fx.fenceRead, orgID, sessionID); err == nil {
		t.Fatalf("preflight org=%s session=%s unexpectedly succeeded", orgID, sessionID)
	}
	snap, meta, extras := responseBoundEvidenceInputE2E(orgID, agentID, sessionID, reqID)
	out := PersistResponseBoundEvidence(
		ctx, fx.store, fx.fenceRead, snap, meta, extras, EvidenceAckProfile{Required: true},
	)
	if out.Status != EvidenceAckUnavailable || out.Err == nil {
		t.Fatalf("persist outcome=%+v want evidence_unavailable with error", out)
	}
	if out.Result.RunID != uuid.Nil || len(out.Result.OutboxIDs) != 0 {
		t.Fatalf("persist result=%+v want no durable result", out.Result)
	}
	runs, outbox := countResponseBoundEvidenceRowsE2E(t, ctx, fx.admin, orgID, reqID)
	if runs != 0 || outbox != 0 {
		t.Fatalf("rows requested under denied session runs=%d outbox=%d want 0/0", runs, outbox)
	}
}
