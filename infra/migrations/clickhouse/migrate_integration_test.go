//go:build integration

package clickhouse

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"
)

// Test compose maps native 9000 → host 9003 (dev uses 9002).
const defaultTestMigrateDSN = "clickhouse://default:ibextest@localhost:9003?database=ibex&x-multi-statement=true&x-migrations-table-engine=MergeTree"

var requiredLLMTraceColumns = []string{
	"request_id", "org_id", "agent_id", "session_id", "checkpoint_id",
	"model", "provider", "is_streaming",
	"input_tokens", "output_tokens", "total_tokens",
	"auth_latency_ms", "directive_latency_ms", "provider_ttfb_ms", "total_latency_ms",
	"status_code", "is_complete", "error_code",
	"requested_at", "completed_at", "event_date",
	"original_model", "fallback_model", "fallback_reason",
	"trace_id", "root_span_id", "directive_version_id", "context_assembly_ms",
	"score_schema", "completeness",
}

func testMigrateConn() Conn {
	if dsn := strings.TrimSpace(os.Getenv("CLICKHOUSE_TEST_NATIVE_DSN")); dsn != "" {
		return ParseConn(dsn)
	}
	if dsn := strings.TrimSpace(os.Getenv("CLICKHOUSE_TEST_DSN")); dsn != "" {
		return ParseConn(dsn)
	}
	return ParseConn(defaultTestMigrateDSN)
}

func openTestCH(t *testing.T) *sql.DB {
	t.Helper()
	dsn := testMigrateConn().String()
	u := strings.Replace(dsn, "clickhouse://", "tcp://", 1)
	db, err := sql.Open("clickhouse", u)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		t.Skipf("clickhouse not available: %v", err)
	}
	return db
}

func resetClickHouse(t *testing.T, db *sql.DB) {
	t.Helper()
	ctx := context.Background()
	drops := []string{
		`DROP VIEW IF EXISTS ibex.usage_facts_effective`,
		`DROP TABLE IF EXISTS ibex.usage_fact_events`,
		`DROP TABLE IF EXISTS ibex.evidence_events`,
		`DROP TABLE IF EXISTS ibex.usage_facts`,
		`DROP TABLE IF EXISTS ibex.evidence_assembly_metrics`,
		`DROP TABLE IF EXISTS ibex.evidence_spans`,
		`DROP TABLE IF EXISTS ibex.mcp_tool_calls`,
		`DROP TABLE IF EXISTS ibex.llm_traces`,
		`DROP TABLE IF EXISTS ibex.schema_migrations`,
		`DROP TABLE IF EXISTS default.schema_migrations`,
		`DROP TABLE IF EXISTS schema_migrations`,
	}
	for _, q := range drops {
		if _, err := db.ExecContext(ctx, q); err != nil {
			t.Fatalf("reset %q: %v", q, err)
		}
	}
}

func TestIntegration_Migrate_UpIsIdempotent(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)

	if err := Up(conn); err != nil {
		t.Fatalf("first up: %v", err)
	}
	if err := Up(conn); err != nil {
		t.Fatalf("second up: %v", err)
	}
	v, dirty, err := Version(conn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || v != 8 {
		t.Fatalf("version=%d dirty=%v want 8/clean", v, dirty)
	}
}

func TestIntegration_Migrate_SchemaAndTTL(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)
	if err := Up(conn); err != nil {
		t.Fatalf("up: %v", err)
	}
	assertRequiredColumns(t, db)
	assertNoContentColumns(t, db)
	assertCreateTableDDL(t, db)
	assertMCPToolCallsTable(t, db)
	assertEvidencePlaneTables(t, db)
}

func assertEvidencePlaneTables(t *testing.T, db *sql.DB) {
	t.Helper()
	assertEvidenceSpansTable(t, db)
	assertEvidenceAssemblyMetricsTable(t, db)
	assertEvidenceEventsTable(t, db)
}

func assertEvidenceSpansTable(t *testing.T, db *sql.DB) {
	t.Helper()
	assertTableCount(t, db, "evidence_spans", 1)
	got := loadTableColumns(t, db, "evidence_spans")
	for _, col := range []string{
		"event_id", "org_id", "request_id", "trace_id", "span_id",
		"parent_span_id", "operation_kind", "status", "started_at", "event_date",
	} {
		if _, ok := got[col]; !ok {
			t.Errorf("evidence_spans missing column %s", col)
		}
	}
	assertCreateHasTTLAndOrder(t, db, "evidence_spans", "org_id", "trace_id", "span_id")
}

