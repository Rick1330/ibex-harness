//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

// 000093-000096 (ADR-0104 M2a) add the idempotency ledger reconciliation
// schema: 000093 adds operation_scope, the reconcile bookkeeping columns, and
// named CHECK invariants as NOT VALID; 000094 validates those constraints in
// its own transaction; 000095 builds the partial index for due reconciling
// rows CONCURRENTLY; 000096 guards the index's shape and validity. The worker
// capability role and SECURITY DEFINER helpers are deliberately not part of
// these migrations.
const (
	idempotencyReconciliationBaseVersion     = 92
	idempotencyReconciliationColumnsVersion  = 93
	idempotencyReconciliationValidateVersion = 94
	idempotencyReconciliationIndexVersion    = 95
	idempotencyReconciliationVersion         = 96
	reconciliationDueIndex                   = "idx_idempotency_ledger_reconcile_due"
	reconciliationDownFile                   = "000093_idempotency_reconciliation.down.sql"
	reconciliationDownMessage                = "refusing destructive 000093 rollback"
)

const insertReconciliationLedgerSQL = `
	INSERT INTO ibex_core.idempotency_ledger (
		organization_id, agent_id, dedupe_key, request_hash, state,
		status_code, response_payload, lease_expires_at,
		operation_scope, reconcile_attempts, reconcile_reason,
		reconcile_next_attempt_at, reconcile_lease_expires_at, reconcile_last_error
	) VALUES (
		$1::uuid, $2::uuid, $3, $4, $5,
		$6, $7, $8,
		$9, $10, $11,
		$12, $13, $14
	) RETURNING id::text`

// insertLegacyReconciliationLedgerSQL writes a pre-000093 row using only the
// columns migration 000043 created.
const insertLegacyReconciliationLedgerSQL = `
	INSERT INTO ibex_core.idempotency_ledger (
		organization_id, agent_id, dedupe_key, request_hash, state,
		status_code, response_payload, lease_expires_at
	) VALUES (
		$1::uuid, $2::uuid, $3, $4, $5,
		$6, $7, $8
	) RETURNING id::text`

var reconciliationConstraintNames = []string{
	"idempotency_ledger_operation_scope_check",
	"idempotency_ledger_reconcile_attempts_check",
	"idempotency_ledger_reconcile_reason_check",
	"idempotency_ledger_reconcile_last_error_check",
	"idempotency_ledger_reconcile_state_check",
}

type reconciliationColumnWant struct {
	name, dataType, nullable, defaultValue string
}

var reconciliationColumnWants = []reconciliationColumnWant{
	{name: "operation_scope", dataType: "text", nullable: "YES", defaultValue: ""},
	{name: "reconcile_attempts", dataType: "integer", nullable: "NO", defaultValue: "0"},
	{name: "reconcile_reason", dataType: "text", nullable: "YES", defaultValue: ""},
	{name: "reconcile_next_attempt_at", dataType: "timestamp with time zone", nullable: "YES", defaultValue: ""},
	{name: "reconcile_lease_expires_at", dataType: "timestamp with time zone", nullable: "YES", defaultValue: ""},
	{name: "reconcile_last_error", dataType: "text", nullable: "YES", defaultValue: ""},
}

type idempotencyReconciliationFixture struct {
	t       *testing.T
	ctx     context.Context
	db      *sql.DB
	dsn     string
	head    uint
	orgID   string
	agentID string
}

type reconciliationLedgerSeed struct {
	dedupeKey               string
	state                   string
	statusCode              sql.NullInt64
	responsePayload         []byte
	leaseExpiresAt          sql.NullTime
	operationScope          sql.NullString
	reconcileAttempts       int
	reconcileReason         sql.NullString
	reconcileNextAttemptAt  sql.NullTime
	reconcileLeaseExpiresAt sql.NullTime
	reconcileLastError      sql.NullString
}

