//go:build integration

package session

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	migratepg "github.com/Rick1330/ibex-harness/infra/migrations/postgres"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	"github.com/Rick1330/ibex-harness/packages/provider"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	"github.com/Rick1330/ibex-harness/packages/telemetry"
	sessionevidence "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session/evidence"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"

	_ "github.com/lib/pq" // PostgreSQL driver for integration tests
)

const (
	defaultProducerRedactionPGDSN = "postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable"
	relayRoleForE2E               = "ibex_evidence_relay"
)

// Test-local copy of services/relay/internal/bootstrap/wire.go pinRelayRole.
// This package cannot import services/relay/internal/...; the copy only pins a
// test connection and is not evidence about production wiring.
func pinRelayRoleE2E(dsn string) (string, error) {
	dsn = strings.TrimSpace(dsn)
	if dsn == "" {
		return "", fmt.Errorf("producer redaction e2e: postgres DSN is empty")
	}
	option := "-c role=" + relayRoleForE2E
	if strings.Contains(dsn, "://") {
		u, err := url.Parse(dsn)
		if err != nil {
			return "", fmt.Errorf("producer redaction e2e: invalid postgres DSN")
		}
		q := u.Query()
		if existing := strings.TrimSpace(q.Get("options")); existing != "" {
			q.Set("options", existing+" "+option)
		} else {
			q.Set("options", option)
		}
		u.RawQuery = q.Encode()
		return u.String(), nil
	}
	if strings.Contains(dsn, "options=") {
		return "", fmt.Errorf("producer redaction e2e: keyword-form DSN with options is not supported")
	}
	return dsn + " options='-c role=" + relayRoleForE2E + "'", nil
}

// Test-local copy of services/relay/internal/fence/session_fence.go
// SessionFenceChecker. It executes the same authoritative SQL helper and maps
// outcomes the same way for this integration test; it is not proof of the
// production checker's mapping.
type localSessionFenceCheckerE2E struct {
	db *sql.DB
}