func assertEvidenceAssemblyMetricsTable(t *testing.T, db *sql.DB) {
	t.Helper()
	assertTableCount(t, db, "evidence_assembly_metrics", 1)
	got := loadTableColumns(t, db, "evidence_assembly_metrics")
	for _, col := range []string{
		"org_id", "request_id", "trace_id", "span_id",
		"budget_calculation_ms", "ranking_ms", "total_ms",
		"candidates_evaluated", "recorded_at", "event_date",
	} {
		if _, ok := got[col]; !ok {
			t.Errorf("evidence_assembly_metrics missing column %s", col)
		}
	}
	assertCreateHasTTLAndOrder(t, db, "evidence_assembly_metrics", "org_id", "request_id", "recorded_at")
}

func assertEvidenceEventsTable(t *testing.T, db *sql.DB) {
	t.Helper()
	assertTableCount(t, db, "evidence_events", 1)
	got := loadTableColumns(t, db, "evidence_events")
	for _, col := range []string{
		"org_id", "event_id", "aggregate_id", "aggregate_seq", "schema_version",
		"event_type", "redaction_class", "resource_type", "resource_id",
		"resource_version", "payload", "received_at", "event_date",
	} {
		if _, ok := got[col]; !ok {
			t.Errorf("evidence_events missing column %s", col)
		}
	}
	assertCreateHasTTLAndOrder(t, db, "evidence_events", "org_id", "event_id", "aggregate_seq")
}

func loadTableColumns(t *testing.T, db *sql.DB, table string) map[string]struct{} {
	t.Helper()
	q, ok := systemColumnsQuery(table)
	if !ok {
		t.Fatalf("unknown table %s", table)
	}
	rows, err := db.QueryContext(context.Background(), q)
	if err != nil {
		t.Fatalf("%s columns: %v", table, err)
	}
	defer func() { _ = rows.Close() }()
	got := map[string]struct{}{}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			t.Fatal(err)
		}
		got[name] = struct{}{}
	}
	if err := rows.Err(); err != nil {
		t.Fatal(err)
	}
	return got
}

func systemColumnsQuery(table string) (string, bool) {
	switch table {
	case "evidence_spans":
		return `
		SELECT name FROM system.columns
		WHERE database = 'ibex' AND table = 'evidence_spans'`, true
	case "evidence_assembly_metrics":
		return `
		SELECT name FROM system.columns
		WHERE database = 'ibex' AND table = 'evidence_assembly_metrics'`, true
	case "evidence_events":
		return `
		SELECT name FROM system.columns
		WHERE database = 'ibex' AND table = 'evidence_events'`, true
	default:
		return "", false
	}
}

func assertCreateHasTTLAndOrder(t *testing.T, db *sql.DB, table string, orderParts ...string) {
	t.Helper()
	createSQL := showCreateEvidenceTable(t, db, table)
	if !strings.Contains(createSQL, "event_date + toIntervalDay(90)") &&
		!strings.Contains(createSQL, "event_date + INTERVAL 90 DAY") {
		t.Fatalf("%s expected 90-day TTL, got: %s", table, createSQL)
	}
	gotOrder := orderByKeys(createSQL)
	if len(gotOrder) == 0 {
		t.Fatalf("%s expected ORDER BY, got: %s", table, createSQL)
	}
	if !orderKeysMatch(gotOrder, orderParts) {
		t.Fatalf("%s ORDER BY=%v want keys %v in: %s", table, gotOrder, orderParts, createSQL)
	}
}

func showCreateEvidenceTable(t *testing.T, db *sql.DB, table string) string {
	t.Helper()
	var q string
	switch table {
	case "evidence_spans":
		q = `SHOW CREATE TABLE ibex.evidence_spans`
	case "evidence_assembly_metrics":
		q = `SHOW CREATE TABLE ibex.evidence_assembly_metrics`
	case "evidence_events":
		q = `SHOW CREATE TABLE ibex.evidence_events`
	default:
		t.Fatalf("unknown table %s", table)
	}
	var createSQL string
	if err := db.QueryRowContext(context.Background(), q).Scan(&createSQL); err != nil {
		t.Fatalf("show create %s: %v", table, err)
	}
	return createSQL
}