func newIdempotencyReconciliationFixture(t *testing.T) idempotencyReconciliationFixture {
	t.Helper()
	m := newMigrationFixture(t, idempotencyReconciliationVersion)
	orgID, agentID := seedReconciliationTenant(t, m.ctx, m.db)
	return idempotencyReconciliationFixture{
		t: t, ctx: m.ctx, db: m.db, dsn: m.dsn, head: m.head,
		orgID: orgID, agentID: agentID,
	}
}

func seedReconciliationTenant(t *testing.T, ctx context.Context, db *sql.DB) (string, string) {
	t.Helper()
	slug := "reconcile-" + uuid.NewString()[:8]
	var orgID, agentID string
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		var err error
		orgID, err = insertOrg(ctx, tx, "Reconciliation Org", slug)
		if err != nil {
			return err
		}
		if err := insertUserAndAgent(ctx, tx, orgID, userAgentSeed{
			email: slug + "@example.com",
			name:  "Reconciliation User",
			agent: "Reconciliation Agent",
			slug:  slug,
		}); err != nil {
			return err
		}
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
		return tx.QueryRowContext(ctx, `
			SELECT id::text FROM ibex_core.agents
			WHERE org_id = $1::uuid AND slug = $2`, orgID, slug).Scan(&agentID)
	})
	if err != nil {
		t.Fatalf("seed reconciliation tenant: %v", err)
	}
	return orgID, agentID
}

func (f idempotencyReconciliationFixture) insertRow(seed reconciliationLedgerSeed) (string, error) {
	if seed.dedupeKey == "" {
		seed.dedupeKey = "key-" + uuid.NewString()
	}
	var id string
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- literal statement with $N bound arguments; no value is concatenated into the SQL.
		return tx.QueryRowContext(f.ctx, insertReconciliationLedgerSQL,
			f.orgID, f.agentID, seed.dedupeKey, strings.Repeat("a", 64), seed.state,
			seed.statusCode, seed.responsePayload, seed.leaseExpiresAt,
			seed.operationScope, seed.reconcileAttempts, seed.reconcileReason,
			seed.reconcileNextAttemptAt, seed.reconcileLeaseExpiresAt, seed.reconcileLastError,
		).Scan(&id)
	})
	return id, err
}

func (f idempotencyReconciliationFixture) mustInsertRow(
	t *testing.T, seed reconciliationLedgerSeed,
) string {
	t.Helper()
	id, err := f.insertRow(seed)
	if err != nil {
		t.Fatalf("insert reconciliation ledger row state=%s: %v", seed.state, err)
	}
	return id
}

func (f idempotencyReconciliationFixture) mustInsertLegacyRow(
	t *testing.T, seed reconciliationLedgerSeed,
) string {
	t.Helper()
	var id string
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- literal statement with $N bound arguments; no value is concatenated into the SQL.
		return tx.QueryRowContext(f.ctx, insertLegacyReconciliationLedgerSQL,
			f.orgID, f.agentID, "legacy-"+uuid.NewString(), strings.Repeat("b", 64),
			seed.state, seed.statusCode, seed.responsePayload, seed.leaseExpiresAt,
		).Scan(&id)
	})
	if err != nil {
		t.Fatalf("insert legacy ledger row state=%s: %v", seed.state, err)
	}
	return id
}

type reconciliationInsertCase struct {
	name     string
	seed     reconciliationLedgerSeed
	wantCode string
}

func requireReconciliationInsert(
	t *testing.T, f idempotencyReconciliationFixture, tc reconciliationInsertCase,
) {
	t.Helper()
	_, err := f.insertRow(tc.seed)
	if tc.wantCode == "" {
		if err != nil {
			t.Fatalf("%s: insert rejected: %v", tc.name, err)
		}
		return
	}
	requireSQLState(t, err, tc.wantCode, tc.name)
}

