//go:build integration

package session

import (
	"context"
	"database/sql"
	"errors"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/provider"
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
		// nosemgrep: go_sql_rule-concat-sqli -- test-only static SQL statement over bound org_id; no untrusted input.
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

type responseBoundDBQuery struct {
	t         *testing.T
	ctx       context.Context
	db        *sql.DB
	orgID     uuid.UUID
	requestID string
}

type responseBoundPersistRequestE2E struct {
	ctx    context.Context
	fx     *responseBoundEvidencePGFixtureE2E
	snap   httptrace.AssembleInput
	meta   SnapshotMeta
	extras EvidenceExtras
}

type responseBoundDeniedCase struct {
	t         *testing.T
	ctx       context.Context
	fx        *responseBoundEvidencePGFixtureE2E
	orgID     uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

func persistResponseBoundEvidenceE2E(req responseBoundPersistRequestE2E) EvidencePersistOutcome {
	return PersistResponseBoundEvidence(req.ctx, PersistResponseBoundInput{
		Persister: req.fx.store, FenceStore: req.fx.fenceRead,
		Snap: req.snap, Meta: req.meta, Extras: req.extras,
		Profile: EvidenceAckProfile{Required: true},
	})
}

func countResponseBoundEvidenceRowsE2E(q responseBoundDBQuery) (runs int, outbox int) {
	q.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- test-only static SQL over parameterized org_id/request_id values; no untrusted input.
	if err := q.db.QueryRowContext(q.ctx, `
SELECT count(*) FROM ibex_core.evidence_runs WHERE org_id = $1 AND request_id = $2`,
		q.orgID, q.requestID).Scan(&runs); err != nil {
		q.t.Fatalf("count evidence_runs: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- test-only static SQL over parameterized org_id/request_id values; no untrusted input.
	if err := q.db.QueryRowContext(q.ctx, `
SELECT count(*) FROM ibex_core.evidence_outbox WHERE org_id = $1 AND aggregate_id = $2`,
		q.orgID, q.requestID).Scan(&outbox); err != nil {
		q.t.Fatalf("count evidence_outbox: %v", err)
	}
	return runs, outbox
}

func assertResponseBoundRowCountE2E(q responseBoundDBQuery, wantRuns, wantOutbox int, where string) {
	q.t.Helper()
	runs, outbox := countResponseBoundEvidenceRowsE2E(q)
	if runs != wantRuns {
		q.t.Fatalf("rows %s runs=%d outbox=%d want %d/%d", where, runs, outbox, wantRuns, wantOutbox)
	}
	if outbox != wantOutbox {
		q.t.Fatalf("rows %s runs=%d outbox=%d want %d/%d", where, runs, outbox, wantRuns, wantOutbox)
	}
}

func preflightActiveSessionE2E(t *testing.T, ctx context.Context, fx *responseBoundEvidencePGFixtureE2E, tenant seededTenantE2E) {
	t.Helper()
	err := PreflightResponseBoundEvidence(ctx, PreflightInput{
		Persister: fx.store, FenceStore: fx.fenceRead,
		OrgID: tenant.orgID, SessionID: tenant.sessionID,
	})
	if err != nil {
		t.Fatalf("preflight active session: %v", err)
	}
}

func assertFirstPersistDurableE2E(t *testing.T, first EvidencePersistOutcome) {
	t.Helper()
	if first.Status != EvidenceAckDurable {
		t.Fatalf("first persist outcome=%+v want durable", first)
	}
	if first.Err != nil {
		t.Fatalf("first persist outcome=%+v want durable", first)
	}
	if first.Result.RunID == uuid.Nil {
		t.Fatalf("first persist result=%+v want non-nil run id and one outbox id", first.Result)
	}
	if len(first.Result.OutboxIDs) != 1 {
		t.Fatalf("first persist result=%+v want non-nil run id and one outbox id", first.Result)
	}
	if first.Result.Replayed {
		t.Fatalf("first persist unexpectedly replayed result=%+v", first.Result)
	}
}

func assertReplayMatchesFirstE2E(t *testing.T, replay, first EvidencePersistOutcome) {
	t.Helper()
	if replay.Status != EvidenceAckReplay {
		t.Fatalf("replay outcome=%+v want replayed", replay)
	}
	if replay.Err != nil {
		t.Fatalf("replay outcome=%+v want replayed", replay)
	}
	if !replay.Result.Replayed {
		t.Fatalf("replay result=%+v want replay of run %s", replay.Result, first.Result.RunID)
	}
	if replay.Result.RunID != first.Result.RunID {
		t.Fatalf("replay result=%+v want replay of run %s", replay.Result, first.Result.RunID)
	}
	if len(replay.Result.OutboxIDs) != 1 {
		t.Fatalf("replay outbox ids=%v want %v", replay.Result.OutboxIDs, first.Result.OutboxIDs)
	}
	if replay.Result.OutboxIDs[0] != first.Result.OutboxIDs[0] {
		t.Fatalf("replay outbox ids=%v want %v", replay.Result.OutboxIDs, first.Result.OutboxIDs)
	}
}

func TestIntegration_ResponseBoundEvidencePersistsAndReplays(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	reqID := "req-e2e-response-bound-" + uuid.NewString()

	preflightActiveSessionE2E(t, ctx, fx, tenant)

	snap, meta, extras := responseBoundEvidenceInputE2E(
		tenant.orgID, tenant.agentID, tenant.sessionID, reqID,
	)
	req := responseBoundPersistRequestE2E{ctx: ctx, fx: fx, snap: snap, meta: meta, extras: extras}
	first := persistResponseBoundEvidenceE2E(req)
	assertFirstPersistDurableE2E(t, first)
	q := responseBoundDBQuery{t: t, ctx: ctx, db: fx.admin, orgID: tenant.orgID, requestID: reqID}
	assertResponseBoundRowCountE2E(q, 1, 1, "after first persist")
	assertResponseBoundPersistedRowIDsE2E(q, first.Result)

	replay := persistResponseBoundEvidenceE2E(req)
	assertReplayMatchesFirstE2E(t, replay, first)
	assertResponseBoundRowCountE2E(q, 1, 1, "after replay")
}

func mismatchedResponseBoundInputE2E(
	snap httptrace.AssembleInput, meta SnapshotMeta, extras EvidenceExtras,
) (httptrace.AssembleInput, SnapshotMeta, EvidenceExtras) {
	snap.TraceID = newE2ETraceID()
	snap.Model = "gpt-4o-mini"
	snap.Usage = &provider.Usage{InputTokens: 7, OutputTokens: 3, TotalTokens: 10}
	meta.TraceID = snap.TraceID
	return snap, meta, extras
}

func TestIntegration_ResponseBoundEvidenceRejectsReplayMismatch(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	preflightActiveSessionE2E(t, ctx, fx, tenant)
	reqID := "req-e2e-response-bound-mismatch-" + uuid.NewString()

	snap, meta, extras := responseBoundEvidenceInputE2E(
		tenant.orgID, tenant.agentID, tenant.sessionID, reqID,
	)
	first := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: ctx, fx: fx, snap: snap, meta: meta, extras: extras,
	})
	assertFirstPersistDurableE2E(t, first)
	q := responseBoundDBQuery{t: t, ctx: ctx, db: fx.admin, orgID: tenant.orgID, requestID: reqID}
	assertResponseBoundRowCountE2E(q, 1, 1, "after first persist")

	badSnap, badMeta, badExtras := mismatchedResponseBoundInputE2E(snap, meta, extras)
	mismatch := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: ctx, fx: fx, snap: badSnap, meta: badMeta, extras: badExtras,
	})
	assertDeniedPersistOutcome(t, mismatch)
	assertResponseBoundRowCountE2E(q, 1, 1, "after mismatched replay")

	otherReqID := "req-e2e-response-bound-other-" + uuid.NewString()
	otherSnap, otherMeta, otherExtras := responseBoundEvidenceInputE2E(
		tenant.orgID, tenant.agentID, tenant.sessionID, otherReqID,
	)
	second := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: ctx, fx: fx, snap: otherSnap, meta: otherMeta, extras: otherExtras,
	})
	assertFirstPersistDurableE2E(t, second)
	otherQ := responseBoundDBQuery{t: t, ctx: ctx, db: fx.admin, orgID: tenant.orgID, requestID: otherReqID}
	assertResponseBoundRowCountE2E(otherQ, 1, 1, "after distinct request")
	assertResponseBoundPersistedRowIDsE2E(otherQ, second.Result)
}

