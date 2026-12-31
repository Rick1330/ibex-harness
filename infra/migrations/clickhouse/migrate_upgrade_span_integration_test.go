//go:build integration

package clickhouse

import (
	"context"
	"database/sql"
	"testing"
	"time"

	"github.com/golang-migrate/migrate/v4"
)

const upgradeSpanSentinelPayload = "upgrade-span-sentinel"

// TestIntegration_ClickHouseUpgradeSpanPreservesEvidenceEvents pins the P1-22
// residual: a ClickHouse schema upgrade from 000006 to current head must keep
// existing tenant rows in ibex.evidence_events across up, down, and up again.
func TestIntegration_ClickHouseUpgradeSpanPreservesEvidenceEvents(t *testing.T) {
	conn := testMigrateConn()
	db := openTestCH(t)
	defer db.Close()
	resetClickHouse(t, db)
	// This package shares the compose database with later integration tests.
	// Restore the current schema after the upgrade span assertions.
	t.Cleanup(func() {
		if err := Up(conn); err != nil {
			t.Errorf("restore ClickHouse test schema: %v", err)
		}
	})

	applyUpgradeSteps(t, conn, 6)
	assertMigrationVersion(t, conn, 6)
	assertTableCount(t, db, "evidence_events", 1)

	insertEvidenceEventSentinel(t, db)
	assertEvidenceEventSentinel(t, db, 1)

	mustMigrateUp(t, conn)
	assertMigrationVersionAbove(t, conn, 6)
	assertTableCount(t, db, "evidence_events", 1)
	assertEvidenceEventSentinel(t, db, 1)
	assertViewCount(t, db, "usage_facts_effective", 1)

	mustMigrateDown(t, conn, "mcp rich audit")
	assertEvidenceEventSentinel(t, db, 1)

	mustMigrateUp(t, conn)
	assertMigrationVersionAbove(t, conn, 6)
	assertEvidenceEventSentinel(t, db, 1)
}

func applyUpgradeSteps(t *testing.T, conn Conn, steps int) {
	t.Helper()
	err := withMigrate(conn, func(m *migrate.Migrate) error {
		return ignoreNoChange(m.Steps(steps))
	})
	if err != nil {
		t.Fatalf("migrate steps(%d): %v", steps, err)
	}
}

func assertMigrationVersion(t *testing.T, conn Conn, want uint) {
	t.Helper()
	v, dirty, err := Version(conn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || v != want {
		t.Fatalf("version=%d dirty=%v want=%d/clean", v, dirty, want)
	}
}

func assertMigrationVersionAbove(t *testing.T, conn Conn, floor uint) {
	t.Helper()
	v, dirty, err := Version(conn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || v <= floor {
		t.Fatalf("version=%d dirty=%v want >%d/clean", v, dirty, floor)
	}
}

func insertEvidenceEventSentinel(t *testing.T, db *sql.DB) {
	t.Helper()
	tx, err := db.Begin()
	if err != nil {
		t.Fatalf("begin evidence_events insert: %v", err)
	}
	stmt, err := tx.Prepare(`
		INSERT INTO ibex.evidence_events (
			org_id, event_id, aggregate_id, aggregate_seq, schema_version,
			event_type, redaction_class, resource_type, resource_id,
			resource_version, payload, received_at
		) VALUES (
			toUUID(?), toUUID(?), ?, ?, ?,
			?, ?, ?, ?,
			?, ?, ?
		)`)
	if err != nil {
		_ = tx.Rollback()
		t.Fatalf("prepare evidence_events insert: %v", err)
	}
	defer func() { _ = stmt.Close() }()
	_, err = stmt.Exec(
		"11111111-1111-1111-1111-111111111111",
		"22222222-2222-2222-2222-222222222222",
		"upgrade-span-agg", int64(1), "v1",
		"evidence.test", "none", "memory", "res-1",
		int64(1), upgradeSpanSentinelPayload, time.Now().UTC(),
	)
	if err != nil {
		_ = tx.Rollback()
		t.Fatalf("exec evidence_events sentinel: %v", err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit evidence_events sentinel: %v", err)
	}
}

func assertEvidenceEventSentinel(t *testing.T, db *sql.DB, want uint64) {
	t.Helper()
	var n uint64
	err := db.QueryRowContext(context.Background(),
		`SELECT count() FROM ibex.evidence_events WHERE payload = ?`,
		upgradeSpanSentinelPayload,
	).Scan(&n)
	if err != nil {
		t.Fatalf("count evidence_events sentinel: %v", err)
	}
	if n != want {
		t.Fatalf("evidence_events sentinel count=%d want=%d", n, want)
	}
}