func runReconciliationInsertCases(t *testing.T, cases []reconciliationInsertCase) {
	t.Helper()
	f := newIdempotencyReconciliationFixture(t)
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			requireReconciliationInsert(t, f, tc)
		})
	}
}

type reconciliationColumnInfo struct {
	dataType     string
	nullable     string
	defaultValue string
	exists       bool
}

func reconciliationColumnMetadata(
	t *testing.T, ctx context.Context, db *sql.DB, name string,
) reconciliationColumnInfo {
	t.Helper()
	var info reconciliationColumnInfo
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	err := db.QueryRowContext(ctx, `
		SELECT data_type, is_nullable, COALESCE(column_default, '')
		  FROM information_schema.columns
		 WHERE table_schema = 'ibex_core'
		   AND table_name = 'idempotency_ledger'
		   AND column_name = $1`, name,
	).Scan(&info.dataType, &info.nullable, &info.defaultValue)
	if errors.Is(err, sql.ErrNoRows) {
		return info
	}
	if err != nil {
		t.Fatalf("read column %s metadata: %v", name, err)
	}
	info.exists = true
	return info
}

func requireReconciliationColumns(
	t *testing.T, ctx context.Context, db *sql.DB, want bool,
) {
	t.Helper()
	for _, expect := range reconciliationColumnWants {
		info := reconciliationColumnMetadata(t, ctx, db, expect.name)
		if info.exists != want {
			t.Fatalf("column %s exists = %v, want %v", expect.name, info.exists, want)
		}
		if want {
			requireColumnMetadata(t, expect, info)
		}
	}
}

func requireColumnMetadata(
	t *testing.T, expect reconciliationColumnWant, info reconciliationColumnInfo,
) {
	t.Helper()
	if info.dataType != expect.dataType {
		t.Fatalf("column %s data_type = %q, want %q", expect.name, info.dataType, expect.dataType)
	}
	if info.nullable != expect.nullable {
		t.Fatalf("column %s nullable = %q, want %q", expect.name, info.nullable, expect.nullable)
	}
	if info.defaultValue != expect.defaultValue {
		t.Fatalf("column %s default = %q, want %q", expect.name, info.defaultValue, expect.defaultValue)
	}
}

type reconciliationConstraintInfo struct {
	exists    bool
	validated bool
}

func reconciliationConstraintMetadata(
	t *testing.T, ctx context.Context, db *sql.DB, name string,
) reconciliationConstraintInfo {
	t.Helper()
	var info reconciliationConstraintInfo
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	err := db.QueryRowContext(ctx, `
		SELECT convalidated
		  FROM pg_constraint
		 WHERE conrelid = 'ibex_core.idempotency_ledger'::regclass
		   AND conname = $1
		   AND contype = 'c'`, name,
	).Scan(&info.validated)
	if errors.Is(err, sql.ErrNoRows) {
		return info
	}
	if err != nil {
		t.Fatalf("read constraint %s metadata: %v", name, err)
	}
	info.exists = true
	return info
}

type reconciliationConstraintState struct {
	exists    bool
	validated bool
}

func requireReconciliationConstraints(
	t *testing.T, ctx context.Context, db *sql.DB, want bool,
) {
	t.Helper()
	requireReconciliationConstraintState(t, ctx, db, reconciliationConstraintState{
		exists: want, validated: want,
	})
}

// requireReconciliationConstraintState asserts each named CHECK exists (or
// does not) and, when it exists, whether PostgreSQL has validated it yet.
// 000093 leaves them NOT VALID and 000094 validates them.
func requireReconciliationConstraintState(
	t *testing.T, ctx context.Context, db *sql.DB, want reconciliationConstraintState,
) {
	t.Helper()
	for _, name := range reconciliationConstraintNames {
		info := reconciliationConstraintMetadata(t, ctx, db, name)
		if info.exists != want.exists {
			t.Fatalf("constraint %s exists = %v, want %v", name, info.exists, want.exists)
		}
		if want.exists && info.validated != want.validated {
			t.Fatalf("constraint %s validated = %v, want %v", name, info.validated, want.validated)
		}
	}
}