func (c localSessionFenceCheckerE2E) CheckFence(ctx context.Context, orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) error {
	resourceID, err := validSessionFenceIdentityE2E(orgID, fence)
	if err != nil {
		return err
	}
	var outcome string
	if err := c.db.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_check_session_fence($1, $2, $3)`,
		orgID, resourceID, fence.ResourceVersion,
	).Scan(&outcome); err != nil {
		// Database errors are deliberately not wrapped in a terminal sentinel so
		// the relay retries them, matching production.
		return fmt.Errorf("test fence: check session fence: %w", err)
	}
	return mapSessionFenceOutcomeE2E(outcome, resourceID)
}

func validSessionFenceIdentityE2E(orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) (uuid.UUID, error) {
	if orgID == uuid.Nil {
		return uuid.Nil, fmt.Errorf("%w: invalid session fence identity", evidenceoutbox.ErrUnsupportedFenceResource)
	}
	if fence.ResourceType != "session" {
		return uuid.Nil, fmt.Errorf("%w: resource_type %q", evidenceoutbox.ErrUnsupportedFenceResource, fence.ResourceType)
	}
	resourceID, err := uuid.Parse(strings.TrimSpace(fence.ResourceID))
	if err != nil || resourceID == uuid.Nil || fence.ResourceVersion <= 0 {
		return uuid.Nil, fmt.Errorf("%w: invalid session fence identity", evidenceoutbox.ErrUnsupportedFenceResource)
	}
	return resourceID, nil
}

func mapSessionFenceOutcomeE2E(outcome string, resourceID uuid.UUID) error {
	switch outcome {
	case "alive":
		return nil
	case "tombstoned", "stale_version", "not_found":
		return fmt.Errorf("%w: session %s outcome %s", evidenceoutbox.ErrTombstonedResource, resourceID, outcome)
	default:
		return fmt.Errorf("%w: unexpected fence outcome %q", evidenceoutbox.ErrUnsupportedFenceResource, outcome)
	}
}

// Test-local interface-fit wrapper around the real clickhousesink.Sink.
// Production uses metricsDeliverer in services/relay/internal/bootstrap/wire.go
// for the same Deliverer + TombstoneFencedDeliverer pair; this package cannot
// import the relay's internal package.
type fencedSinkDelivererE2E struct {
	next evidenceoutbox.TombstoneFencedDeliverer
}

func (d fencedSinkDelivererE2E) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	if row.TombstoneFence == nil {
		return fmt.Errorf("producer redaction e2e: delivery requires a tombstone fence")
	}
	return d.DeliverWithTombstoneFence(ctx, row, *row.TombstoneFence)
}

func (d fencedSinkDelivererE2E) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	return d.next.DeliverWithTombstoneFence(ctx, row, fence)
}

type producerRedactionE2EFixture struct {
	admin     *sql.DB
	relayDB   *sql.DB
	chConn    driver.Conn
	store     *evidenceoutbox.Store
	sink      *clickhousesink.Sink
	fenceRead *pkgsession.PostgresStore
}

func newProducerRedactionE2EFixture(t *testing.T) *producerRedactionE2EFixture {
	t.Helper()
	pgDSN := strings.TrimSpace(os.Getenv("POSTGRES_TEST_DSN"))
	if pgDSN == "" {
		pgDSN = defaultProducerRedactionPGDSN
	}

	// Skip before any schema/row mutation when either dependency is unusable.
	admin, err := sql.Open("postgres", pgDSN)
	if err != nil {
		t.Fatalf("open postgres: %v", err)
	}
	t.Cleanup(func() { _ = admin.Close() })
	pingCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	err = admin.PingContext(pingCtx)
	cancel()
	if err != nil {
		t.Skipf("postgres not available: %v", err)
	}

	chDSN := strings.TrimSpace(os.Getenv("CLICKHOUSE_TEST_NATIVE_DSN"))
	if chDSN == "" {
		t.Skip("CLICKHOUSE_TEST_NATIVE_DSN is not set")
	}
	options, err := clickhouse.ParseDSN(chDSN)
	if err != nil {
		t.Fatalf("parse clickhouse dsn: %v", err)
	}
	chConn, err := clickhouse.Open(options)
	if err != nil {
		t.Fatalf("open clickhouse: %v", err)
	}
	t.Cleanup(func() { _ = chConn.Close() })
	chCtx, chCancel := context.WithTimeout(context.Background(), 5*time.Second)
	err = chConn.Ping(chCtx)
	chCancel()
	if err != nil {
		t.Skipf("clickhouse not available: %v", err)
	}

	ensurePostgresEvidenceSchemaE2E(t, pgDSN, admin)
	ensureClickHouseEvidenceTableE2E(t, chConn)

	relayDB := openPinnedRelayDBE2E(t, pgDSN)
	fenceRead, err := pkgsession.NewPostgresStore(pkgsession.PostgresStoreDeps{
		DB: admin, Tracer: telemetry.NoopTracer("producer-redaction-e2e"),
	})
	if err != nil {
		t.Fatalf("session fence store: %v", err)
	}
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatalf("evidence store: %v", err)
	}
	sink, err := clickhousesink.Open(context.Background(), chDSN, localSessionFenceCheckerE2E{db: relayDB})
	if err != nil {
		t.Fatalf("open clickhouse sink: %v", err)
	}
	t.Cleanup(func() { _ = sink.Close() })

	return &producerRedactionE2EFixture{
		admin: admin, relayDB: relayDB, chConn: chConn,
		store: store, sink: sink, fenceRead: fenceRead,
	}
}

func ensurePostgresEvidenceSchemaE2E(t *testing.T, dsn string, db *sql.DB) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	ready, err := postgresEvidenceSchemaReadyE2E(ctx, db)
	if err != nil {
		t.Fatalf("check postgres evidence schema: %v", err)
	}
	if ready {
		return
	}
	// The shared test database may be empty outside CI. Migrate up only when
	// required objects are absent; never reset or drop the shared schema.
	if err := migratepg.Up(dsn); err != nil {
		t.Fatalf("migrate postgres evidence schema: %v", err)
	}
	ready, err = postgresEvidenceSchemaReadyE2E(ctx, db)
	if err != nil {
		t.Fatalf("recheck postgres evidence schema: %v", err)
	}
	if !ready {
		t.Fatal("postgres evidence schema is missing required relay/evidence objects after migrations")
	}
}

func postgresEvidenceSchemaReadyE2E(ctx context.Context, db *sql.DB) (bool, error) {
	var ready bool
	err := db.QueryRowContext(ctx, `
SELECT
  to_regclass('ibex_core.evidence_outbox') IS NOT NULL
  AND EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'ibex_core' AND table_name = 'sessions'
      AND column_name = 'evidence_fence_version'
  )
  AND EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'ibex_core'
      AND p.proname = 'evidence_outbox_check_session_fence'
      AND oidvectortypes(p.proargtypes) = 'uuid, uuid, bigint'
  )
  AND EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'ibex_core'
      AND p.proname = 'evidence_outbox_claim_pending'
      AND oidvectortypes(p.proargtypes) = 'integer, text[], text[]'
  )
  AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_evidence_relay')`).Scan(&ready)
	return ready, err
}

func ensureClickHouseEvidenceTableE2E(t *testing.T, conn driver.Conn) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	// Include the tenant predicate even in this readiness probe so every
	// ClickHouse query in this file carries org_id.
	var count uint64
	if err := conn.QueryRow(ctx,
		`SELECT count() FROM ibex.evidence_events WHERE org_id = ? AND 1 = 0`,
		uuid.Nil,
	).Scan(&count); err != nil {
		t.Fatalf("clickhouse ibex.evidence_events is unavailable (run ClickHouse migrations): %v", err)
	}
}

