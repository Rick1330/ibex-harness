//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/lib/pq"
)

// 000101 adds the provisional append-only memory revision ledger and backfills
// it from the lifecycle outbox. Forward-only in production (ADR-0098); the down
// file exists for clean dev rollback and refuses once any history row exists.
const memoryRevisionLedgerVersion = 101

var ledgerSeedTime = time.Date(2026, time.December, 1, 12, 30, 0, 0, time.UTC)

const insertLedgerRowSQL = `
	INSERT INTO ibex_core.memory_revision_ledger
		(org_id, memory_id, revision, event_type, occurred_at)
	VALUES ($1::uuid, $2::uuid, $3, $4, $5)`

const updateLedgerRowSQL = `
	UPDATE ibex_core.memory_revision_ledger
	SET event_type = 'purged'
	WHERE org_id = $1::uuid AND memory_id = $2::uuid`

const deleteLedgerRowSQL = `
	DELETE FROM ibex_core.memory_revision_ledger
	WHERE org_id = $1::uuid AND memory_id = $2::uuid`

type ledgerHistorySeed struct {
	orgID, memoryID string
	eventType       string
	revision        int64
	occurredAt      time.Time
}

func TestMemoryRevisionLedger_UpDownUp(t *testing.T) {
	f := newMigrationFixture(t, memoryRevisionLedgerVersion)

	requireLedgerTable(t, f.ctx, f.db, true)
	assertCoreTableRLS(t, f.ctx, coreTableRLSCheck{
		db:     f.db,
		table:  "memory_revision_ledger",
		expect: coreTableRLSFlags{enabled: true, forced: true},
	})

	downToVersion(t, f.dsn, memoryRevisionLedgerVersion-1)
	requireVersion(t, f.dsn, memoryRevisionLedgerVersion-1)
	requireLedgerTable(t, f.ctx, f.db, false)

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up after clean down: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	requireLedgerTable(t, f.ctx, f.db, true)
}

func TestMemoryRevisionLedger_BackfillsOutboxHistory(t *testing.T) {
	f := newMigrationFixture(t, memoryRevisionLedgerVersion)
	downToVersion(t, f.dsn, memoryRevisionLedgerVersion-1)

	orgA, _ := seedTwoOrgsWithAgents(t, f.ctx, f.db)
	seed := ledgerHistorySeed{
		orgID:      orgA,
		memoryID:   uuid.NewString(),
		revision:   2,
		eventType:  "forgotten",
		occurredAt: ledgerSeedTime,
	}
	insertOutboxHistory(t, f.ctx, f.db, seed)
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up with outbox history: %v", err)
	}
	requireBackfilledLedgerRow(t, f.ctx, f.db, seed)
}

func TestMemoryRevisionLedger_DownRefusedWhileRowsExist(t *testing.T) {
	f := newMigrationFixture(t, memoryRevisionLedgerVersion)

	orgA, _ := seedTwoOrgsWithAgents(t, f.ctx, f.db)
	insertLedgerRow(t, f.ctx, f.db, ledgerHistorySeed{
		orgID:      orgA,
		memoryID:   uuid.NewString(),
		revision:   1,
		eventType:  "forgotten",
		occurredAt: ledgerSeedTime,
	})
	requireDownRefused(t, f.ctx, f.db, downRefusal{
		file:    "000101_memory_revision_ledger.down.sql",
		message: "refusing destructive 000101 rollback while memory revision ledger rows exist",
	})
	requireVersion(t, f.dsn, f.head)
}

func TestMemoryRevisionLedger_ConsumerContract(t *testing.T) {
	f := newMigrationFixture(t, memoryRevisionLedgerVersion)
	orgA, orgB := seedTwoOrgsWithAgents(t, f.ctx, f.db)
	env := ledgerContractEnv{
		t:       t,
		ctx:     f.ctx,
		db:      f.db,
		tenants: tenantPair{orgA: orgA, orgB: orgB},
	}
	memoryID := uuid.NewString()
	for _, orgID := range []string{orgA, orgB} {
		insertLedgerRow(t, f.ctx, f.db, ledgerHistorySeed{
			orgID:      orgID,
			memoryID:   memoryID,
			revision:   1,
			eventType:  "created",
			occurredAt: ledgerSeedTime,
		})
	}
	env.requireIsolationFor(memoryID)
	env.requireAppCrossTenantInsertRefused()
	env.requireAllowedInserts(memoryID)
	env.requireAppMutationRefused(memoryID)
}

type ledgerContractEnv struct {
	t       *testing.T
	ctx     context.Context
	db      *sql.DB
	tenants tenantPair
}