func requireReconciliationIndex(
	t *testing.T, ctx context.Context, db *sql.DB, want bool,
) {
	t.Helper()
	definition, err := indexDefinition(ctx, db, reconciliationDueIndex)
	if err != nil {
		t.Fatalf("read index %s: %v", reconciliationDueIndex, err)
	}
	present := definition != ""
	if present != want {
		t.Fatalf("index %s present = %v, want %v", reconciliationDueIndex, present, want)
	}
	if !want {
		return
	}
	requireIndexDefinition(t, definition)
	requireIndexCatalogFlags(t, ctx, db)
}

func requireIndexDefinition(t *testing.T, definition string) {
	t.Helper()
	for _, fragment := range []string{
		"ON ibex_core.idempotency_ledger USING btree (reconcile_next_attempt_at)",
		"WHERE",
		"reconciling",
	} {
		if !strings.Contains(definition, fragment) {
			t.Fatalf("index %s definition %q missing %q", reconciliationDueIndex, definition, fragment)
		}
	}
}

func reconciliationIndexCatalogFlags(
	t *testing.T, ctx context.Context, db *sql.DB,
) (bool, bool) {
	t.Helper()
	var valid, ready bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters; no concatenation or formatting.
	err := db.QueryRowContext(ctx, `
		SELECT i.indisvalid, i.indisready
		  FROM pg_index i
		 WHERE i.indexrelid = to_regclass('ibex_core.idx_idempotency_ledger_reconcile_due')`,
	).Scan(&valid, &ready)
	if err != nil {
		t.Fatalf("read index %s catalog flags: %v", reconciliationDueIndex, err)
	}
	return valid, ready
}

func requireIndexCatalogFlags(t *testing.T, ctx context.Context, db *sql.DB) {
	t.Helper()
	valid, ready := reconciliationIndexCatalogFlags(t, ctx, db)
	if !valid {
		t.Fatalf("index %s indisvalid=false, want true", reconciliationDueIndex)
	}
	if !ready {
		t.Fatalf("index %s indisready=false, want true", reconciliationDueIndex)
	}
}

func (f idempotencyReconciliationFixture) requireLedgerState(
	t *testing.T, id, wantState string,
) {
	t.Helper()
	var state string
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
		return tx.QueryRowContext(f.ctx, `
			SELECT state FROM ibex_core.idempotency_ledger
			WHERE id = $1::uuid`, id).Scan(&state)
	})
	if err != nil {
		t.Fatalf("read ledger state for %s: %v", id, err)
	}
	if state != wantState {
		t.Fatalf("ledger state = %q, want %q", state, wantState)
	}
}

func requireLedgerDefaults(
	t *testing.T, ctx context.Context, db *sql.DB, id string,
) {
	t.Helper()
	var attempts int
	var scope sql.NullString
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
		return tx.QueryRowContext(ctx, `
			SELECT reconcile_attempts, operation_scope
			  FROM ibex_core.idempotency_ledger
			 WHERE id = $1::uuid`, id).Scan(&attempts, &scope)
	})
	if err != nil {
		t.Fatalf("read ledger reconciliation defaults for %s: %v", id, err)
	}
	if attempts != 0 {
		t.Fatalf("ledger reconcile_attempts = %d, want 0", attempts)
	}
	if scope.Valid {
		t.Fatalf("ledger operation_scope = %+v, want NULL", scope)
	}
}

func TestIdempotencyReconciliation_SchemaShape(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)

	requireVersion(t, f.dsn, f.head)
	requireReconciliationColumns(t, f.ctx, f.db, true)
	requireReconciliationConstraints(t, f.ctx, f.db, true)
	requireReconciliationIndex(t, f.ctx, f.db, true)
}