func openPinnedRelayDBE2E(t *testing.T, dsn string) *sql.DB {
	t.Helper()
	pinned, err := pinRelayRoleE2E(dsn)
	if err != nil {
		t.Fatalf("pin relay role: %v", err)
	}
	db, err := sql.Open("postgres", pinned)
	if err != nil {
		t.Fatalf("open relay postgres: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		t.Fatalf("relay postgres ping: %v", err)
	}
	var currentUser string
	if err := db.QueryRowContext(ctx, `SELECT current_user`).Scan(&currentUser); err != nil {
		t.Fatalf("select current_user: %v", err)
	}
	if currentUser != relayRoleForE2E {
		t.Fatalf("current_user=%q want %q", currentUser, relayRoleForE2E)
	}
	return db
}

func (f *producerRedactionE2EFixture) seedOrgWithSession(t *testing.T, slugPrefix string) (uuid.UUID, uuid.UUID, uuid.UUID) {
	t.Helper()
	ctx := context.Background()
	tx, err := f.admin.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin seed tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()

	suffix := uuid.NewString()
	slug := slugPrefix + "-" + suffix[:8]
	var orgID, userID, agentID, sessionID uuid.UUID
	if err := tx.QueryRowContext(ctx,
		`INSERT INTO ibex_core.organizations (name, slug) VALUES ($1, $2) RETURNING id`,
		"producer-redaction-e2e-"+suffix[:8], slug,
	).Scan(&orgID); err != nil {
		t.Fatalf("seed organization: %v", err)
	}
	if err := tx.QueryRowContext(ctx,
		`INSERT INTO ibex_core.users (org_id, email, name) VALUES ($1, $2, $3) RETURNING id`,
		orgID, suffix+"@example.com", "producer-redaction-e2e-user",
	).Scan(&userID); err != nil {
		t.Fatalf("seed user: %v", err)
	}
	if err := tx.QueryRowContext(ctx,
		`INSERT INTO ibex_core.agents (org_id, created_by, name, slug) VALUES ($1, $2, $3, $4) RETURNING id`,
		orgID, userID, "producer-redaction-e2e-agent", "agent-"+suffix[:8],
	).Scan(&agentID); err != nil {
		t.Fatalf("seed agent: %v", err)
	}
	if err := tx.QueryRowContext(ctx,
		`INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider) VALUES ($1, $2, 'gpt-4o', 'openai') RETURNING id`,
		orgID, agentID,
	).Scan(&sessionID); err != nil {
		t.Fatalf("seed session: %v", err)
	}
	var fenceVersion int64
	var status string
	var deletedAt sql.NullTime
	if err := tx.QueryRowContext(ctx,
		`SELECT evidence_fence_version, status, deleted_at FROM ibex_core.sessions WHERE org_id = $1 AND id = $2`,
		orgID, sessionID,
	).Scan(&fenceVersion, &status, &deletedAt); err != nil {
		t.Fatalf("verify seeded session: %v", err)
	}
	if fenceVersion != 1 || status != "active" || deletedAt.Valid {
		t.Fatalf("seeded session fence/status = %d/%q deleted=%v, want 1/active/false",
			fenceVersion, status, deletedAt.Valid)
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit seed tx: %v", err)
	}

	f.registerTenantCleanup(t, orgID)
	return orgID, agentID, sessionID
}

func (f *producerRedactionE2EFixture) registerTenantCleanup(t *testing.T, orgID uuid.UUID) {
	t.Helper()
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		// Delete only this test's tenant, children first because users/agents
		// restrict organization deletion. Evidence tables cascade from org.
		for _, statement := range []string{
			`DELETE FROM ibex_core.sessions WHERE org_id = $1`,
			`DELETE FROM ibex_core.agents WHERE org_id = $1`,
			`DELETE FROM ibex_core.users WHERE org_id = $1`,
			`DELETE FROM ibex_core.organizations WHERE id = $1`,
		} {
			if _, err := f.admin.ExecContext(ctx, statement, orgID); err != nil {
				t.Logf("cleanup postgres tenant %s: %v", orgID, err)
			}
		}
		if err := f.chConn.Exec(ctx,
			`ALTER TABLE ibex.evidence_events DELETE WHERE org_id = ? SETTINGS mutations_sync = 1`,
			orgID,
		); err != nil {
			t.Logf("cleanup clickhouse tenant %s: %v", orgID, err)
		}
	})
}

func (f *producerRedactionE2EFixture) newRelay(t *testing.T, orgID, agentID uuid.UUID) *evidenceoutbox.Relay {
	t.Helper()
	relay, err := evidenceoutbox.NewRelay(f.relayDB, fencedSinkDelivererE2E{next: f.sink}, evidenceoutbox.RelayConfig{
		BatchSize:   64,
		MaxAttempts: 3,
		Allowlist: evidenceoutbox.RelayAllowlist{
			OrgIDs:   []uuid.UUID{orgID},
			AgentIDs: []uuid.UUID{agentID},
		},
	})
	if err != nil {
		t.Fatalf("new relay: %v", err)
	}
	return relay
}

