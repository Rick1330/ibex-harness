//go:build integration

package clickhouse

import (
	"context"
	"database/sql"
	"strings"
	"testing"
)

// assertViewCount checks whether a ClickHouse view exists.
func assertViewCount(t *testing.T, db *sql.DB, name string, want uint64) {
	t.Helper()
	var n uint64
	q := "SELECT count() FROM system.tables WHERE database = ? AND name = ? AND engine = 'View'"
	if err := db.QueryRowContext(context.Background(), q, "ibex", name).Scan(&n); err != nil {
		t.Fatalf("count view %s: %v", name, err)
	}
	if n != want {
		t.Fatalf("view %s count=%d want=%d", name, n, want)
	}
}

// assertUsageFactEventsTableDDL pins the ADR-0101 worker projection shape so
// a DDL change cannot silently drop FINAL or partition pruning.
func assertUsageFactEventsTableDDL(t *testing.T, db *sql.DB) {
	t.Helper()
	var createSQL string
	if err := db.QueryRowContext(context.Background(), `SHOW CREATE TABLE ibex.usage_fact_events`).Scan(&createSQL); err != nil {
		t.Fatalf("show create usage_fact_events: %v", err)
	}
	if strings.Contains(strings.ToUpper(createSQL), " TTL ") {
		t.Fatalf("usage_fact_events must have no TTL, got: %s", createSQL)
	}
	for _, want := range []string{
		"ReplacingMergeTree(received_at)",
		"PARTITION BY toYYYYMM(occurred_at)",
	} {
		if !strings.Contains(createSQL, want) {
			t.Fatalf("usage_fact_events DDL missing %q: %s", want, createSQL)
		}
	}
	keys := orderByKeys(createSQL)
	wantKeys := []string{"org_id", "event_id"}
	if len(keys) != len(wantKeys) || !orderKeysMatch(keys, wantKeys) {
		t.Fatalf("usage_fact_events ORDER BY keys=%v want=%v", keys, wantKeys)
	}
}

// assertUsageFactsEffectiveViewDDL pins the legacy-union and FINAL view.
func assertUsageFactsEffectiveViewDDL(t *testing.T, db *sql.DB) {
	t.Helper()
	var createViewSQL string
	if err := db.QueryRowContext(context.Background(), `SHOW CREATE VIEW ibex.usage_facts_effective`).Scan(&createViewSQL); err != nil {
		t.Fatalf("show create usage_facts_effective: %v", err)
	}
	view := strings.Join(strings.Fields(createViewSQL), " ")
	for _, want := range []string{
		"FROM ibex.usage_facts UNION ALL",
		"FROM ibex.usage_fact_events FINAL",
	} {
		if !strings.Contains(view, want) {
			t.Fatalf("usage_facts_effective view missing %q: %s", want, createViewSQL)
		}
	}
	if strings.Contains(strings.ToUpper(view), "LIMIT 1 BY") {
		t.Fatalf("usage_facts_effective must not rank with LIMIT 1 BY: %s", createViewSQL)
	}
}

func TestIntegration_UsageFacts_NoTTLAndOrderBy(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)
	if err := Up(conn); err != nil {
		t.Fatalf("up: %v", err)
	}
	// This package shares the compose database with later integration tests.
	// Restore the current schema after asserting this test's rollback behavior.
	t.Cleanup(func() {
		if err := Up(conn); err != nil {
			t.Errorf("restore ClickHouse test schema: %v", err)
		}
	})
	assertTableCount(t, db, "usage_facts", 1)
	assertTableCount(t, db, "usage_fact_events", 1)
	assertViewCount(t, db, "usage_facts_effective", 1)
	assertUsageFactEventsTableDDL(t, db)
	assertUsageFactsEffectiveViewDDL(t, db)

	var createSQL string
	if err := db.QueryRowContext(context.Background(), `SHOW CREATE TABLE ibex.usage_facts`).Scan(&createSQL); err != nil {
		t.Fatalf("show create: %v", err)
	}
	upper := strings.ToUpper(createSQL)
	if strings.Contains(upper, " TTL ") {
		t.Fatalf("usage_facts must have no TTL, got: %s", createSQL)
	}
	if !strings.Contains(createSQL, "org_id") || !strings.Contains(createSQL, "ORDER BY") {
		t.Fatalf("expected ORDER BY org_id, got: %s", createSQL)
	}
	keys := orderByKeys(createSQL)
	want := []string{"org_id", "agent_id", "occurred_at"}
	if !orderKeysMatch(keys, want) {
		t.Fatalf("ORDER BY keys=%v want=%v", keys, want)
	}

	rollbackUsageFacts(t, conn, db)
}

func rollbackUsageFacts(t *testing.T, conn Conn, db *sql.DB) {
	t.Helper()
	if err := Down(conn); err != nil {
		t.Fatalf("down mcp rich audit: %v", err)
	}
	assertTableCount(t, db, "usage_fact_events", 1)
	assertViewCount(t, db, "usage_facts_effective", 1)
	if err := Down(conn); err != nil {
		t.Fatalf("down usage_fact_events: %v", err)
	}
	assertTableCount(t, db, "usage_fact_events", 0)
	assertViewCount(t, db, "usage_facts_effective", 0)
	if err := Down(conn); err != nil {
		t.Fatalf("down evidence_events: %v", err)
	}
	assertTableCount(t, db, "evidence_events", 0)
	if err := Down(conn); err != nil {
		t.Fatalf("down usage_facts: %v", err)
	}
	assertTableCount(t, db, "usage_facts", 0)
}

func insertSampleUsageFact(t *testing.T, db *sql.DB) {
	t.Helper()
	_, err := db.ExecContext(context.Background(), `
		INSERT INTO ibex.usage_facts (
			request_id, org_id, agent_id, provider, model,
			input_tokens, output_tokens, total_tokens,
			estimated_cost_cents, rate_card_version, completeness, occurred_at
		) VALUES (
			'test-req', generateUUIDv4(), generateUUIDv4(), 'openai', 'gpt-4o',
			10, 20, 30,
			5, '1', 'partial', now64(3)
		)`)
	if err != nil {
		t.Fatalf("insert usage_facts: %v", err)
	}
}