func cleanMigrationVersion(t *testing.T, dsn string) uint {
	t.Helper()
	current, dirty, err := Version(dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty {
		t.Fatalf("dirty at v%d", current)
	}
	return current
}

func stepOneMigration(t *testing.T, dsn string) {
	t.Helper()
	m, err := newMigrate(dsn)
	if err != nil {
		t.Fatalf("migrate instance: %v", err)
	}
	err = m.Steps(1)
	closeMigrate(m)
	if err != nil {
		t.Fatalf("step migration: %v", err)
	}
}

// applyMigrationStepsTo advances from the clean current version to target,
// letting a test observe the schema between individual migration files.
func applyMigrationStepsTo(t *testing.T, dsn string, target uint) {
	t.Helper()
	current := cleanMigrationVersion(t, dsn)
	if current >= target {
		t.Fatalf("version = %d, cannot step up to %d", current, target)
	}
	// Step one migration at a time: migration version numbers are not
	// guaranteed contiguous, so Steps(target-current) under-counts when a
	// version is absent.
	for current != target {
		if current > target {
			t.Fatalf("version overshot target %d at v%d", target, current)
		}
		stepOneMigration(t, dsn)
		current = cleanMigrationVersion(t, dsn)
	}
	requireVersion(t, dsn, target)
}

// TestIdempotencyReconciliation_MigrationChain proves each migration step has
// the intended lock-safe shape: 000093 adds columns and NOT VALID constraints
// without the index, 000094 validates the constraints, 000095 creates the
// concurrent index, and 000096 accepts the valid index. New writes are
// constrained even before validation.
func TestIdempotencyReconciliation_MigrationChain(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)

	downToVersion(t, f.dsn, idempotencyReconciliationBaseVersion)
	requireReconciliationColumns(t, f.ctx, f.db, false)
	requireReconciliationConstraints(t, f.ctx, f.db, false)
	requireReconciliationIndex(t, f.ctx, f.db, false)

	claimedID := f.mustInsertLegacyRow(t, reconciliationLedgerSeed{
		state:          "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
	})
	finalizedID := f.mustInsertLegacyRow(t, reconciliationLedgerSeed{
		state:           "finalized",
		statusCode:      sql.NullInt64{Int64: 200, Valid: true},
		responsePayload: []byte(`{"ok":true}`),
	})

	applyMigrationStepsTo(t, f.dsn, idempotencyReconciliationColumnsVersion)
	requireReconciliationColumns(t, f.ctx, f.db, true)
	requireReconciliationConstraintState(t, f.ctx, f.db, reconciliationConstraintState{exists: true})
	requireReconciliationIndex(t, f.ctx, f.db, false)
	requireReconciliationInsert(t, f, reconciliationInsertCase{
		name:     "NOT VALID constraint still rejects new invalid rows",
		seed:     reconciliationLedgerSeed{state: "claimed", reconcileAttempts: -1},
		wantCode: "23514",
	})
	f.requireLedgerState(t, claimedID, "claimed")
	f.requireLedgerState(t, finalizedID, "finalized")

	applyMigrationStepsTo(t, f.dsn, idempotencyReconciliationValidateVersion)
	requireReconciliationConstraintState(t, f.ctx, f.db, reconciliationConstraintState{exists: true, validated: true})
	requireReconciliationIndex(t, f.ctx, f.db, false)

	applyMigrationStepsTo(t, f.dsn, idempotencyReconciliationIndexVersion)
	requireReconciliationIndex(t, f.ctx, f.db, true)

	applyMigrationStepsTo(t, f.dsn, f.head)
	requireReconciliationConstraintState(t, f.ctx, f.db, reconciliationConstraintState{exists: true, validated: true})
	requireReconciliationIndex(t, f.ctx, f.db, true)
}