func metadataProducerE2E(sessionID uuid.UUID) *evidenceoutbox.ProducerMetadata {
	return &evidenceoutbox.ProducerMetadata{
		RedactionClass:        evidenceoutbox.RedactionClassMetadata,
		RedactionProofVersion: sessionevidence.RedactionProofVersion,
		ResourceType:          "session",
		ResourceID:            sessionID.String(),
		ResourceVersion:       1,
		Source:                "proxy.session.evidence",
	}
}

func newE2ETraceID() string {
	return strings.ReplaceAll(uuid.NewString(), "-", "")
}

func newE2EMarker(prefix string) string {
	return prefix + "_" + strings.ReplaceAll(uuid.NewString(), "-", "")
}

type e2eOutboxRow struct {
	ID           uuid.UUID
	EventID      uuid.UUID
	AggregateID  string
	AggregateSeq int64
	EventType    string
	Payload      string
	Status       string
	LastError    string
}

func loadOutboxRowsByRequest(t *testing.T, ctx context.Context, db *sql.DB, orgID uuid.UUID, requestID string) []e2eOutboxRow {
	t.Helper()
	rows, err := db.QueryContext(ctx, `
SELECT id, event_id, aggregate_id, aggregate_seq, event_type, payload::text,
       delivery_status, COALESCE(last_error, '')
FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2
ORDER BY aggregate_seq`, orgID, requestID)
	if err != nil {
		t.Fatalf("load outbox rows: %v", err)
	}
	defer func() { _ = rows.Close() }()
	var out []e2eOutboxRow
	for rows.Next() {
		var row e2eOutboxRow
		if err := rows.Scan(&row.ID, &row.EventID, &row.AggregateID, &row.AggregateSeq,
			&row.EventType, &row.Payload, &row.Status, &row.LastError); err != nil {
			t.Fatalf("scan outbox row: %v", err)
		}
		out = append(out, row)
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("iterate outbox rows: %v", err)
	}
	return out
}

func assertOutboxRowsMatchPersistedE2E(t *testing.T, rows []e2eOutboxRow, persisted evidenceoutbox.PersistResult) {
	t.Helper()
	if len(rows) != len(persisted.OutboxIDs) {
		t.Fatalf("outbox rows=%d persisted ids=%d", len(rows), len(persisted.OutboxIDs))
	}
	byID := make(map[uuid.UUID]struct{}, len(rows))
	for _, row := range rows {
		byID[row.ID] = struct{}{}
	}
	for _, id := range persisted.OutboxIDs {
		if _, ok := byID[id]; !ok {
			t.Fatalf("persisted outbox id %s not found in loaded rows", id)
		}
	}
}

func assertPayloadRedactionClassE2E(t *testing.T, payload string, want evidenceoutbox.RedactionClass) map[string]json.RawMessage {
	t.Helper()
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(payload), &fields); err != nil {
		t.Fatalf("parse outbox payload: %v", err)
	}
	var got string
	raw, ok := fields["redaction_class"]
	if !ok {
		t.Fatalf("outbox payload missing redaction_class: %s", payload)
	}
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("parse redaction_class: %v", err)
	}
	if got != string(want) {
		t.Fatalf("redaction_class=%q want %q payload=%s", got, want, payload)
	}
	return fields
}

func assertNoMarkerInRowsE2E(t *testing.T, rows []e2eOutboxRow, marker string) {
	t.Helper()
	for _, row := range rows {
		if strings.Contains(row.Payload, marker) {
			t.Fatalf("marker %q leaked into outbox row %s(%s): %s",
				marker, row.ID, row.EventType, row.Payload)
		}
	}
}

func drainRelayE2E(t *testing.T, ctx context.Context, relay *evidenceoutbox.Relay, expected int) evidenceoutbox.RelayBatchResult {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	var total evidenceoutbox.RelayBatchResult
	for {
		batch, err := relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("relay ProcessBatch: %v", err)
		}
		total.Claimed += batch.Claimed
		total.Delivered += batch.Delivered
		total.Failed += batch.Failed
		total.Poisoned += batch.Poisoned
		if total.Claimed >= expected {
			return total
		}
		if time.Now().After(deadline) {
			t.Fatalf("relay did not claim expected rows: total=%+v want claimed>=%d", total, expected)
		}
		if batch.Claimed == 0 {
			time.Sleep(50 * time.Millisecond)
		}
	}
}

const (
	projectionPollDeadlineE2E = 5 * time.Second
	projectionPollIntervalE2E = 600 * time.Millisecond
)

