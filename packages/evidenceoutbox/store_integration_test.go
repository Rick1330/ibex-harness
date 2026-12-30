//go:build integration

package evidenceoutbox_test

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	migratepg "github.com/Rick1330/ibex-harness/infra/migrations/postgres"
	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"

	_ "github.com/lib/pq" // PostgreSQL driver for integration PersistRun/relay tests
)

const defaultTestDSN = "postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable"

func openTestDB(t *testing.T) *sql.DB {
	t.Helper()
	dsn := integrationDSN()
	db, err := sql.Open("postgres", dsn)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		t.Skipf("postgres not available: %v", err)
	}
	resetSchema(t, db)
	if err := migratepg.Up(dsn); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	return db
}

func integrationDSN() string {
	if dsn := os.Getenv("POSTGRES_TEST_DSN"); dsn != "" {
		return dsn
	}
	return defaultTestDSN
}

func resetSchema(t *testing.T, db *sql.DB) {
	t.Helper()
	ctx := context.Background()
	_, _ = db.ExecContext(ctx, `DROP SCHEMA IF EXISTS ibex_billing CASCADE`)
	_, _ = db.ExecContext(ctx, `DROP SCHEMA IF EXISTS ibex_core CASCADE`)
	_, _ = db.ExecContext(ctx, `DROP TABLE IF EXISTS schema_migrations`)
	testutil.ResetCapabilityRoles(ctx, db)
	_, _ = db.ExecContext(ctx, `DROP ROLE IF EXISTS ibex_app`)
	_, _ = db.ExecContext(ctx, `DROP ROLE IF EXISTS ibex_evidence_relay`)
	_, _ = db.ExecContext(ctx, `DROP ROLE IF EXISTS ibex_service`)
}

func seedOrg(t *testing.T, db *sql.DB) uuid.UUID {
	t.Helper()
	var id uuid.UUID
	const q = `INSERT INTO ibex_core.organizations (name, slug) VALUES ($1, $2) RETURNING id`
	err := db.QueryRowContext(context.Background(), q, "evidence-test", uuid.NewString()).Scan(&id)
	if err != nil {
		t.Fatalf("seed org: %v", err)
	}
	return id
}

func seedAgent(t *testing.T, db *sql.DB, orgID uuid.UUID) uuid.UUID {
	t.Helper()
	tx, err := db.BeginTx(context.Background(), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	agentID := insertUserAndAgent(t, tx, orgID)
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
	return agentID
}

func insertUserAndAgent(t *testing.T, tx *sql.Tx, orgID uuid.UUID) uuid.UUID {
	t.Helper()
	ctx := context.Background()
	var userID, agentID uuid.UUID
	const insertUser = `
INSERT INTO ibex_core.users (org_id, email, name)
VALUES ($1, $2, $3) RETURNING id`
	if err := tx.QueryRowContext(ctx, insertUser, orgID, uuid.NewString()+"@ex.com", "u").Scan(&userID); err != nil {
		t.Fatalf("user: %v", err)
	}
	const insertAgent = `
INSERT INTO ibex_core.agents (org_id, created_by, name, slug)
VALUES ($1, $2, $3, $4) RETURNING id`
	if err := tx.QueryRowContext(ctx, insertAgent, orgID, userID, "a", uuid.NewString()[:8]).Scan(&agentID); err != nil {
		t.Fatalf("agent: %v", err)
	}
	return agentID
}

func seedSession(t *testing.T, db *sql.DB, orgID uuid.UUID) uuid.UUID {
	t.Helper()
	ctx := context.Background()
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	// No app.is_service_account here: 000063 stopped every policy reading it.
	// These rows are seeded as the owner login the test DSN provides, where RLS
	// is not enforced.

	agentID := insertUserAndAgent(t, tx, orgID)
	var sessionID uuid.UUID
	const insertSession = `
INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider)
VALUES ($1, $2, 'm', 'p') RETURNING id`
	if err := tx.QueryRowContext(ctx, insertSession, orgID, agentID).Scan(&sessionID); err != nil {
		t.Fatalf("session: %v", err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
	return sessionID
}

type recordingDeliverer struct {
	mu    sync.Mutex
	seen  map[string]int
	failN atomic.Int32
}

func (s *recordingDeliverer) Deliver(_ context.Context, row evidenceoutbox.OutboxRow) error {
	if s.failN.Add(-1) >= 0 {
		return errors.New("injected deliverer failure")
	}
	key := row.OrgID.String() + ":" + row.EventID.String() + ":" + fmt.Sprintf("%d", row.AggregateSeq)
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.seen == nil {
		s.seen = map[string]int{}
	}
	s.seen[key]++
	return nil
}

func (s *recordingDeliverer) DeliverWithTombstoneFence(
	ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence,
) error {
	if row.TombstoneFence == nil || *row.TombstoneFence != fence {
		return errors.New("test sink: fence mismatch")
	}
	return s.Deliver(ctx, row)
}

func (s *recordingDeliverer) count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	n := 0
	for _, c := range s.seen {
		n += c
	}
	return n
}

func (s *recordingDeliverer) unique() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.seen)
}