func TestIdempotencyReconciliation_LegacyRowsRemainValid(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)

	// Rewind to 000092 so these rows exist before 000093 adds the reconciliation
	// columns and constraints, mirroring a live-table upgrade.
	downToVersion(t, f.dsn, idempotencyReconciliationBaseVersion)
	requireReconciliationColumns(t, f.ctx, f.db, false)
	claimedID := f.mustInsertLegacyRow(t, reconciliationLedgerSeed{
		state:          "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
	})
	finalizedID := f.mustInsertLegacyRow(t, reconciliationLedgerSeed{
		state:           "finalized",
		statusCode:      sql.NullInt64{Int64: 200, Valid: true},
		responsePayload: []byte(`{"ok":true}`),
	})

	if err := Up(f.dsn); err != nil {
		t.Fatalf("up 000093 over legacy rows: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	requireReconciliationColumns(t, f.ctx, f.db, true)
	requireReconciliationConstraints(t, f.ctx, f.db, true)
	requireReconciliationIndex(t, f.ctx, f.db, true)
	f.requireLedgerState(t, claimedID, "claimed")
	f.requireLedgerState(t, finalizedID, "finalized")
	requireLedgerDefaults(t, f.ctx, f.db, claimedID)
	requireLedgerDefaults(t, f.ctx, f.db, finalizedID)
}

func TestIdempotencyReconciliation_OperationScopeConstraints(t *testing.T) {
	runReconciliationInsertCases(t, []reconciliationInsertCase{
		{
			name: "empty operation_scope rejected",
			seed: reconciliationLedgerSeed{
				state: "claimed", operationScope: sql.NullString{String: "", Valid: true},
			},
			wantCode: "23514",
		},
		{
			name: "oversized operation_scope rejected",
			seed: reconciliationLedgerSeed{
				state:          "claimed",
				operationScope: sql.NullString{String: strings.Repeat("s", 129), Valid: true},
			},
			wantCode: "23514",
		},
		{
			name: "maximum operation_scope accepted",
			seed: reconciliationLedgerSeed{
				state:          "claimed",
				operationScope: sql.NullString{String: strings.Repeat("s", 128), Valid: true},
			},
		},
	})
}

func TestIdempotencyReconciliation_ReconcileFieldConstraints(t *testing.T) {
	runReconciliationInsertCases(t, []reconciliationInsertCase{
		{
			name:     "negative reconcile_attempts rejected",
			seed:     reconciliationLedgerSeed{state: "claimed", reconcileAttempts: -1},
			wantCode: "23514",
		},
		{
			name: "oversized reconcile_reason rejected",
			seed: reconciliationLedgerSeed{
				state:           "claimed",
				reconcileReason: sql.NullString{String: strings.Repeat("r", 129), Valid: true},
			},
			wantCode: "23514",
		},
		{
			name: "oversized reconcile_last_error rejected",
			seed: reconciliationLedgerSeed{
				state:              "claimed",
				reconcileLastError: sql.NullString{String: strings.Repeat("e", 257), Valid: true},
			},
			wantCode: "23514",
		},
	})
}

func TestIdempotencyReconciliation_StateCheckConstraints(t *testing.T) {
	nextAttempt := sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true}
	activeLease := sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true}
	runReconciliationInsertCases(t, []reconciliationInsertCase{
		{
			name:     "reconciling requires reconcile_next_attempt_at",
			seed:     reconciliationLedgerSeed{state: "reconciling"},
			wantCode: "23514",
		},
		{
			name: "reconciling forbids claim lease_expires_at",
			seed: reconciliationLedgerSeed{
				state:                  "reconciling",
				leaseExpiresAt:         activeLease,
				reconcileNextAttemptAt: nextAttempt,
			},
			wantCode: "23514",
		},
		{
			name: "reconciling valid with reconcile lease only",
			seed: reconciliationLedgerSeed{
				state:                   "reconciling",
				reconcileAttempts:       1,
				reconcileReason:         sql.NullString{String: "ambiguous finalize", Valid: true},
				reconcileNextAttemptAt:  nextAttempt,
				reconcileLeaseExpiresAt: activeLease,
				reconcileLastError:      sql.NullString{String: "timeout", Valid: true},
			},
		},
		{
			name: "failed_terminal forbids claim lease_expires_at",
			seed: reconciliationLedgerSeed{
				state:          "failed_terminal",
				leaseExpiresAt: activeLease,
			},
			wantCode: "23514",
		},
		{
			name: "failed_terminal valid without claim lease",
			seed: reconciliationLedgerSeed{
				state:             "failed_terminal",
				reconcileAttempts: 5,
				reconcileReason:   sql.NullString{String: "max attempts", Valid: true},
			},
		},
	})
}