func waitForProjectionExactKeyE2E(
	t *testing.T, ctx context.Context, conn driver.Conn,
	orgID, eventID uuid.UUID, aggregateSeq int64, want uint64,
) {
	t.Helper()
	const query = `SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?`
	deadline := time.Now().Add(projectionPollDeadlineE2E)
	var last uint64
	for {
		if err := conn.QueryRow(ctx, query, orgID, eventID, aggregateSeq).Scan(&last); err != nil {
			t.Fatalf("query projected exact key: %v", err)
		}
		if last == want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("projected exact-key rows=%d want %d (org=%s event=%s seq=%d)",
				last, want, orgID, eventID, aggregateSeq)
		}
		time.Sleep(projectionPollIntervalE2E)
	}
}

func waitForProjectionAggregateCountE2E(
	t *testing.T, ctx context.Context, conn driver.Conn,
	orgID uuid.UUID, aggregateID string, want uint64,
) {
	t.Helper()
	const query = `SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND aggregate_id = ?`
	deadline := time.Now().Add(projectionPollDeadlineE2E)
	var last uint64
	for {
		if err := conn.QueryRow(ctx, query, orgID, aggregateID).Scan(&last); err != nil {
			t.Fatalf("query projected aggregate count: %v", err)
		}
		if last == want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("projected aggregate rows=%d want %d (org=%s aggregate=%s)",
				last, want, orgID, aggregateID)
		}
		time.Sleep(projectionPollIntervalE2E)
	}
}

type e2eProjectedRow struct {
	EventType string
	Payload   string
}

func loadProjectedRowsE2E(t *testing.T, ctx context.Context, conn driver.Conn, orgID uuid.UUID) []e2eProjectedRow {
	t.Helper()
	rows, err := conn.Query(ctx,
		`SELECT event_type, payload FROM ibex.evidence_events FINAL WHERE org_id = ?`, orgID)
	if err != nil {
		t.Fatalf("query projected rows: %v", err)
	}
	defer func() { _ = rows.Close() }()
	var out []e2eProjectedRow
	for rows.Next() {
		var row e2eProjectedRow
		if err := rows.Scan(&row.EventType, &row.Payload); err != nil {
			t.Fatalf("scan projected row: %v", err)
		}
		out = append(out, row)
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("iterate projected rows: %v", err)
	}
	return out
}

var e2eEnvelopeFields = map[string]struct{}{
	"redaction_class":         {},
	"tombstone_fence":         {},
	"redaction_proof_version": {},
	"resource_type":           {},
	"resource_id":             {},
	"resource_version":        {},
	"source":                  {},
}

var e2eEventFields = map[string]map[string]struct{}{
	evidenceoutbox.EventTypeRunCommitted: fieldSetE2E(
		"run_id", "request_id", "trace_id", "root_span_id", "checkpoint_id",
		"schema_version", "completeness", "model_id", "token_usage",
	),
	evidenceoutbox.EventTypeSpanCommitted: fieldSetE2E(
		"run_id", "trace_id", "span_id", "parent_span_id", "operation_kind",
		"request_id", "schema_version",
	),
	evidenceoutbox.EventTypeAssemblyMetrics: fieldSetE2E(
		"run_id", "request_id", "trace_id", "metrics",
	),
	evidenceoutbox.EventTypeScoreCandidates: fieldSetE2E(
		"run_id", "request_id", "trace_id", "count",
	),
	evidenceoutbox.EventTypeDirectiveSnap: fieldSetE2E(
		"run_id", "request_id", "trace_id", "directive_version_id", "content_hash",
	),
	evidenceoutbox.EventTypeToolAudit: fieldSetE2E(
		"run_id", "request_id", "trace_id", "tool_name", "idempotency_key",
	),
	evidenceoutbox.EventTypeSessionEvent: fieldSetE2E(
		"session_id", "sequence_number", "event_type", "request_id", "trace_id", "archived_to",
	),
}

func fieldSetE2E(names ...string) map[string]struct{} {
	set := make(map[string]struct{}, len(names))
	for _, name := range names {
		set[name] = struct{}{}
	}
	return set
}