type ackLossDeliverer struct {
	db         *sql.DB
	mu         sync.Mutex
	deliveries int
	effects    map[string]int
	loseAck    atomic.Bool
}

func (s *ackLossDeliverer) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	key := row.OrgID.String() + ":" + row.EventID.String() + ":" + fmt.Sprintf("%d", row.AggregateSeq)
	s.mu.Lock()
	s.deliveries++
	if s.effects == nil {
		s.effects = map[string]int{}
	}
	if s.effects[key] == 0 {
		s.effects[key] = 1
	}
	s.mu.Unlock()

	if s.loseAck.CompareAndSwap(false, true) {
		_, err := s.db.ExecContext(ctx, `
			UPDATE ibex_core.evidence_outbox
			SET attempts = attempts + 1, claimed_at = now() - interval '1 hour'
			WHERE id = $1 AND delivery_status = 'in_flight'`, row.ID)
		return err
	}
	return nil
}

func (s *ackLossDeliverer) DeliverWithTombstoneFence(
	ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence,
) error {
	if row.TombstoneFence == nil || *row.TombstoneFence != fence {
		return errors.New("test sink: fence mismatch")
	}
	return s.Deliver(ctx, row)
}

func (s *ackLossDeliverer) snapshot() (deliveries, effects int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.deliveries, len(s.effects)
}

func TestIntegration_PersistRun_WritesEvidenceAndOutbox(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	sessionID := seedSession(t, db, orgID)

	store, err := evidenceoutbox.NewStore(db)
	if err != nil {
		t.Fatal(err)
	}
	res, err := store.PersistRun(context.Background(), fullPersistRunInput(orgID, sessionID))
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	if res.RunID == uuid.Nil {
		t.Fatal("empty run id")
	}
	if len(res.OutboxIDs) < 5 {
		t.Fatalf("outbox rows=%d want >=5", len(res.OutboxIDs))
	}

	assertPersistRunMetrics(t, db, res.RunID, 12)
	assertPersistedModelTokenMetadata(t, db, res.RunID, "gpt-4o-mini", 120, 45, 165)
}

func TestIntegration_PersistRun_ReplayBindingMatchesOrFailsClosed(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	sessionID := seedSession(t, db, orgID)
	store := mustStore(t, db)
	ctx := context.Background()
	in := fullPersistRunInput(orgID, sessionID)

	first, err := store.PersistRun(ctx, in)
	if err != nil {
		t.Fatalf("first PersistRun: %v", err)
	}
	if first.Replayed {
		t.Fatal("first persist unexpectedly replayed")
	}
	wantOutbox := len(first.OutboxIDs)
	assertEvidenceRowCounts(t, db, evidenceRowCounts{
		orgID: orgID, requestID: in.RequestID, wantRuns: 1, wantOutbox: wantOutbox,
	})

	replay, err := store.PersistRun(ctx, in)
	if err != nil {
		t.Fatalf("same-input replay: %v", err)
	}
	assertSameReplayResult(t, replay, first)
	assertEvidenceRowCounts(t, db, evidenceRowCounts{
		orgID: orgID, requestID: in.RequestID, wantRuns: 1, wantOutbox: wantOutbox,
	})

	mismatches := []struct {
		name   string
		mutate func(*evidenceoutbox.RunInput)
	}{
		{
			name: "trace_id",
			mutate: func(run *evidenceoutbox.RunInput) {
				run.TraceID = strings.ReplaceAll(uuid.NewString(), "-", "")
			},
		},
		{
			name: "model_id",
			mutate: func(run *evidenceoutbox.RunInput) {
				run.ModelID = "other-model"
			},
		},
		{
			name: "token_usage",
			mutate: func(run *evidenceoutbox.RunInput) {
				run.TokenUsage = &evidenceoutbox.TokenUsage{InputTokens: 999, OutputTokens: 1, TotalTokens: 1000}
			},
		},
	}
	for _, tc := range mismatches {
		t.Run(tc.name, func(t *testing.T) {
			bad := in
			tc.mutate(&bad)
			_, err := store.PersistRun(ctx, bad)
			if !errors.Is(err, evidenceoutbox.ErrReplayMismatch) {
				t.Fatalf("mismatch err=%v want ErrReplayMismatch", err)
			}
			assertEvidenceRowCounts(t, db, evidenceRowCounts{
				orgID: orgID, requestID: in.RequestID, wantRuns: 1, wantOutbox: wantOutbox,
			})
		})
	}
}

func assertSameReplayResult(t *testing.T, replay, first evidenceoutbox.PersistResult) {
	t.Helper()
	if !replay.Replayed {
		t.Fatal("same-input replay did not report Replayed")
	}
	if replay.RunID != first.RunID || replay.AggregateID != first.AggregateID {
		t.Fatalf("replay result=%+v want run=%s request=%s", replay, first.RunID, first.AggregateID)
	}
	if len(replay.OutboxIDs) != len(first.OutboxIDs) {
		t.Fatalf("replay outbox ids=%v want %v", replay.OutboxIDs, first.OutboxIDs)
	}
	for i := range first.OutboxIDs {
		if replay.OutboxIDs[i] != first.OutboxIDs[i] {
			t.Fatalf("replay outbox ids=%v want %v", replay.OutboxIDs, first.OutboxIDs)
		}
	}
}