// sameTraceMismatchedInputE2E keeps the request UUID, trace and session
// identity intact while changing the replay-bound model and token usage. The
// outbox must reject it as a replay mismatch, and reconciliation must not turn
// that mismatch into a successful replay of the original run.
func sameTraceMismatchedInputE2E(
	snap httptrace.AssembleInput, meta SnapshotMeta, extras EvidenceExtras,
) (httptrace.AssembleInput, SnapshotMeta, EvidenceExtras) {
	snap.Model = "gpt-4o-mini"
	snap.Usage = &provider.Usage{InputTokens: 7, OutputTokens: 3, TotalTokens: 10}
	return snap, meta, extras
}

func TestIntegration_ResponseBoundEvidenceRejectsMismatchedReplayWithSameTrace(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	preflightActiveSessionE2E(t, ctx, fx, tenant)
	reqID := "req-e2e-response-bound-same-trace-" + uuid.NewString()

	snap, meta, extras := responseBoundEvidenceInputE2E(
		tenant.orgID, tenant.agentID, tenant.sessionID, reqID,
	)
	first := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: ctx, fx: fx, snap: snap, meta: meta, extras: extras,
	})
	assertFirstPersistDurableE2E(t, first)
	q := responseBoundDBQuery{t: t, ctx: ctx, db: fx.admin, orgID: tenant.orgID, requestID: reqID}
	assertResponseBoundRowCountE2E(q, 1, 1, "after first persist")
	assertResponseBoundPersistedRowIDsE2E(q, first.Result)

	badSnap, badMeta, badExtras := sameTraceMismatchedInputE2E(snap, meta, extras)
	mismatch := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: ctx, fx: fx, snap: badSnap, meta: badMeta, extras: badExtras,
	})
	assertDeniedPersistOutcome(t, mismatch)
	if !errors.Is(mismatch.Err, evidenceoutbox.ErrReplayMismatch) {
		t.Fatalf("mismatch err=%v want ErrReplayMismatch", mismatch.Err)
	}
	assertResponseBoundRowCountE2E(q, 1, 1, "after same-trace mismatched replay")
	assertResponseBoundPersistedRowIDsE2E(q, first.Result)
}