func (e ledgerContractEnv) requireIsolationFor(memoryID string) {
	e.t.Helper()
	err := withRoleTx(e.ctx, e.db, "ibex_app", func(tx *sql.Tx) error {
		var count int
		var orgID string
		if _, err := tx.ExecContext(e.ctx,
			`SELECT set_config('app.current_org_id', $1, true)`, e.tenants.orgA); err != nil {
			return err
		}
		if err := tx.QueryRowContext(e.ctx, `
			SELECT count(*) FROM ibex_core.memory_revision_ledger
			WHERE memory_id = $1::uuid`, memoryID).Scan(&count); err != nil {
			return err
		}
		if count != 1 {
			return fmt.Errorf("org A app role saw %d ledger rows for %s, want 1", count, memoryID)
		}
		if err := tx.QueryRowContext(e.ctx, `
			SELECT org_id::text FROM ibex_core.memory_revision_ledger
			WHERE memory_id = $1::uuid`, memoryID).Scan(&orgID); err != nil {
			return err
		}
		if orgID != e.tenants.orgA {
			return fmt.Errorf("visible ledger row belongs to org %s, want %s", orgID, e.tenants.orgA)
		}
		return nil
	})
	if err != nil {
		e.t.Fatalf("RLS isolation: %v", err)
	}
}

type ledgerInsert struct {
	role        string
	actorOrgID  string
	targetOrgID string
	memoryID    string
	eventType   string
	revision    int64
}

func (e ledgerContractEnv) insertLedgerAs(insert ledgerInsert) error {
	e.t.Helper()
	return withRoleTx(e.ctx, e.db, insert.role, func(tx *sql.Tx) error {
		if _, err := tx.ExecContext(e.ctx,
			`SELECT set_config('app.current_org_id', $1, true)`, insert.actorOrgID); err != nil {
			return err
		}
		// nosemgrep: go_sql_rule-concat-sqli - literal statement with $N bind parameters; nothing is concatenated into the SQL.
		_, err := tx.ExecContext(e.ctx, insertLedgerRowSQL,
			insert.targetOrgID, insert.memoryID, insert.revision, insert.eventType, ledgerSeedTime)
		return err
	})
}

func (e ledgerContractEnv) requireLedgerInsertSucceeds(insert ledgerInsert, what string) {
	e.t.Helper()
	if err := e.insertLedgerAs(insert); err != nil {
		e.t.Fatalf("%s: %v", what, err)
	}
}

func (e ledgerContractEnv) requireAppCrossTenantInsertRefused() {
	e.t.Helper()
	err := e.insertLedgerAs(ledgerInsert{
		role:        "ibex_app",
		actorOrgID:  e.tenants.orgA,
		targetOrgID: e.tenants.orgB,
		memoryID:    uuid.NewString(),
		revision:    1,
		eventType:   "created",
	})
	_ = requireSQLState(e.t, err, "42501", "ibex_app cross-tenant ledger insert")
}

func (e ledgerContractEnv) requireAllowedInserts(memoryID string) {
	e.t.Helper()
	cases := []struct {
		role, eventType, what string
		revision              int64
	}{
		{"ibex_app", "forgotten", "ibex_app own-tenant ledger insert", 2},
		{"ibex_purge", "purged", "ibex_purge ledger insert", 3},
	}
	for _, tc := range cases {
		e.requireLedgerInsertSucceeds(ledgerInsert{
			role:        tc.role,
			actorOrgID:  e.tenants.orgA,
			targetOrgID: e.tenants.orgA,
			memoryID:    memoryID,
			revision:    tc.revision,
			eventType:   tc.eventType,
		}, tc.what)
	}
}

func (e ledgerContractEnv) requireAppMutationRefused(memoryID string) {
	e.t.Helper()
	for _, statement := range []struct{ name, sql string }{
		{"UPDATE", updateLedgerRowSQL},
		{"DELETE", deleteLedgerRowSQL},
	} {
		err := withRoleTx(e.ctx, e.db, "ibex_app", func(tx *sql.Tx) error {
			if _, err := tx.ExecContext(e.ctx,
				`SELECT set_config('app.current_org_id', $1, true)`, e.tenants.orgA); err != nil {
				return err
			}
			// nosemgrep: go_sql_rule-concat-sqli - literal statement with $N bind parameters; nothing is concatenated into the SQL.
			_, execErr := tx.ExecContext(e.ctx, statement.sql, e.tenants.orgA, memoryID)
			return execErr
		})
		requireLedgerWriteRejected(e.t, err, "ibex_app "+statement.name)
	}
}