type evidenceRowCounts struct {
	orgID      uuid.UUID
	requestID  string
	wantRuns   int
	wantOutbox int
}

func assertEvidenceRowCounts(t *testing.T, db *sql.DB, want evidenceRowCounts) {
	t.Helper()
	assertIntegrationCount(t, "evidence runs", countEvidenceRunsForRequest(t, db, want.orgID, want.requestID), want.wantRuns)
	assertIntegrationCount(t, "evidence outbox rows", countOutboxTotal(t, db, want.orgID, want.requestID), want.wantOutbox)
}

func countEvidenceRunsForRequest(t *testing.T, db *sql.DB, orgID uuid.UUID, requestID string) int {
	t.Helper()
	var n int
	const q = `SELECT COUNT(*) FROM ibex_core.evidence_runs WHERE org_id = $1 AND request_id = $2`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: q is a literal with $n placeholders and both flagged values are bound arguments.
	if err := db.QueryRowContext(context.Background(), q, orgID, requestID).Scan(&n); err != nil {
		t.Fatalf("count evidence runs: %v", err)
	}
	return n
}

func assertPersistedModelTokenMetadata(t *testing.T, db *sql.DB, runID uuid.UUID, wantModel string, wantInput, wantOutput, wantTotal int64) {
	t.Helper()
	tx := beginServiceTx(t, db)
	var model string
	var input, output, total int64
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if err := tx.QueryRowContext(context.Background(), `
SELECT model_id, input_tokens, output_tokens, total_tokens
FROM ibex_core.evidence_runs WHERE id = $1`, runID).Scan(&model, &input, &output, &total); err != nil {
		t.Fatalf("model/token metadata: %v", err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit model/token metadata lookup: %v", err)
	}
	if model != wantModel || input != wantInput || output != wantOutput || total != wantTotal {
		t.Fatalf("persisted model/token metadata=%q/%d/%d/%d want %q/%d/%d/%d", model, input, output, total, wantModel, wantInput, wantOutput, wantTotal)
	}
}

func fullPersistRunInput(orgID, sessionID uuid.UUID) evidenceoutbox.RunInput {
	agent := uuid.New()
	mem := uuid.New()
	rank := 1
	sim := 0.9
	comp := 0.85
	return evidenceoutbox.RunInput{
		OrgID:      orgID,
		AgentID:    &agent,
		SessionID:  &sessionID,
		RequestID:  "req-" + uuid.NewString(),
		TraceID:    strings.ReplaceAll(uuid.NewString(), "-", ""),
		ModelID:    "gpt-4o-mini",
		TokenUsage: &evidenceoutbox.TokenUsage{InputTokens: 120, OutputTokens: 45, TotalTokens: 165},
		RootSpanID: "1111111111111111",
		Spans: []evidenceoutbox.SpanInput{
			{SpanID: "1111111111111111", OperationKind: "proxy.chat", Status: "ok"},
			{SpanID: "2222222222222222", ParentSpanID: "1111111111111111", OperationKind: "context.assemble", Status: "ok"},
		},
		Metrics: &evidenceoutbox.AssemblyMetrics{TotalMs: 12, RankingMs: 3, CandidatesEvaluated: 2},
		Candidates: []evidenceoutbox.ScoreCandidate{
			{
				MemoryID: mem, RetrievalRank: 1, FinalRank: &rank,
				Similarity: &sim, CompositeScore: &comp,
				ScoreSchema:     evidenceoutbox.ScoreSchemaInterim,
				ScoreComponents: map[string]float64{"similarity": 0.85, "confidence": 0.15},
				Exclusion:       "included",
			},
		},
		Directive: &evidenceoutbox.DirectiveSnapshot{ContentHash: "abc"},
		Tools: []evidenceoutbox.ToolAudit{
			{ToolName: "search", IdempotencyKey: "ik-1", SanitizedArgs: map[string]any{"q": "x"}},
		},
		SessionEvents: []evidenceoutbox.SessionEventInput{
			{SessionID: sessionID, SequenceNumber: 1, EventType: "evidence_assembly", Data: map[string]any{"ok": true}},
		},
		DeployImageDigest: "sha256:1111111111111111111111111111111111111111111111111111111111111111",
	}
}

func assertPersistRunMetrics(t *testing.T, db *sql.DB, runID uuid.UUID, wantTotal int) {
	t.Helper()
	tx := beginServiceTx(t, db)
	var metricsTotal int
	var digest sql.NullString
	const q = `SELECT total_ms FROM ibex_core.evidence_assembly_metrics WHERE run_id = $1`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if err := tx.QueryRowContext(context.Background(), q, runID).Scan(&metricsTotal); err != nil {
		t.Fatalf("metrics: %v", err)
	}
	const dq = `SELECT deploy_image_digest FROM ibex_core.evidence_runs WHERE id = $1`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if err := tx.QueryRowContext(context.Background(), dq, runID).Scan(&digest); err != nil {
		t.Fatalf("deploy_image_digest: %v", err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit metrics tx: %v", err)
	}
	if metricsTotal != wantTotal {
		t.Fatalf("total_ms=%d want %d", metricsTotal, wantTotal)
	}
	wantDigest := "sha256:1111111111111111111111111111111111111111111111111111111111111111"
	if !digest.Valid || digest.String != wantDigest {
		t.Fatalf("deploy_image_digest=%v want %q", digest, wantDigest)
	}
}

func TestIntegration_OutboxCrashReplay_NoLostOrDupDeliveredSemantics(t *testing.T) {
	// Proves stale in_flight recovery (SQL-forced claimed_at) → RecoverInFlight →
	// single ProcessBatch delivery with no second claim. Does NOT simulate process
	// kill or crash-before-ack (deliver OK, mark_delivered lost); that remains a
	// follow-up (true crash-timing / at-least-once sink idempotency).
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	agentID := seedAgent(t, db, orgID)
	store := mustStore(t, db)
	traceID := strings.ReplaceAll(uuid.NewString(), "-", "")
	scope := relayRunScope{store: store, orgID: orgID, agentID: agentID}
	requestID := persistMinimalRun(t, scope, traceID)

	deliverer := &recordingDeliverer{}
	relay := mustRelay(t, db, deliverer, tenantScope{orgID: orgID, agentID: agentID})
	forceStaleInFlight(t, db, orgID, requestID)
	assertRecoveredAndDeliveredOnce(t, relay, deliverer)
}

func TestIntegration_OutboxAckLoss_ReplaysWithIdempotentSinkEffect(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	agentID := seedAgent(t, db, orgID)
	store := mustStore(t, db)
	traceID := strings.ReplaceAll(uuid.NewString(), "-", "")
	scope := relayRunScope{store: store, orgID: orgID, agentID: agentID}
	requestID := persistMinimalRun(t, scope, traceID)
	keepSinglePendingOutbox(t, db, orgID, requestID)

	deliverer := &ackLossDeliverer{db: db}
	relay, err := evidenceoutbox.NewRelay(db, deliverer, evidenceoutbox.RelayConfig{
		BatchSize: 1, MaxAttempts: 5, Allowlist: allowlistFor(orgID, agentID),
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := relay.ProcessBatch(context.Background()); err == nil {
		t.Fatal("expected acknowledgement failure after sink application")
	}
	if deliveries, effects := deliverer.snapshot(); deliveries != 1 || effects != 1 {
		t.Fatalf("first delivery: deliveries=%d effects=%d", deliveries, effects)
	}
	if recovered, err := relay.RecoverInFlight(context.Background(), time.Nanosecond); err != nil || recovered == 0 {
		t.Fatalf("recover: count=%d err=%v", recovered, err)
	}
	res, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	if res.Delivered != 1 {
		t.Fatalf("replay delivered=%d want 1", res.Delivered)
	}
	if deliveries, effects := deliverer.snapshot(); deliveries != 2 || effects != 1 {
		t.Fatalf("replay effect: deliveries=%d effects=%d", deliveries, effects)
	}
}

func TestIntegration_OutboxRetriesLegacyJSONBDigest(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	agentID := seedAgent(t, db, orgID)
	rowID, eventID := uuid.New(), uuid.New()
	aggregateID := "legacy-retry-" + uuid.NewString()
	payload := `{"redaction_class": "metadata", "tombstone_fence": {"resource_id": "mem-1", "resource_type": "memory", "resource_version": 1}}`
	seedEvidenceRunForRelay(t, db, tenantScope{orgID: orgID, agentID: agentID}, aggregateID)
	const insertLegacy = `
INSERT INTO ibex_core.evidence_outbox (
	id, org_id, event_id, aggregate_id, aggregate_seq, schema_version,
	event_type, payload, payload_digest, delivery_status, attempts, available_at
) VALUES (
	$1, $2, $3, $4, 1, $5, $6, $7::jsonb,
	encode(sha256(convert_to(($7::jsonb)::text, 'UTF8')), 'hex'),
	'failed', 1, NOW()
)`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: insertLegacy is a literal with $n placeholders and the flagged payload is a bound argument.
	if _, err := db.ExecContext(context.Background(), insertLegacy, rowID, orgID, eventID,
		aggregateID, evidenceoutbox.SchemaVersion, evidenceoutbox.EventTypeRunCommitted, payload); err != nil {
		t.Fatalf("insert legacy retry row: %v", err)
	}

	deliverer := &recordingDeliverer{}
	relay := mustRelay(t, db, deliverer, tenantScope{orgID: orgID, agentID: agentID})
	result, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatalf("process legacy retry: %v", err)
	}
	assertLegacyRetryDelivery(t, result, deliverer)
	assertLegacyRetryRowState(t, db, rowID)
}

func assertLegacyRetryDelivery(t *testing.T, result evidenceoutbox.RelayBatchResult, deliverer *recordingDeliverer) {
	t.Helper()
	if result.Claimed != 1 {
		t.Fatalf("legacy retry claimed=%d want 1", result.Claimed)
	}
	if result.Delivered != 1 {
		t.Fatalf("legacy retry delivered=%d want 1", result.Delivered)
	}
	if deliveries := deliverer.count(); deliveries != 1 {
		t.Fatalf("legacy retry deliveries=%d want 1", deliveries)
	}
}

func assertLegacyRetryRowState(t *testing.T, db *sql.DB, rowID uuid.UUID) {
	t.Helper()
	var scheme, status string
	if err := db.QueryRowContext(context.Background(), `
		SELECT payload_digest_scheme, delivery_status
		FROM ibex_core.evidence_outbox WHERE id = $1`, rowID).Scan(&scheme, &status); err != nil {
		t.Fatalf("read legacy retry row: %v", err)
	}
	if scheme != evidenceoutbox.PayloadDigestSchemePostgresJSONBText {
		t.Fatalf("legacy row scheme=%q want %q", scheme, evidenceoutbox.PayloadDigestSchemePostgresJSONBText)
	}
	if status != string(evidenceoutbox.StatusDelivered) {
		t.Fatalf("legacy row status=%q want %q", status, evidenceoutbox.StatusDelivered)
	}
}

func TestIntegration_Relay_PoisonedValidationFailureIsPersisted(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	agentID := seedAgent(t, db, orgID)
	store := mustStore(t, db)
	requestID := "req-poison-" + uuid.NewString()
	traceID := strings.ReplaceAll(uuid.NewString(), "-", "")
	if _, err := store.PersistRun(context.Background(), evidenceoutbox.RunInput{
		OrgID: orgID, AgentID: &agentID, RequestID: requestID, TraceID: traceID,
	}); err != nil {
		t.Fatalf("persist unclassified run: %v", err)
	}

	deliverer := &recordingDeliverer{}
	relay, err := evidenceoutbox.NewRelay(
		db, deliverer, evidenceoutbox.RelayConfig{
			BatchSize: 1, MaxAttempts: 5, Allowlist: allowlistFor(orgID, agentID),
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	res, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatalf("process poison row: %v", err)
	}
	assertPoisonedRelayResult(t, res)
	assertIntegrationCount(t, "sink deliveries", deliverer.count(), 0)
	assertPersistedPoisonRow(t, db, orgID, requestID)
}

func assertPoisonedRelayResult(t *testing.T, res evidenceoutbox.RelayBatchResult) {
	t.Helper()
	assertIntegrationCount(t, "claimed", res.Claimed, 1)
	assertIntegrationCount(t, "poisoned", res.Poisoned, 1)
	assertIntegrationCount(t, "delivered", res.Delivered, 0)
	assertIntegrationCount(t, "failed", res.Failed, 0)
}

func assertIntegrationCount(t *testing.T, name string, got, want int) {
	t.Helper()
	if got != want {
		t.Fatalf("%s=%d want %d", name, got, want)
	}
}

func assertPersistedPoisonRow(t *testing.T, db *sql.DB, orgID uuid.UUID, requestID string) {
	t.Helper()
	var status, lastError string
	const query = `
SELECT delivery_status, last_error
FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2
ORDER BY aggregate_seq
LIMIT 1`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: query is a literal with $n placeholders and both flagged values are bound arguments.
	if err := db.QueryRowContext(context.Background(), query, orgID, requestID).Scan(&status, &lastError); err != nil {
		t.Fatalf("read poisoned row: %v", err)
	}
	if status != string(evidenceoutbox.StatusPoison) || !strings.Contains(lastError, "unclassified") {
		t.Fatalf("status=%q last_error=%q want persisted poison for unclassified row", status, lastError)
	}
}

func TestIntegration_Relay_AllowlistScopesCrossTenant(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgA := seedOrg(t, db)
	orgB := seedOrg(t, db)
	agentA := seedAgent(t, db, orgA)
	agentB := seedAgent(t, db, orgB)
	store := mustStore(t, db)
	requestA := persistMinimalRun(
		t, relayRunScope{store: store, orgID: orgA, agentID: agentA}, strings.ReplaceAll(uuid.NewString(), "-", ""),
	)
	requestB := persistMinimalRun(
		t, relayRunScope{store: store, orgID: orgB, agentID: agentB}, strings.ReplaceAll(uuid.NewString(), "-", ""),
	)

	deliverer := &recordingDeliverer{}
	relay := mustRelay(t, db, deliverer, tenantScope{orgID: orgA, agentID: agentA})
	res, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatalf("process allowlisted batch: %v", err)
	}
	totalA := countOutboxTotal(t, db, orgA, requestA)
	totalB := countOutboxTotal(t, db, orgB, requestB)
	assertBothTenantsHaveOutboxRows(t, totalA, totalB)
	assertAllowlistedBatchResult(t, res, totalA)
	assertOutboxCount(t, db, outboxCountQuery{orgID: orgA, requestID: requestA, status: "delivered", attempts: 1}, totalA)
	assertOutboxCount(t, db, outboxCountQuery{orgID: orgB, requestID: requestB, status: "pending", attempts: 0}, totalB)
	assertOutboxCount(t, db, outboxCountQuery{orgID: orgB, requestID: requestB, status: "delivered", attempts: 1}, 0)
}

func assertBothTenantsHaveOutboxRows(t *testing.T, scoped, other int) {
	t.Helper()
	if scoped == 0 || other == 0 {
		t.Fatalf("expected outbox rows for both tenants: a=%d b=%d", scoped, other)
	}
}

func assertAllowlistedBatchResult(t *testing.T, res evidenceoutbox.RelayBatchResult, want int) {
	t.Helper()
	if res.Claimed != want || res.Delivered != want {
		t.Fatalf("allowlisted result=%+v want claimed/delivered=%d", res, want)
	}
	if res.Failed != 0 || res.Poisoned != 0 {
		t.Fatalf("allowlisted result=%+v want failed/poisoned=0", res)
	}
}

func assertOutboxCount(t *testing.T, db *sql.DB, q outboxCountQuery, want int) {
	t.Helper()
	if got := countOutboxRows(t, db, q); got != want {
		t.Fatalf("outbox rows org=%s request=%s status=%s attempts=%d = %d, want %d",
			q.orgID, q.requestID, q.status, q.attempts, got, want)
	}
}

func countOutboxTotal(t *testing.T, db *sql.DB, orgID uuid.UUID, requestID string) int {
	t.Helper()
	var n int
	const q = `
SELECT COUNT(*) FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: q is a literal with $n placeholders and both flagged values are bound arguments.
	if err := db.QueryRowContext(context.Background(), q, orgID, requestID).Scan(&n); err != nil {
		t.Fatalf("count outbox rows: %v", err)
	}
	return n
}

// outboxCountQuery counts one tenant's outbox rows in a delivery state.
type outboxCountQuery struct {
	orgID     uuid.UUID
	requestID string
	status    string
	attempts  int
}

func countOutboxRows(t *testing.T, db *sql.DB, q outboxCountQuery) int {
	t.Helper()
	var n int
	const query = `
SELECT COUNT(*) FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2 AND delivery_status = $3 AND attempts = $4`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: query is a literal with $n placeholders and all flagged values are bound arguments.
	if err := db.QueryRowContext(
		context.Background(), query, q.orgID, q.requestID, q.status, q.attempts,
	).Scan(&n); err != nil {
		t.Fatalf("count outbox rows status=%s attempts=%d: %v", q.status, q.attempts, err)
	}
	return n
}

// keepSinglePendingOutbox deletes sibling pending rows so ack-loss replay cannot
// claim a different event when available_at/created_at ties leave ORDER BY unstable.
func keepSinglePendingOutbox(t *testing.T, db *sql.DB, orgID uuid.UUID, aggregateID string) {
	t.Helper()
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	var keepID uuid.UUID
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if err := tx.QueryRow(`
		SELECT id FROM ibex_core.evidence_outbox
		WHERE org_id = $1 AND aggregate_id = $2 AND delivery_status = 'pending'
		ORDER BY aggregate_seq
		LIMIT 1`, orgID, aggregateID).Scan(&keepID); err != nil {
		t.Fatalf("select keep row: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if _, err := tx.Exec(`
		DELETE FROM ibex_core.evidence_outbox
		WHERE org_id = $1 AND aggregate_id = $2 AND id <> $3`, orgID, aggregateID, keepID); err != nil {
		t.Fatalf("delete siblings: %v", err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
}

func assertRecoveredAndDeliveredOnce(t *testing.T, relay *evidenceoutbox.Relay, d *recordingDeliverer) {
	t.Helper()
	n, err := relay.RecoverInFlight(context.Background(), time.Nanosecond)
	if err != nil {
		t.Fatalf("recover: %v", err)
	}
	if n == 0 {
		t.Fatal("expected recovered in_flight rows")
	}
	res, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatalf("process: %v", err)
	}
	if res.Delivered == 0 {
		t.Fatalf("delivered=0 claimed=%d", res.Claimed)
	}
	res2, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if res2.Claimed != 0 {
		t.Fatalf("second claim=%d want 0 (no duplicate delivery)", res2.Claimed)
	}
	if d.unique() != d.count() {
		t.Fatalf("duplicate deliveries: unique=%d count=%d", d.unique(), d.count())
	}
}

func mustStore(t *testing.T, db *sql.DB) *evidenceoutbox.Store {
	t.Helper()
	store, err := evidenceoutbox.NewStore(db)
	if err != nil {
		t.Fatal(err)
	}
	return store
}

// tenantScope is one org/agent allowlist pair under test.
type tenantScope struct {
	orgID   uuid.UUID
	agentID uuid.UUID
}

func seedEvidenceRunForRelay(t *testing.T, db *sql.DB, tenant tenantScope, requestID string) {
	t.Helper()
	traceID := strings.ReplaceAll(uuid.NewString(), "-", "")
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	_, err := db.ExecContext(context.Background(), `
INSERT INTO ibex_core.evidence_runs (org_id, agent_id, request_id, trace_id)
VALUES ($1, $2, $3, $4)`, tenant.orgID, tenant.agentID, requestID, traceID)
	if err != nil {
		t.Fatalf("seed evidence run %s: %v", requestID, err)
	}
}

func allowlistFor(orgID, agentID uuid.UUID) evidenceoutbox.RelayAllowlist {
	return evidenceoutbox.RelayAllowlist{
		OrgIDs:   []uuid.UUID{orgID},
		AgentIDs: []uuid.UUID{agentID},
	}
}

func mustRelay(
	t *testing.T, db *sql.DB, sink evidenceoutbox.Deliverer, scope tenantScope,
) *evidenceoutbox.Relay {
	t.Helper()
	relay, err := evidenceoutbox.NewRelay(db, sink, evidenceoutbox.RelayConfig{
		BatchSize: 10, MaxAttempts: 5, Allowlist: allowlistFor(scope.orgID, scope.agentID),
	})
	if err != nil {
		t.Fatal(err)
	}
	return relay
}

// relayRunScope groups the store and tenant identity a minimal relay run is
// persisted for.
type relayRunScope struct {
	store   *evidenceoutbox.Store
	orgID   uuid.UUID
	agentID uuid.UUID
}

func persistMinimalRun(t *testing.T, scope relayRunScope, traceID string) string {
	t.Helper()
	requestID := "req-crash-" + uuid.NewString()
	_, err := scope.store.PersistRun(context.Background(), evidenceoutbox.RunInput{
		OrgID:          scope.orgID,
		AgentID:        &scope.agentID,
		RequestID:      requestID,
		TraceID:        traceID,
		RedactionClass: evidenceoutbox.RedactionClassMetadata,
		Producer: &evidenceoutbox.ProducerMetadata{
			RedactionClass: evidenceoutbox.RedactionClassMetadata, RedactionProofVersion: "redaction/v1",
			ResourceType: "evidence_run", ResourceID: requestID, ResourceVersion: 1,
			Source: "integration-test",
		},
		TombstoneFence: &evidenceoutbox.TombstoneFence{
			ResourceType: "evidence_run", ResourceID: requestID, ResourceVersion: 1,
		},
		Spans:   []evidenceoutbox.SpanInput{{SpanID: "1111111111111111", OperationKind: "proxy.chat"}},
		Metrics: &evidenceoutbox.AssemblyMetrics{TotalMs: 1},
	})
	if err != nil {
		t.Fatalf("persist: %v", err)
	}
	return requestID
}

func forceStaleInFlight(t *testing.T, db *sql.DB, orgID uuid.UUID, aggregateID string) {
	t.Helper()
	// Test DSN is superuser (bypasses FORCE RLS). Production relay uses
	// SECURITY DEFINER helpers owned by ibex_service — never SET ROLE from ibex_app.
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	const q = `
UPDATE ibex_core.evidence_outbox
SET delivery_status = 'in_flight', attempts = attempts + 1, claimed_at = NOW() - interval '1 minute'
WHERE org_id = $1 AND aggregate_id = $2 AND delivery_status = 'pending'`
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: q is a literal with $n placeholders and both flagged values are bound arguments.
	if _, err = tx.ExecContext(context.Background(), q, orgID, aggregateID); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
}

func TestIntegration_GoldenNestedRun_JoinKeys(t *testing.T) {
	db := openTestDB(t)
	defer func() { _ = db.Close() }()
	orgID := seedOrg(t, db)
	sessionID := seedSession(t, db, orgID)
	store := mustStore(t, db)

	keys := goldenJoinKeys{
		TraceID:    "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		RequestID:  "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
		Checkpoint: uuid.MustParse("cccccccc-cccc-cccc-cccc-cccccccccccc"),
		Root:       "1111111111111111",
		Child:      "2222222222222222",
	}

	res, err := store.PersistRun(context.Background(), goldenRunInput(orgID, sessionID, keys))
	if err != nil {
		t.Fatalf("golden persist: %v", err)
	}
	assertGoldenJoins(t, goldenAssert{db: db, res: res, orgID: orgID, keys: keys})
}

func goldenRunInput(orgID, sessionID uuid.UUID, keys goldenJoinKeys) evidenceoutbox.RunInput {
	return evidenceoutbox.RunInput{
		OrgID:        orgID,
		SessionID:    &sessionID,
		RequestID:    keys.RequestID,
		TraceID:      keys.TraceID,
		RootSpanID:   keys.Root,
		CheckpointID: &keys.Checkpoint,
		Completeness: "complete",
		Spans: []evidenceoutbox.SpanInput{
			{SpanID: keys.Root, OperationKind: "proxy.chat", Status: "ok"},
			{SpanID: keys.Child, ParentSpanID: keys.Root, OperationKind: "context.assemble", Status: "ok"},
			{SpanID: "3333333333333333", ParentSpanID: keys.Root, OperationKind: "provider.complete", Status: "ok"},
			{SpanID: "4444444444444444", ParentSpanID: keys.Root, OperationKind: "tool.search", Status: "ok"},
			{SpanID: "5555555555555555", ParentSpanID: keys.Root, OperationKind: "retrieval.search", Status: "ok"},
			{SpanID: "6666666666666666", ParentSpanID: keys.Root, OperationKind: "memory.read", Status: "ok"},
			{SpanID: "7777777777777777", ParentSpanID: keys.Root, OperationKind: "provider.retry", Status: "ok"},
			{SpanID: "8888888888888888", ParentSpanID: keys.Root, OperationKind: "provider.fallback", Status: "ok"},
			{SpanID: "9999999999999999", ParentSpanID: keys.Root, OperationKind: "evaluation.score", Status: "ok"},
		},
		Metrics: &evidenceoutbox.AssemblyMetrics{
			BudgetCalculationMs: 1, RankingMs: 2, PackingMs: 3, TotalMs: 10, CandidatesEvaluated: 3,
		},
		Candidates: []evidenceoutbox.ScoreCandidate{
			{MemoryID: uuid.New(), RetrievalRank: 1, Exclusion: "included", ScoreSchema: evidenceoutbox.ScoreSchemaInterim},
			{MemoryID: uuid.New(), RetrievalRank: 2, Exclusion: "budget", ScoreSchema: evidenceoutbox.ScoreSchemaInterim},
		},
		Directive: &evidenceoutbox.DirectiveSnapshot{ContentHash: "golden-hash"},
		Tools: []evidenceoutbox.ToolAudit{
			{SpanID: "4444444444444444", ToolName: "search", IdempotencyKey: "gold-1", SanitizedArgs: map[string]any{"q": "nested"}},
		},
		SessionEvents: []evidenceoutbox.SessionEventInput{
			{SessionID: sessionID, SequenceNumber: 1, EventType: "inference_request", Data: map[string]any{"model": "m"}},
			{SessionID: sessionID, SequenceNumber: 2, EventType: "evidence_span", Data: map[string]any{"span": keys.Child}},
		},
	}
}

func assertGoldenJoins(t *testing.T, a goldenAssert) {
	t.Helper()
	tx := beginServiceTx(t, a.db)
	assertGoldenSpanCount(t, tx, a.orgID, a.keys)
	assertGoldenParent(t, tx, a.orgID, a.keys)
	assertGoldenCheckpoint(t, tx, a.res.RunID, a.keys.Checkpoint)
	assertGoldenOutboxPending(t, tx, a.orgID, a.keys.RequestID)
	_ = tx.Commit()
	t.Logf("golden nested-run ok run_id=%s", a.res.RunID)
}

type goldenAssert struct {
	db    *sql.DB
	res   evidenceoutbox.PersistResult
	orgID uuid.UUID
	keys  goldenJoinKeys
}

type goldenJoinKeys struct {
	TraceID    string
	RequestID  string
	Checkpoint uuid.UUID
	Root       string
	Child      string
}

func beginServiceTx(t *testing.T, db *sql.DB) *sql.Tx {
	t.Helper()
	// Superuser test DSN bypasses FORCE RLS for cross-row asserts.
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = tx.Rollback() })
	return tx
}

func assertGoldenSpanCount(t *testing.T, tx *sql.Tx, orgID uuid.UUID, keys goldenJoinKeys) {
	t.Helper()
	var spanCount int
	const q = `
SELECT COUNT(*) FROM ibex_core.evidence_spans
WHERE org_id = $1 AND trace_id = $2 AND request_id = $3`
	if err := tx.QueryRowContext(context.Background(), q, orgID, keys.TraceID, keys.RequestID).Scan(&spanCount); err != nil {
		t.Fatal(err)
	}
	if spanCount != 9 {
		t.Fatalf("spans=%d want 9", spanCount)
	}
}

func assertGoldenParent(t *testing.T, tx *sql.Tx, orgID uuid.UUID, keys goldenJoinKeys) {
	t.Helper()
	var parent string
	const q = `
SELECT parent_span_id FROM ibex_core.evidence_spans
WHERE org_id = $1 AND span_id = $2`
	if err := tx.QueryRowContext(context.Background(), q, orgID, keys.Child).Scan(&parent); err != nil {
		t.Fatal(err)
	}
	if parent != keys.Root {
		t.Fatalf("parent=%q want %q", parent, keys.Root)
	}
}

func assertGoldenCheckpoint(t *testing.T, tx *sql.Tx, runID, checkpoint uuid.UUID) {
	t.Helper()
	var ck uuid.UUID
	const q = `SELECT checkpoint_id FROM ibex_core.evidence_runs WHERE id = $1`
	if err := tx.QueryRowContext(context.Background(), q, runID).Scan(&ck); err != nil {
		t.Fatal(err)
	}
	if ck != checkpoint {
		t.Fatalf("checkpoint=%s", ck)
	}
}

func assertGoldenOutboxPending(t *testing.T, tx *sql.Tx, orgID uuid.UUID, aggregateID string) {
	t.Helper()
	var outboxPending int
	const q = `
SELECT COUNT(*) FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2 AND delivery_status = 'pending'`
	if err := tx.QueryRowContext(context.Background(), q, orgID, aggregateID).Scan(&outboxPending); err != nil {
		t.Fatal(err)
	}
	if outboxPending < 11 {
		t.Fatalf("pending outbox=%d", outboxPending)
	}
}