func assertMCPToolCallsTable(t *testing.T, db *sql.DB) {
	t.Helper()
	assertTableCount(t, db, "mcp_tool_calls", 1)
	got := loadMCPToolCallColumns(t, db)
	assertMCPRequiredColumns(t, got)
	assertMCPForbiddenColumns(t, got)
}

func loadMCPToolCallColumns(t *testing.T, db *sql.DB) map[string]struct{} {
	t.Helper()
	rows, err := db.QueryContext(context.Background(), `
		SELECT name FROM system.columns
		WHERE database = 'ibex' AND table = 'mcp_tool_calls'`)
	if err != nil {
		t.Fatalf("mcp columns: %v", err)
	}
	defer func() { _ = rows.Close() }()
	got := map[string]struct{}{}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			t.Fatal(err)
		}
		got[name] = struct{}{}
	}
	if err := rows.Err(); err != nil {
		t.Fatal(err)
	}
	return got
}

func assertMCPRequiredColumns(t *testing.T, got map[string]struct{}) {
	t.Helper()
	for _, col := range []string{
		"request_id", "org_id", "agent_id", "tool_name",
		"latency_ms", "success", "error_code", "requested_at", "event_date",
		"tool_version", "descriptor_hash", "scope", "scope_ok", "decision",
		"principal_id", "token_id", "policy_source", "policy_snapshot_id",
		"policy_snapshot_digest", "policy_epoch",
	} {
		if _, ok := got[col]; !ok {
			t.Errorf("mcp_tool_calls missing column %s", col)
		}
	}
}

func assertMCPForbiddenColumns(t *testing.T, got map[string]struct{}) {
	t.Helper()
	for _, forbidden := range []string{
		"content", "query", "arguments", "argument", "payload",
		"prompt", "result", "memory_content",
	} {
		if _, ok := got[forbidden]; ok {
			t.Errorf("mcp_tool_calls must not store content column %s", forbidden)
		}
	}
}

func assertRequiredColumns(t *testing.T, db *sql.DB) {
	t.Helper()
	cols := loadColumnNames(t, db)
	assertMissingColumns(t, cols)
	assertExtraColumns(t, cols)
}

func assertMissingColumns(t *testing.T, cols map[string]struct{}) {
	t.Helper()
	for _, c := range requiredLLMTraceColumns {
		if _, ok := cols[c]; !ok {
			t.Errorf("missing column %s", c)
		}
	}
}

func assertExtraColumns(t *testing.T, cols map[string]struct{}) {
	t.Helper()
	required := requiredColumnSet()
	for name := range cols {
		if !required[name] {
			t.Errorf("unexpected column %s", name)
		}
	}
}

func requiredColumnSet() map[string]bool {
	out := make(map[string]bool, len(requiredLLMTraceColumns))
	for _, c := range requiredLLMTraceColumns {
		out[c] = true
	}
	return out
}

func assertNoContentColumns(t *testing.T, db *sql.DB) {
	t.Helper()
	cols := loadColumnNames(t, db)
	for _, forbidden := range []string{"prompt", "completion", "prompt_text", "completion_text", "messages", "content", "prompt_payload"} {
		if _, ok := cols[forbidden]; ok {
			t.Errorf("content column must not exist: %s", forbidden)
		}
	}
}

func assertCreateTableDDL(t *testing.T, db *sql.DB) {
	t.Helper()
	var createSQL string
	if err := db.QueryRowContext(context.Background(), `SHOW CREATE TABLE ibex.llm_traces`).Scan(&createSQL); err != nil {
		t.Fatalf("show create: %v", err)
	}
	if !strings.Contains(createSQL, "event_date + toIntervalDay(90)") &&
		!strings.Contains(createSQL, "event_date + INTERVAL 90 DAY") {
		t.Fatalf("expected event_date 90-day TTL, got: %s", createSQL)
	}
	if !strings.Contains(createSQL, "org_id") || !strings.Contains(createSQL, "ORDER BY") {
		t.Fatalf("expected ORDER BY org_id, got: %s", createSQL)
	}
}