func assertResponseBoundPersistedRowIDsE2E(q responseBoundDBQuery, result evidenceoutbox.PersistResult) {
	q.t.Helper()
	var runID, outboxID uuid.UUID
	// nosemgrep: go_sql_rule-concat-sqli -- test-only static SQL over parameterized org_id/request_id values; no untrusted input.
	if err := q.db.QueryRowContext(q.ctx, `
SELECT id FROM ibex_core.evidence_runs WHERE org_id = $1 AND request_id = $2`,
		q.orgID, q.requestID).Scan(&runID); err != nil {
		q.t.Fatalf("load evidence_run id: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- test-only static SQL over parameterized org_id/request_id values; no untrusted input.
	if err := q.db.QueryRowContext(q.ctx, `
SELECT id FROM ibex_core.evidence_outbox WHERE org_id = $1 AND aggregate_id = $2 AND id = $3`,
		q.orgID, q.requestID, result.OutboxIDs[0]).Scan(&outboxID); err != nil {
		q.t.Fatalf("load evidence_outbox id: %v", err)
	}
	if runID != result.RunID {
		q.t.Fatalf("persisted rows run=%s outbox=%s want run=%s outbox=%s",
			runID, outboxID, result.RunID, result.OutboxIDs[0])
	}
	if outboxID != result.OutboxIDs[0] {
		q.t.Fatalf("persisted rows run=%s outbox=%s want run=%s outbox=%s",
			runID, outboxID, result.RunID, result.OutboxIDs[0])
	}
}

func assertResponseBoundFailsClosedE2E(c responseBoundDeniedCase) {
	c.t.Helper()
	reqID := "req-e2e-response-bound-denied-" + uuid.NewString()
	err := PreflightResponseBoundEvidence(c.ctx, PreflightInput{
		Persister: c.fx.store, FenceStore: c.fx.fenceRead,
		OrgID: c.orgID, SessionID: c.sessionID,
	})
	if err == nil {
		c.t.Fatalf("preflight org=%s session=%s unexpectedly succeeded", c.orgID, c.sessionID)
	}
	snap, meta, extras := responseBoundEvidenceInputE2E(c.orgID, c.agentID, c.sessionID, reqID)
	out := persistResponseBoundEvidenceE2E(responseBoundPersistRequestE2E{
		ctx: c.ctx, fx: c.fx, snap: snap, meta: meta, extras: extras,
	})
	assertDeniedPersistOutcome(c.t, out)
	q := responseBoundDBQuery{t: c.t, ctx: c.ctx, db: c.fx.admin, orgID: c.orgID, requestID: reqID}
	assertResponseBoundRowCountE2E(q, 0, 0, "requested under denied session")
}

func assertDeniedPersistOutcome(t *testing.T, out EvidencePersistOutcome) {
	t.Helper()
	if out.Status != EvidenceAckUnavailable {
		t.Fatalf("persist outcome=%+v want evidence_unavailable with error", out)
	}
	if out.Err == nil {
		t.Fatalf("persist outcome=%+v want evidence_unavailable with error", out)
	}
	if out.Result.RunID != uuid.Nil {
		t.Fatalf("persist result=%+v want no durable result", out.Result)
	}
	if len(out.Result.OutboxIDs) != 0 {
		t.Fatalf("persist result=%+v want no durable result", out.Result)
	}
}

func TestIntegration_ResponseBoundEvidenceTombstonedSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	preflightActiveSessionE2E(t, ctx, fx, tenant)
	softDeleteSessionE2E(t, ctx, fx.admin, tenant)
	assertTombstonedSessionFenceE2E(t, ctx, fx.admin, tenant)
	assertResponseBoundFailsClosedE2E(responseBoundDeniedCase{
		t: t, ctx: ctx, fx: fx, orgID: tenant.orgID, agentID: tenant.agentID, sessionID: tenant.sessionID,
	})
}

func TestIntegration_ResponseBoundEvidenceMissingSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenant := fx.seedTenant(t)
	ctx := context.Background()
	assertResponseBoundFailsClosedE2E(responseBoundDeniedCase{
		t: t, ctx: ctx, fx: fx, orgID: tenant.orgID, agentID: tenant.agentID, sessionID: uuid.New(),
	})
}

func TestIntegration_ResponseBoundEvidenceCrossTenantSessionFailsClosed(t *testing.T) {
	fx := newResponseBoundEvidencePGFixtureE2E(t)
	tenantA := fx.seedTenant(t)
	tenantB := fx.seedTenant(t)
	ctx := context.Background()
	// Tenant B cannot read or certify Tenant A's session even when it presents
	// the exact session id.
	assertResponseBoundFailsClosedE2E(responseBoundDeniedCase{
		t: t, ctx: ctx, fx: fx, orgID: tenantB.orgID, agentID: tenantB.agentID, sessionID: tenantA.sessionID,
	})
}