func requireLedgerTable(t *testing.T, ctx context.Context, db *sql.DB, want bool) {
	t.Helper()
	var exists bool
	err := db.QueryRowContext(ctx, `
		SELECT EXISTS (
			SELECT 1 FROM information_schema.tables
			WHERE table_schema = 'ibex_core' AND table_name = 'memory_revision_ledger'
		)`).Scan(&exists)
	if err != nil {
		t.Fatalf("check memory_revision_ledger table: %v", err)
	}
	if exists != want {
		t.Fatalf("ibex_core.memory_revision_ledger present = %v, want %v", exists, want)
	}
}

func insertOutboxHistory(t *testing.T, ctx context.Context, db *sql.DB, seed ledgerHistorySeed) {
	t.Helper()
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli - literal statement with $N bind parameters; nothing is concatenated into the SQL.
		_, execErr := tx.ExecContext(ctx, `
			INSERT INTO ibex_core.memory_lifecycle_outbox
				(org_id, memory_id, revision, event_type, occurred_at)
			VALUES ($1::uuid, $2::uuid, $3, $4, $5)`,
			seed.orgID, seed.memoryID, seed.revision, seed.eventType, seed.occurredAt)
		return execErr
	})
	if err != nil {
		t.Fatalf("insert outbox history: %v", err)
	}
}

func insertLedgerRow(t *testing.T, ctx context.Context, db *sql.DB, seed ledgerHistorySeed) {
	t.Helper()
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli - literal statement with $N bind parameters; nothing is concatenated into the SQL.
		_, execErr := tx.ExecContext(ctx, insertLedgerRowSQL,
			seed.orgID, seed.memoryID, seed.revision, seed.eventType, seed.occurredAt)
		return execErr
	})
	if err != nil {
		t.Fatalf("insert ledger row: %v", err)
	}
}

type backfilledLedgerRow struct {
	orgID, memoryID, eventType string
	revision, schemaVersion    int64
	occurredAt                 time.Time
}

func readBackfilledLedgerRow(
	ctx context.Context, db *sql.DB, want ledgerHistorySeed,
) (backfilledLedgerRow, error) {
	var got backfilledLedgerRow
	err := withAppRole(ctx, db, func(tx *sql.Tx) error {
		if _, err := tx.ExecContext(ctx,
			`SELECT set_config('app.current_org_id', $1, true)`, want.orgID); err != nil {
			return err
		}
		return tx.QueryRowContext(ctx, `
			SELECT org_id::text, memory_id::text, revision, schema_version, event_type, occurred_at
			FROM ibex_core.memory_revision_ledger
			WHERE org_id = $1::uuid AND memory_id = $2::uuid`,
			want.orgID, want.memoryID).Scan(
			&got.orgID, &got.memoryID, &got.revision, &got.schemaVersion,
			&got.eventType, &got.occurredAt)
	})
	return got, err
}

func ledgerRowMismatch(got backfilledLedgerRow, want ledgerHistorySeed) bool {
	if got.orgID != want.orgID || got.memoryID != want.memoryID {
		return true
	}
	if got.revision != want.revision || got.schemaVersion != 1 {
		return true
	}
	if got.eventType != want.eventType {
		return true
	}
	return !got.occurredAt.Equal(want.occurredAt)
}

func requireBackfilledLedgerRow(t *testing.T, ctx context.Context, db *sql.DB, want ledgerHistorySeed) {
	t.Helper()
	got, err := readBackfilledLedgerRow(ctx, db, want)
	if err != nil {
		t.Fatalf("read backfilled ledger row: %v", err)
	}
	if ledgerRowMismatch(got, want) {
		t.Fatalf("backfilled row = (%s,%s,%d,%d,%s,%s), want (%s,%s,%d,1,%s,%s)",
			got.orgID, got.memoryID, got.revision, got.schemaVersion,
			got.eventType, got.occurredAt,
			want.orgID, want.memoryID, want.revision, want.eventType, want.occurredAt)
	}
}

func requireLedgerWriteRejected(t *testing.T, err error, what string) {
	t.Helper()
	if err == nil {
		t.Fatalf("%s succeeded, want refusal", what)
	}
	var pqErr *pq.Error
	if !errors.As(err, &pqErr) {
		t.Fatalf("%s error = %v, want PostgreSQL refusal", what, err)
	}
	if string(pqErr.Code) != "42501" && string(pqErr.Code) != "P0001" {
		t.Fatalf("%s SQLSTATE = %s (%s), want 42501 or P0001",
			what, pqErr.Code, pqErr.Message)
	}
}