func assertProjectedPayloadAllowlistedE2E(
	t *testing.T, row e2eProjectedRow, sessionID uuid.UUID, requestID string,
) {
	t.Helper()
	eventFields, ok := e2eEventFields[row.EventType]
	if !ok {
		t.Fatalf("unexpected projected event_type %q", row.EventType)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(row.Payload), &fields); err != nil {
		t.Fatalf("parse projected payload (%s): %v", row.EventType, err)
	}
	for key := range fields {
		_, envelope := e2eEnvelopeFields[key]
		_, allowed := eventFields[key]
		if !envelope && !allowed {
			t.Fatalf("projected %s payload has non-allowlisted field %q: %s", row.EventType, key, row.Payload)
		}
	}
	for key := range e2eEnvelopeFields {
		if _, present := fields[key]; !present {
			t.Fatalf("projected %s payload missing envelope field %q: %s", row.EventType, key, row.Payload)
		}
	}
	assertPayloadRedactionClassE2E(t, row.Payload, evidenceoutbox.RedactionClassMetadata)
	assertJSONStringFieldE2E(t, fields, "source", "proxy.session.evidence")
	assertJSONStringFieldE2E(t, fields, "redaction_proof_version", sessionevidence.RedactionProofVersion)
	assertJSONStringFieldE2E(t, fields, "resource_type", "session")
	assertJSONStringFieldE2E(t, fields, "resource_id", sessionID.String())

	var fence evidenceoutbox.TombstoneFence
	if err := json.Unmarshal(fields["tombstone_fence"], &fence); err != nil {
		t.Fatalf("parse projected tombstone_fence: %v", err)
	}
	if fence.ResourceType != "session" || fence.ResourceID != sessionID.String() || fence.ResourceVersion != 1 {
		t.Fatalf("projected tombstone_fence=%+v", fence)
	}
	if row.EventType == evidenceoutbox.EventTypeRunCommitted {
		assertJSONStringFieldE2E(t, fields, "request_id", requestID)
	}
}

func assertJSONStringFieldE2E(t *testing.T, fields map[string]json.RawMessage, key, want string) {
	t.Helper()
	raw, ok := fields[key]
	if !ok {
		t.Fatalf("payload missing field %q", key)
	}
	var got string
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("parse field %q: %v", key, err)
	}
	if got != want {
		t.Fatalf("field %q=%q want %q", key, got, want)
	}
}

func TestIntegration_ProducerRedactionE2EMetadataPathProjectsAllowlistedEnvelope(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	orgID, agentID, sessionID := fx.seedOrgWithSession(t, "producer-redaction-meta")
	ctx := context.Background()

	reqID := "req-e2e-meta-" + uuid.NewString()
	traceID := newE2ETraceID()
	marker := newE2EMarker("SECRET_MARKER")
	now := time.Now().UTC()
	snap := httptrace.AssembleInput{
		RequestID: reqID, OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: traceID, RootSpanID: "1111111111111111", Model: "gpt-4o",
		Usage:        &provider.Usage{InputTokens: 12, OutputTokens: 8},
		Completeness: "complete",
		Timings:      httptrace.RequestTimings{RequestedAt: now, CompletedAt: now},
		Outcome: httptrace.RequestOutcome{
			StatusCode: 200, IsComplete: true,
			// Free-form error code is cleared by BuildCertifiedEvidenceRun before
			// the positive-list sanitizer sees it, keeping this row metadata.
			// This mirrors TestUnit_BuildCertifiedEvidenceRun_ErrorOutcomeRemainsMetadata.
			ErrorCode: marker,
		},
	}
	extras := EvidenceExtras{
		Metrics:        &evidenceoutbox.AssemblyMetrics{TotalMs: 12},
		AssembleSpanID: "1122334455667788",
		Producer:       metadataProducerE2E(sessionID),
	}
	in, err := BuildCertifiedEvidenceRun(ctx, fx.fenceRead, snap, SnapshotMeta{}, extras)
	if err != nil {
		t.Fatalf("BuildCertifiedEvidenceRun: %v", err)
	}
	if in.RedactionClass != evidenceoutbox.RedactionClassMetadata {
		t.Fatalf("redaction class=%q want metadata (dropped=%v)", in.RedactionClass, in)
	}
	if in.Producer == nil ||
		in.Producer.RedactionProofVersion != sessionevidence.RedactionProofVersion ||
		in.Producer.RedactionClass != evidenceoutbox.RedactionClassMetadata ||
		in.Producer.Source != "proxy.session.evidence" {
		t.Fatalf("producer proof=%+v", in.Producer)
	}
	if in.ErrorCode != "" {
		t.Fatalf("free-form error code survived certification: %q", in.ErrorCode)
	}
	for _, span := range in.Spans {
		if span.ErrorCode != "" {
			t.Fatalf("span free-form error code survived certification: %q", span.ErrorCode)
		}
	}

	persisted, err := fx.store.PersistRun(ctx, in)
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	rows := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqID)
	if len(rows) == 0 {
		t.Fatal("expected persisted outbox rows")
	}
	assertOutboxRowsMatchPersistedE2E(t, rows, persisted)
	for _, row := range rows {
		assertPayloadRedactionClassE2E(t, row.Payload, evidenceoutbox.RedactionClassMetadata)
	}
	assertNoMarkerInRowsE2E(t, rows, marker)

	relay := fx.newRelay(t, orgID, agentID)
	result := drainRelayE2E(t, ctx, relay, len(rows))
	if result.Claimed != len(rows) || result.Delivered != len(rows) ||
		result.Failed != 0 || result.Poisoned != 0 {
		t.Fatalf("relay result=%+v want claimed=delivered=%d", result, len(rows))
	}
	rowsAfter := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqID)
	for _, row := range rowsAfter {
		if row.Status != evidenceoutbox.StatusDelivered {
			t.Fatalf("outbox row %s status=%q want delivered (err=%q)", row.ID, row.Status, row.LastError)
		}
	}

	var runCommitted e2eOutboxRow
	for _, row := range rowsAfter {
		if row.EventType == evidenceoutbox.EventTypeRunCommitted {
			runCommitted = row
			break
		}
	}
	if runCommitted.ID == uuid.Nil {
		t.Fatal("run committed outbox row not found")
	}
	waitForProjectionExactKeyE2E(t, ctx, fx.chConn, orgID, runCommitted.EventID, runCommitted.AggregateSeq, 1)
	waitForProjectionAggregateCountE2E(t, ctx, fx.chConn, orgID, reqID, uint64(len(rowsAfter)))

	projected := loadProjectedRowsE2E(t, ctx, fx.chConn, orgID)
	if len(projected) != len(rowsAfter) {
		t.Fatalf("projected rows=%d want %d", len(projected), len(rowsAfter))
	}
	for _, row := range projected {
		if strings.Contains(row.Payload, marker) {
			t.Fatalf("marker %q leaked into projected payload: %s", marker, row.Payload)
		}
		assertProjectedPayloadAllowlistedE2E(t, row, sessionID, reqID)
	}
}