func TestIdempotencyReconciliation_DownRefusesUnresolvedRows(t *testing.T) {
	for _, tc := range []struct {
		name string
		seed reconciliationLedgerSeed
	}{
		{
			name: "reconciling",
			seed: reconciliationLedgerSeed{
				state:                  "reconciling",
				reconcileNextAttemptAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
			},
		},
		{
			name: "failed_terminal",
			seed: reconciliationLedgerSeed{state: "failed_terminal"},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newIdempotencyReconciliationFixture(t)
			f.mustInsertRow(t, tc.seed)

			requireDownRefused(t, f.ctx, f.db, downRefusal{
				file:    reconciliationDownFile,
				message: reconciliationDownMessage,
			})
			requireVersion(t, f.dsn, f.head)
		})
	}
}

func TestIdempotencyReconciliation_DownUpRoundTrip(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)
	claimedID := f.mustInsertRow(t, reconciliationLedgerSeed{
		state:          "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
	})
	finalizedID := f.mustInsertRow(t, reconciliationLedgerSeed{
		state:           "finalized",
		statusCode:      sql.NullInt64{Int64: 201, Valid: true},
		responsePayload: []byte(`{"created":true}`),
	})

	downToVersion(t, f.dsn, idempotencyReconciliationBaseVersion)
	requireVersion(t, f.dsn, idempotencyReconciliationBaseVersion)
	requireReconciliationColumns(t, f.ctx, f.db, false)
	requireReconciliationConstraints(t, f.ctx, f.db, false)
	requireReconciliationIndex(t, f.ctx, f.db, false)
	f.requireLedgerState(t, claimedID, "claimed")
	f.requireLedgerState(t, finalizedID, "finalized")

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up after clean down: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	requireReconciliationColumns(t, f.ctx, f.db, true)
	requireReconciliationConstraints(t, f.ctx, f.db, true)
	requireReconciliationIndex(t, f.ctx, f.db, true)
	requireLedgerDefaults(t, f.ctx, f.db, claimedID)
	requireLedgerDefaults(t, f.ctx, f.db, finalizedID)
}

// TestIdempotencyReconciliation_IndexGuardRefusesInvalidIndex proves 000096
// stops a retry of 000095 from silently accepting an INVALID index left behind
// by an interrupted CONCURRENTLY build, names the repair, and succeeds after
// the advertised repair is applied.
func TestIdempotencyReconciliation_IndexGuardRefusesInvalidIndex(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)
	t.Cleanup(func() { resetSchema(t, f.db) })
	downToVersion(t, f.dsn, idempotencyReconciliationValidateVersion)

	createInvalidReconciliationIndex(t, f.ctx, f)
	valid, _ := reconciliationIndexCatalogFlags(t, f.ctx, f.db)
	if valid {
		t.Fatal("expected INVALID reconciliation index before Up")
	}

	err := Up(f.dsn)
	if err == nil {
		t.Fatal("expected 000096 to refuse the INVALID reconciliation index")
	}
	for _, want := range []string{
		reconciliationDueIndex,
		"INVALID",
		"DROP INDEX CONCURRENTLY ibex_core." + reconciliationDueIndex + ";",
		"migrate force 94",
		"migrate up",
	} {
		if !strings.Contains(err.Error(), want) {
			t.Fatalf("guard error does not contain %q: %v", want, err)
		}
	}

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := f.db.ExecContext(f.ctx,
		`DROP INDEX CONCURRENTLY ibex_core.idx_idempotency_ledger_reconcile_due`); err != nil {
		t.Fatalf("repair drop invalid index: %v", err)
	}
	if err := Force(f.dsn, idempotencyReconciliationValidateVersion); err != nil {
		t.Fatalf("force 94: %v", err)
	}
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up after repair: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	requireReconciliationIndex(t, f.ctx, f.db, true)
}