func assertTableCount(t *testing.T, db *sql.DB, name string, want uint64) {
	t.Helper()
	allowed := map[string]struct{}{
		"mcp_tool_calls":            {},
		"llm_traces":                {},
		"evidence_spans":            {},
		"evidence_assembly_metrics": {},
		"evidence_events":           {},
		"usage_facts":               {},
		"usage_fact_events":         {},
	}
	if _, ok := allowed[name]; !ok {
		t.Fatalf("unknown table %s", name)
	}
	var n uint64
	q := "SELECT count() FROM system.tables WHERE database = ? AND name = ?"
	if err := db.QueryRowContext(context.Background(), q, "ibex", name).Scan(&n); err != nil {
		t.Fatalf("count tables %s: %v", name, err)
	}
	if n != want {
		t.Fatalf("table %s count=%d want=%d", name, n, want)
	}
}

func loadColumnNames(t *testing.T, db *sql.DB) map[string]struct{} {
	t.Helper()
	rows, err := db.QueryContext(context.Background(), `
		SELECT name FROM system.columns
		WHERE database = 'ibex' AND table = 'llm_traces'`)
	if err != nil {
		t.Fatalf("columns: %v", err)
	}
	defer func() { _ = rows.Close() }()
	cols := map[string]struct{}{}
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			t.Fatal(err)
		}
		cols[name] = struct{}{}
	}
	if err := rows.Err(); err != nil {
		t.Fatal(err)
	}
	return cols
}

func TestIntegration_Migrate_ExplainUsesPrimaryKey(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)
	if err := Up(conn); err != nil {
		t.Fatalf("up: %v", err)
	}
	insertSampleTrace(t, db)
	out := strings.ToLower(explainOrgAgentQuery(t, db))
	if !strings.Contains(out, "org_id") {
		t.Fatalf("EXPLAIN did not indicate org_id key usage: %s", out)
	}
}

func insertSampleTrace(t *testing.T, db *sql.DB) {
	t.Helper()
	_ = db // schema assertions use database/sql; inserts use HTTP JSONEachRow below.
	dsn, err := url.Parse(testMigrateConn().String())
	if err != nil {
		t.Fatalf("parse insert DSN: %v", err)
	}
	request, err := sampleTraceRequest(dsn)
	if err != nil {
		t.Fatalf("build insert request: %v", err)
	}
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatalf("send insert request: %v", err)
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		body, _ := io.ReadAll(response.Body)
		t.Fatalf("insert HTTP status=%d body=%s", response.StatusCode, strconv.Quote(string(body)))
	}
}

func sampleTraceRequest(dsn *url.URL) (*http.Request, error) {
	httpPort := os.Getenv("CLICKHOUSE_HTTP_PORT")
	if httpPort == "" {
		httpPort = map[string]string{"9000": "8124", "9002": "8123", "9003": "8124"}[dsn.Port()]
	}
	if httpPort == "" {
		httpPort = "8123"
	}
	insertURL := url.URL{Scheme: "http", Host: dsn.Hostname() + ":" + httpPort, Path: "/"}
	insertURL.RawQuery = url.Values{
		"database": []string{"ibex"},
		"query": []string{`INSERT INTO ibex.llm_traces (
request_id, org_id, agent_id, session_id, checkpoint_id,
model, provider, is_streaming, input_tokens, output_tokens, total_tokens,
auth_latency_ms, directive_latency_ms, provider_ttfb_ms, total_latency_ms,
status_code, is_complete, error_code, requested_at, completed_at
) FORMAT JSONEachRow`},
	}.Encode()
	when := time.Now().UTC().Format("2006-01-02 15:04:05.000")
	row, err := json.Marshal(map[string]any{
		"request_id": "req-1", "org_id": "11111111-1111-1111-1111-111111111111",
		"agent_id": "22222222-2222-2222-2222-222222222222", "session_id": nil,
		"checkpoint_id": nil, "model": "gpt-4o", "provider": "openai",
		"is_streaming": false, "input_tokens": 10, "output_tokens": 20, "total_tokens": 30,
		"auth_latency_ms": 1, "directive_latency_ms": 2, "provider_ttfb_ms": 100,
		"total_latency_ms": 5, "status_code": 200, "is_complete": true, "error_code": "",
		"requested_at": when, "completed_at": when,
	})
	if err != nil {
		return nil, fmt.Errorf("marshal insert row: %w", err)
	}
	request, err := http.NewRequestWithContext(context.Background(), http.MethodPost, insertURL.String(), bytes.NewReader(append(row, '\n')))
	if err != nil {
		return nil, err
	}
	q := dsn.Query()
	request.SetBasicAuth(q.Get("username"), q.Get("password"))
	return request, nil
}
func explainOrgAgentQuery(t *testing.T, db *sql.DB) string {
	t.Helper()
	rows, err := db.QueryContext(context.Background(), `
		EXPLAIN indexes = 1
		SELECT request_id
		FROM ibex.llm_traces
		WHERE org_id = '11111111-1111-1111-1111-111111111111'
		  AND agent_id = '22222222-2222-2222-2222-222222222222'
		  AND requested_at >= now64(3) - INTERVAL 1 DAY
		LIMIT 1`)
	if err != nil {
		t.Fatalf("explain: %v", err)
	}
	defer func() { _ = rows.Close() }()
	return scanExplainText(t, rows)
}