func TestIntegration_ProducerRedactionE2ERedactedPathPoisonsWithoutProjection(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	orgID, agentID, sessionID := fx.seedOrgWithSession(t, "producer-redaction-redacted")
	ctx := context.Background()

	reqID := "req-e2e-redacted-" + uuid.NewString()
	traceID := newE2ETraceID()
	marker := newE2EMarker("SECRET_MARKER")
	now := time.Now().UTC()
	snap := httptrace.AssembleInput{
		RequestID: reqID, OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: traceID, RootSpanID: "1111111111111111",
		// The space is disallowed by the allowlist; the marker only exists in
		// this field so the sanitizer must drop it and downgrade the row.
		Model:        "gpt-4o " + marker,
		Usage:        &provider.Usage{InputTokens: 7, OutputTokens: 5},
		Completeness: "complete",
		Timings:      httptrace.RequestTimings{RequestedAt: now, CompletedAt: now},
		Outcome:      httptrace.RequestOutcome{StatusCode: 200, IsComplete: true},
	}
	extras := EvidenceExtras{
		Metrics:  &evidenceoutbox.AssemblyMetrics{TotalMs: 4},
		Producer: metadataProducerE2E(sessionID),
	}
	in, err := BuildCertifiedEvidenceRun(ctx, fx.fenceRead, snap, SnapshotMeta{}, extras)
	if err != nil {
		t.Fatalf("BuildCertifiedEvidenceRun: %v", err)
	}
	if in.RedactionClass != evidenceoutbox.RedactionClassRedacted {
		t.Fatalf("redaction class=%q want redacted", in.RedactionClass)
	}
	if in.Completeness != "redacted" {
		t.Fatalf("completeness=%q want redacted", in.Completeness)
	}
	if in.ModelID != "" {
		t.Fatalf("disallowed model id survived sanitizer: %q", in.ModelID)
	}
	if in.Producer == nil ||
		in.Producer.RedactionClass != evidenceoutbox.RedactionClassRedacted ||
		in.Producer.RedactionProofVersion != sessionevidence.RedactionProofVersion {
		t.Fatalf("producer proof=%+v", in.Producer)
	}

	persisted, err := fx.store.PersistRun(ctx, in)
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	rows := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqID)
	if len(rows) == 0 {
		t.Fatal("expected persisted outbox rows")
	}
	assertOutboxRowsMatchPersistedE2E(t, rows, persisted)
	for _, row := range rows {
		assertPayloadRedactionClassE2E(t, row.Payload, evidenceoutbox.RedactionClassRedacted)
	}
	assertNoMarkerInRowsE2E(t, rows, marker)

	relay := fx.newRelay(t, orgID, agentID)
	result := drainRelayE2E(t, ctx, relay, len(rows))
	if result.Claimed != len(rows) || result.Poisoned != len(rows) ||
		result.Delivered != 0 || result.Failed != 0 {
		t.Fatalf("relay result=%+v want claimed=poisoned=%d", result, len(rows))
	}
	rowsAfter := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqID)
	for _, row := range rowsAfter {
		if row.Status != evidenceoutbox.StatusPoison {
			t.Fatalf("outbox row %s status=%q want poison (err=%q)", row.ID, row.Status, row.LastError)
		}
		if !strings.Contains(row.LastError, "redacted payload is not projectable") {
			t.Fatalf("outbox row %s last_error=%q want non-projectable redacted error", row.ID, row.LastError)
		}
	}
	waitForProjectionAggregateCountE2E(t, ctx, fx.chConn, orgID, reqID, 0)
}