// TestIdempotencyReconciliation_IndexGuardRefusesNonIndex proves 000096 also
// refuses a non-index relation wearing the index name and names the repair.
func TestIdempotencyReconciliation_IndexGuardRefusesNonIndex(t *testing.T) {
	f := newIdempotencyReconciliationFixture(t)
	t.Cleanup(func() { resetSchema(t, f.db) })
	downToVersion(t, f.dsn, idempotencyReconciliationValidateVersion)

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := f.db.ExecContext(f.ctx, `
		CREATE TABLE ibex_core.idx_idempotency_ledger_reconcile_due (org_id uuid)`); err != nil {
		t.Fatalf("create non-index relation: %v", err)
	}

	err := Up(f.dsn)
	if err == nil {
		t.Fatal("expected 000096 to refuse the non-index relation")
	}
	for _, want := range []string{
		reconciliationDueIndex,
		"is not an index",
		"migrate force 94",
		"migrate up",
	} {
		if !strings.Contains(err.Error(), want) {
			t.Fatalf("guard error does not contain %q: %v", want, err)
		}
	}

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := f.db.ExecContext(f.ctx,
		`DROP TABLE ibex_core.idx_idempotency_ledger_reconcile_due`); err != nil {
		t.Fatalf("drop non-index relation: %v", err)
	}
	if err := Force(f.dsn, idempotencyReconciliationValidateVersion); err != nil {
		t.Fatalf("force 94: %v", err)
	}
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up after repair: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	requireReconciliationIndex(t, f.ctx, f.db, true)
}

// createInvalidReconciliationIndex cancels a CONCURRENTLY build with a
// statement_timeout while another transaction holds an older snapshot, which
// is the state an interrupted build leaves behind.
func createInvalidReconciliationIndex(
	t *testing.T, ctx context.Context, f idempotencyReconciliationFixture,
) {
	t.Helper()
	holder, err := f.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelRepeatableRead})
	if err != nil {
		t.Fatalf("begin snapshot holder: %v", err)
	}
	defer func() { _ = holder.Rollback() }()
	var count int
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if err := holder.QueryRowContext(ctx,
		`SELECT count(*) FROM ibex_core.idempotency_ledger`).Scan(&count); err != nil {
		t.Fatalf("snapshot holder query: %v", err)
	}

	builder, err := f.db.Conn(ctx)
	if err != nil {
		t.Fatalf("acquire builder connection: %v", err)
	}
	defer func() { _ = builder.Close() }()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := builder.ExecContext(ctx, `SET statement_timeout = '150ms'`); err != nil {
		t.Fatalf("set statement_timeout: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	_, err = builder.ExecContext(ctx, `
		CREATE INDEX CONCURRENTLY idx_idempotency_ledger_reconcile_due
		    ON ibex_core.idempotency_ledger (reconcile_next_attempt_at)
		    WHERE state = 'reconciling'`)
	if err == nil {
		t.Fatal("expected concurrent build to time out behind the older snapshot")
	}
	if !strings.Contains(err.Error(), "statement timeout") &&
		!strings.Contains(err.Error(), "canceling statement") {
		t.Fatalf("expected statement_timeout cancellation, got: %v", err)
	}
}