func scanExplainText(t *testing.T, rows *sql.Rows) string {
	t.Helper()
	cols, err := rows.Columns()
	if err != nil {
		t.Fatal(err)
	}
	var b strings.Builder
	vals := make([]any, len(cols))
	ptrs := make([]any, len(cols))
	for i := range vals {
		ptrs[i] = &vals[i]
	}
	for rows.Next() {
		if err := rows.Scan(ptrs...); err != nil {
			t.Fatal(err)
		}
		for _, v := range vals {
			b.WriteString(stringifyScan(v))
			b.WriteByte(' ')
		}
	}
	if err := rows.Err(); err != nil {
		t.Fatal(err)
	}
	return b.String()
}

func stringifyScan(v any) string {
	switch t := v.(type) {
	case nil:
		return ""
	case []byte:
		return string(t)
	case string:
		return t
	default:
		return ""
	}
}

func mustMigrateUp(t *testing.T, conn Conn) {
	t.Helper()
	if err := Up(conn); err != nil {
		t.Fatalf("up: %v", err)
	}
}

func mustMigrateDown(t *testing.T, conn Conn, label string) {
	t.Helper()
	if err := Down(conn); err != nil {
		t.Fatalf("down %s: %v", label, err)
	}
}

func assertMCPRichAuditRolledBack(t *testing.T, db *sql.DB) {
	t.Helper()
	cols := loadMCPToolCallColumns(t, db)
	for _, col := range []string{
		"tool_version", "descriptor_hash", "scope", "scope_ok", "decision",
		"principal_id", "token_id", "policy_source", "policy_snapshot_id",
		"policy_snapshot_digest", "policy_epoch",
	} {
		if _, ok := cols[col]; ok {
			t.Errorf("down 000008 left %s column behind", col)
		}
	}
}

func TestIntegration_Migrate_DownUpRoundTrip(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)

	mustMigrateUp(t, conn)
	assertTableCount(t, db, "usage_facts", 1)
	assertTableCount(t, db, "usage_fact_events", 1)
	assertViewCount(t, db, "usage_facts_effective", 1)
	mustMigrateDown(t, conn, "mcp rich audit")
	assertMCPRichAuditRolledBack(t, db)
	assertTableCount(t, db, "usage_facts", 1)
	assertTableCount(t, db, "usage_fact_events", 1)
	assertViewCount(t, db, "usage_facts_effective", 1)
	assertTableCount(t, db, "evidence_events", 1)
	mustMigrateDown(t, conn, "usage_fact_events")
	assertTableCount(t, db, "usage_fact_events", 0)
	assertViewCount(t, db, "usage_facts_effective", 0)
	assertTableCount(t, db, "usage_facts", 1)
	assertTableCount(t, db, "evidence_events", 1)
	mustMigrateDown(t, conn, "evidence_events")
	assertTableCount(t, db, "evidence_events", 0)
	assertTableCount(t, db, "usage_facts", 1)
	mustMigrateDown(t, conn, "usage_facts")
	assertTableCount(t, db, "usage_facts", 0)
	assertTableCount(t, db, "llm_traces", 1)
	mustMigrateDown(t, conn, "evidence_plane")
	assertTableCount(t, db, "evidence_spans", 0)
	mustMigrateUp(t, conn)
	assertTableCount(t, db, "usage_facts", 1)
	assertTableCount(t, db, "usage_fact_events", 1)
	assertViewCount(t, db, "usage_facts_effective", 1)
	assertTableCount(t, db, "evidence_events", 1)
	assertMCPRequiredColumns(t, loadMCPToolCallColumns(t, db))
}