func TestIntegration_ProducerRedactionE2EProhibitedAndUnclassifiedPoisonWithoutProjection(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	orgID, agentID, sessionID := fx.seedOrgWithSession(t, "producer-redaction-raw")
	ctx := context.Background()

	marker := newE2EMarker("RAW_MARKER")
	now := time.Now().UTC()
	reqProhibited := "req-e2e-prohibited-" + uuid.NewString()
	reqUnclassified := "req-e2e-unclassified-" + uuid.NewString()
	makeRaw := func(requestID string, class evidenceoutbox.RedactionClass) evidenceoutbox.RunInput {
		return evidenceoutbox.RunInput{
			OrgID: orgID, AgentID: &agentID, SessionID: &sessionID,
			RequestID: requestID, TraceID: newE2ETraceID(),
			RootSpanID: "1111111111111111", ModelID: marker,
			Completeness: "complete", Status: "ok",
			CaptureMode: "metadata", SampleDecision: "included",
			// Producer is nil so PersistRun permits the explicit prohibited and
			// empty/unclassified classes; SanitizeRunInput is deliberately not
			// invoked for these direct producer writes.
			RedactionClass: class,
			StartedAt:      now, EndedAt: now,
		}
	}

	prohibitedPersisted, err := fx.store.PersistRun(ctx, makeRaw(reqProhibited, evidenceoutbox.RedactionClassProhibited))
	if err != nil {
		t.Fatalf("PersistRun prohibited: %v", err)
	}
	unclassifiedPersisted, err := fx.store.PersistRun(ctx, makeRaw(reqUnclassified, ""))
	if err != nil {
		t.Fatalf("PersistRun unclassified: %v", err)
	}
	prohibitedRows := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqProhibited)
	unclassifiedRows := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqUnclassified)
	if len(prohibitedRows) == 0 || len(unclassifiedRows) == 0 {
		t.Fatal("expected persisted outbox rows for prohibited and unclassified runs")
	}
	assertOutboxRowsMatchPersistedE2E(t, prohibitedRows, prohibitedPersisted)
	assertOutboxRowsMatchPersistedE2E(t, unclassifiedRows, unclassifiedPersisted)

	prohibitedFields := assertPayloadRedactionClassE2E(t, prohibitedRows[0].Payload, evidenceoutbox.RedactionClassProhibited)
	unclassifiedFields := assertPayloadRedactionClassE2E(t, unclassifiedRows[0].Payload, evidenceoutbox.RedactionClassUnclassified)
	// The raw marker surviving in model_id proves the positive-list sanitizer
	// was not applied to these direct PersistRun inputs.
	assertJSONStringFieldE2E(t, prohibitedFields, "model_id", marker)
	assertJSONStringFieldE2E(t, unclassifiedFields, "model_id", marker)
	if _, present := prohibitedFields["source"]; present {
		t.Fatalf("direct prohibited payload unexpectedly has producer proof: %s", prohibitedRows[0].Payload)
	}
	if _, present := unclassifiedFields["tombstone_fence"]; present {
		t.Fatalf("direct unclassified payload unexpectedly has a fence: %s", unclassifiedRows[0].Payload)
	}

	relay := fx.newRelay(t, orgID, agentID)
	expected := len(prohibitedRows) + len(unclassifiedRows)
	result := drainRelayE2E(t, ctx, relay, expected)
	if result.Claimed != expected || result.Poisoned != expected ||
		result.Delivered != 0 || result.Failed != 0 {
		t.Fatalf("relay result=%+v want claimed=poisoned=%d", result, expected)
	}

	prohibitedAfter := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqProhibited)
	for _, row := range prohibitedAfter {
		if row.Status != evidenceoutbox.StatusPoison {
			t.Fatalf("prohibited row %s status=%q want poison (err=%q)", row.ID, row.Status, row.LastError)
		}
		if !strings.Contains(row.LastError, "payload redaction class is prohibited") {
			t.Fatalf("prohibited row %s last_error=%q want prohibited class error", row.ID, row.LastError)
		}
	}
	unclassifiedAfter := loadOutboxRowsByRequest(t, ctx, fx.admin, orgID, reqUnclassified)
	for _, row := range unclassifiedAfter {
		if row.Status != evidenceoutbox.StatusPoison {
			t.Fatalf("unclassified row %s status=%q want poison (err=%q)", row.ID, row.Status, row.LastError)
		}
		if !strings.Contains(row.LastError, "payload redaction class is unclassified") {
			t.Fatalf("unclassified row %s last_error=%q want unclassified class error", row.ID, row.LastError)
		}
	}
	waitForProjectionAggregateCountE2E(t, ctx, fx.chConn, orgID, reqProhibited, 0)
	waitForProjectionAggregateCountE2E(t, ctx, fx.chConn, orgID, reqUnclassified, 0)
}
