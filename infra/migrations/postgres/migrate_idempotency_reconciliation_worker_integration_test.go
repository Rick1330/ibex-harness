//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/lib/pq"
)

// 000099 (ADR-0104 M2b) adds the idempotency reconciliation worker DB surface:
// the ibex_idempotency_reconcile capability role and six SECURITY DEFINER
// helpers. 000093-000096 supplied the ledger columns, constraints, and index;
// this migration adds only the role, functions, grants, and hold-aware
// failed_terminal retention.
const (
	idempotencyReconcileWorkerVersion = 99
	idempotencyReconcileRole          = "ibex_idempotency_reconcile"
)

const insertReconcileLedgerRowSQL = `
	INSERT INTO ibex_core.idempotency_ledger (
		organization_id, agent_id, dedupe_key, request_hash, state,
		status_code, response_payload, lease_expires_at, operation_scope,
		reconcile_attempts, reconcile_reason, reconcile_next_attempt_at,
		reconcile_lease_expires_at, reconcile_last_error, version, updated_at
	) VALUES (
		$1::uuid, $2::uuid, $3, $4, $5,
		$6, $7, $8, $9,
		$10, $11, $12,
		$13, $14, $15, COALESCE($16, NOW())
	) RETURNING id::text`

type reconcileLedgerSeed struct {
	orgID, agentID          string
	dedupeKey, requestHash  string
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
	version                 int64
	updatedAt               sql.NullTime
}

type reconcileLedgerObserved struct {
	exists                  bool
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
	version                 int64
	updatedAt               time.Time
}

type reconcileClaimResult struct {
	id                string
	organizationID    string
	agentID           string
	dedupeKey         string
	requestHash       string
	operationScope    string
	version           int64
	reconcileAttempts int
}

type reconcileFunctionSpec struct {
	signature string
}

var reconcileWorkerFunctions = []reconcileFunctionSpec{
	{"ibex_core.idempotency_reconcile_claim(text[], integer, double precision, integer)"},
	{"ibex_core.idempotency_reconcile_retry(uuid, uuid, bigint, timestamptz, text)"},
	{"ibex_core.idempotency_reconcile_release(uuid, uuid, bigint)"},
	{"ibex_core.idempotency_reconcile_fail_terminal(uuid, uuid, bigint, text, text)"},
	{"ibex_core.idempotency_reconcile_finalize(uuid, uuid, bigint, integer, bytea)"},
	{"ibex_core.retention_delete_terminal_idempotency(timestamptz)"},
}

// reconcileEnv bundles the test fixture handles so helpers take one context
// argument instead of repeatedly passing t, ctx, and db.
type reconcileEnv struct {
	t    *testing.T
	ctx  context.Context
	db   *sql.DB
	dsn  string
	head uint
}

func newReconcileEnv(t *testing.T) *reconcileEnv {
	t.Helper()
	body := newReconcileWorkerFixture(t)
	return &reconcileEnv{t: t, ctx: t.Context(), db: body.db, dsn: body.dsn, head: body.head}
}

func (e *reconcileEnv) seedOrg(label string) (string, string) {
	e.t.Helper()
	return seedReconcileOrg(e.t, e.ctx, e.db, label)
}

func (e *reconcileEnv) insert(seed reconcileLedgerSeed) string {
	e.t.Helper()
	return mustInsertReconcileLedgerRow(e.t, e.ctx, e.db, seed)
}

func (e *reconcileEnv) read(id string) reconcileLedgerObserved {
	e.t.Helper()
	return mustReadReconcileLedgerRow(e.t, e.ctx, e.db, id)
}

func (e *reconcileEnv) insertHold(orgID string) {
	e.t.Helper()
	insertActiveReconcileLegalHold(e.t, e.ctx, e.db, orgID)
}

func (e *reconcileEnv) clearHold(orgID string) {
	e.t.Helper()
	clearReconcileLegalHold(e.t, e.ctx, e.db, orgID)
}

func (e *reconcileEnv) markDeleted(orgID string) {
	e.t.Helper()
	markReconcileOrgDeleted(e.t, e.ctx, e.db, orgID)
}

func (e *reconcileEnv) markCancelled(orgID string) {
	e.t.Helper()
	markReconcileOrgCancelled(e.t, e.ctx, e.db, orgID)
}

func (e *reconcileEnv) now() time.Time {
	e.t.Helper()
	return dbNow(e.t, e.ctx, e.db)
}

func newReconcileWorkerFixture(t *testing.T) migrationFixture {
	t.Helper()
	return newMigrationFixture(t, idempotencyReconcileWorkerVersion)
}

func seedReconcileOrg(t *testing.T, ctx context.Context, db *sql.DB, label string) (string, string) {
	t.Helper()
	slug := label + "-" + uuid.NewString()[:8]
	var orgID, agentID string
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		var err error
		orgID, err = insertOrg(ctx, tx, "Reconcile "+label, slug)
		if err != nil {
			return err
		}
		if err := insertUserAndAgent(ctx, tx, orgID, userAgentSeed{
			email: slug + "@example.com",
			name:  "Reconcile User",
			agent: "Reconcile Agent",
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
		t.Fatalf("seed reconcile org %s: %v", label, err)
	}
	return orgID, agentID
}

func insertReconcileLedgerRow(
	ctx context.Context, db *sql.DB, seed reconcileLedgerSeed,
) (string, error) {
	if seed.dedupeKey == "" {
		seed.dedupeKey = "key-" + uuid.NewString()
	}
	if seed.requestHash == "" {
		seed.requestHash = strings.Repeat("a", 64)
	}
	if seed.version == 0 {
		seed.version = 1
	}
	var id string
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- insertReconcileLedgerRowSQL is a static literal with $1-$16 placeholders; every value is a bound argument.
		return tx.QueryRowContext(ctx, insertReconcileLedgerRowSQL,
			seed.orgID, seed.agentID, seed.dedupeKey, seed.requestHash, seed.state,
			seed.statusCode, seed.responsePayload, seed.leaseExpiresAt, seed.operationScope,
			seed.reconcileAttempts, seed.reconcileReason, seed.reconcileNextAttemptAt,
			seed.reconcileLeaseExpiresAt, seed.reconcileLastError, seed.version, seed.updatedAt,
		).Scan(&id)
	})
	return id, err
}

func mustInsertReconcileLedgerRow(
	t *testing.T, ctx context.Context, db *sql.DB, seed reconcileLedgerSeed,
) string {
	t.Helper()
	id, err := insertReconcileLedgerRow(ctx, db, seed)
	if err != nil {
		t.Fatalf("insert reconcile ledger row state=%s: %v", seed.state, err)
	}
	return id
}

func readReconcileLedgerRow(
	ctx context.Context, db *sql.DB, id string,
) (reconcileLedgerObserved, error) {
	var row reconcileLedgerObserved
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	err := db.QueryRowContext(ctx, `
		SELECT state, status_code, response_payload, lease_expires_at,
		       operation_scope, reconcile_attempts, reconcile_reason,
		       reconcile_next_attempt_at, reconcile_lease_expires_at,
		       reconcile_last_error, version, updated_at
		  FROM ibex_core.idempotency_ledger
		 WHERE id = $1::uuid`, id).Scan(
		&row.state, &row.statusCode, &row.responsePayload, &row.leaseExpiresAt,
		&row.operationScope, &row.reconcileAttempts, &row.reconcileReason,
		&row.reconcileNextAttemptAt, &row.reconcileLeaseExpiresAt,
		&row.reconcileLastError, &row.version, &row.updatedAt,
	)
	if errors.Is(err, sql.ErrNoRows) {
		return reconcileLedgerObserved{}, nil
	}
	if err != nil {
		return reconcileLedgerObserved{}, err
	}
	row.exists = true
	return row, nil
}

func mustReadReconcileLedgerRow(
	t *testing.T, ctx context.Context, db *sql.DB, id string,
) reconcileLedgerObserved {
	t.Helper()
	row, err := readReconcileLedgerRow(ctx, db, id)
	if err != nil {
		t.Fatalf("read reconcile ledger row %s: %v", id, err)
	}
	return row
}

func insertActiveReconcileLegalHold(t *testing.T, ctx context.Context, db *sql.DB, orgID string) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	if _, err := db.ExecContext(ctx, `
		INSERT INTO ibex_core.legal_holds (org_id, scope, reason, set_by)
		VALUES ($1::uuid, 'org', 'reconcile test hold', $2::uuid)`,
		orgID, uuid.NewString()); err != nil {
		t.Fatalf("insert active legal hold for %s: %v", orgID, err)
	}
}

func clearReconcileLegalHold(t *testing.T, ctx context.Context, db *sql.DB, orgID string) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := db.ExecContext(ctx, `
		UPDATE ibex_core.legal_holds
		   SET cleared_at = NOW()
		 WHERE org_id = $1::uuid AND cleared_at IS NULL`, orgID); err != nil {
		t.Fatalf("clear legal hold for %s: %v", orgID, err)
	}
}

func markReconcileOrgDeleted(t *testing.T, ctx context.Context, db *sql.DB, orgID string) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := db.ExecContext(ctx, `
		UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`, orgID); err != nil {
		t.Fatalf("mark org %s deleted: %v", orgID, err)
	}
}

func markReconcileOrgCancelled(t *testing.T, ctx context.Context, db *sql.DB, orgID string) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := db.ExecContext(ctx, `
		UPDATE ibex_core.organizations SET status = 'cancelled' WHERE id = $1::uuid`, orgID); err != nil {
		t.Fatalf("mark org %s cancelled: %v", orgID, err)
	}
}

func withReconcileCapability(
	ctx context.Context, db *sql.DB, fn func(*sql.Tx) error,
) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_worker`); err != nil {
		return fmt.Errorf("set role ibex_worker: %w", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_idempotency_reconcile`); err != nil {
		return fmt.Errorf("set role %s: %w", idempotencyReconcileRole, err)
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

func execAsFixedLoginRole(
	ctx context.Context, db *sql.DB, role string, fn func(*sql.Tx) error,
) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	statement, err := fixedRoleStatement(role)
	if err != nil {
		return err
	}
	// nosemgrep: go_sql_rule-concat-sqli -- fixed allowlisted role statement, not caller SQL.
	if _, err := tx.ExecContext(ctx, statement); err != nil {
		return fmt.Errorf("set role %s: %w", role, err)
	}
	return fn(tx)
}

func fixedRoleStatement(role string) (string, error) {
	switch role {
	case "ibex_app":
		return `SET LOCAL ROLE ibex_app`, nil
	case "ibex_worker":
		return `SET LOCAL ROLE ibex_worker`, nil
	default:
		return "", fmt.Errorf("unsupported role %q", role)
	}
}

type reconcileCall struct {
	query string
	args  []any
}

func (e *reconcileEnv) requireSQLState(wantCode string, call reconcileCall) {
	e.t.Helper()
	err := withReconcileCapability(e.ctx, e.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- query is a fixed literal supplied by the test case; args are bound with $N.
		_, execErr := tx.ExecContext(e.ctx, call.query, call.args...)
		return execErr
	})
	requireSQLState(e.t, err, wantCode, call.query)
}

type reconcileClaimSpec struct {
	operations   []string
	limit        int
	leaseSeconds float64
	maxAttempts  int
}

func (e *reconcileEnv) claim(spec reconcileClaimSpec) []reconcileClaimResult {
	e.t.Helper()
	var out []reconcileClaimResult
	err := withReconcileCapability(e.ctx, e.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
		rows, err := tx.QueryContext(e.ctx, `
			SELECT id::text, organization_id::text, agent_id::text, dedupe_key,
			       request_hash, operation_scope, version, reconcile_attempts
			  FROM ibex_core.idempotency_reconcile_claim(
			       $1::text[], $2::integer, $3::double precision, $4::integer
			  )`, pq.Array(spec.operations), spec.limit, spec.leaseSeconds, spec.maxAttempts)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			out = append(out, mustScanReconcileClaimRow(e, rows))
		}
		return rows.Err()
	})
	if err != nil {
		e.t.Fatalf("claim reconcile rows: %v", err)
	}
	return out
}

func mustScanReconcileClaimRow(e *reconcileEnv, rows *sql.Rows) reconcileClaimResult {
	e.t.Helper()
	var row reconcileClaimResult
	if err := rows.Scan(
		&row.id, &row.organizationID, &row.agentID, &row.dedupeKey,
		&row.requestHash, &row.operationScope, &row.version, &row.reconcileAttempts,
	); err != nil {
		e.t.Fatalf("scan reconcile claim row: %v", err)
	}
	return row
}

func (e *reconcileEnv) callBool(call reconcileCall) bool {
	e.t.Helper()
	var got bool
	err := withReconcileCapability(e.ctx, e.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- query is a fixed literal supplied by the test; args are bound with $N.
		return tx.QueryRowContext(e.ctx, call.query, call.args...).Scan(&got)
	})
	if err != nil {
		e.t.Fatalf("reconcile boolean call: %v", err)
	}
	return got
}

type reconcileReleaseRequest struct {
	id      string
	orgID   string
	version int64
}

func (e *reconcileEnv) release(req reconcileReleaseRequest) string {
	e.t.Helper()
	var got string
	err := withReconcileCapability(e.ctx, e.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
		return tx.QueryRowContext(e.ctx, `
			SELECT ibex_core.idempotency_reconcile_release($1::uuid, $2::uuid, $3)`,
			req.id, req.orgID, req.version).Scan(&got)
	})
	if err != nil {
		e.t.Fatalf("release reconcile row: %v", err)
	}
	return got
}

func (e *reconcileEnv) callRetention(before time.Time) int64 {
	e.t.Helper()
	var got int64
	err := withReconcileCapability(e.ctx, e.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
		return tx.QueryRowContext(e.ctx,
			`SELECT ibex_core.retention_delete_terminal_idempotency($1::timestamptz)`,
			before).Scan(&got)
	})
	if err != nil {
		e.t.Fatalf("retention delete terminal idempotency: %v", err)
	}
	return got
}

func dbNow(t *testing.T, ctx context.Context, db *sql.DB) time.Time {
	t.Helper()
	var now time.Time
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if err := db.QueryRowContext(ctx, `SELECT NOW()`).Scan(&now); err != nil {
		t.Fatalf("read database NOW(): %v", err)
	}
	return now
}

type nearNowExpectation struct {
	label     string
	got       time.Time
	reference time.Time
	slack     time.Duration
}

func requireNearNow(t *testing.T, expect nearNowExpectation) {
	t.Helper()
	formatted := "%s = %s, want within %s of %s"
	if expect.got.Before(expect.reference.Add(-expect.slack)) {
		t.Fatalf(formatted, expect.label, expect.got.Format(time.RFC3339Nano),
			expect.slack, expect.reference.Format(time.RFC3339Nano))
	}
	if expect.got.After(expect.reference.Add(expect.slack)) {
		t.Fatalf(formatted, expect.label, expect.got.Format(time.RFC3339Nano),
			expect.slack, expect.reference.Format(time.RFC3339Nano))
	}
}

// idempotencyReconcilePreviousVersion returns the highest embedded migration
// version below the reconciliation worker migration. Versions are not
// guaranteed contiguous across parallel work, so the rollback test targets the
// real predecessor instead of assuming Version-1 exists.
func idempotencyReconcilePreviousVersion(t *testing.T) uint {
	t.Helper()
	entries, err := migrationFiles.ReadDir(".")
	if err != nil {
		t.Fatalf("read migrations: %v", err)
	}
	var previous uint
	for _, entry := range entries {
		version, ok := migrationVersion(entry)
		if !ok {
			continue
		}
		if version >= idempotencyReconcileWorkerVersion {
			continue
		}
		if version > previous {
			previous = version
		}
	}
	if previous == 0 {
		t.Fatal("no migration precedes the idempotency reconciliation worker migration")
	}
	return previous
}

func TestIdempotencyReconciliationWorker_MigrationUpDownUp(t *testing.T) {
	e := newReconcileEnv(t)
	orgID, agentID := e.seedOrg("migration")
	claimedID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "migration-claimed",
		state: "claimed", leaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		operationScope: sql.NullString{String: "memory.create", Valid: true},
	})
	failedID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "migration-failed",
		state: "failed_terminal", reconcileAttempts: 5,
		reconcileReason: sql.NullString{String: "max attempts", Valid: true},
		operationScope:  sql.NullString{String: "memory.create", Valid: true},
	})

	assertReconcileWorkerFunctionsPresent(t, e.ctx, e.db, true)
	assertReconcileRoleExists(t, e.ctx, e.db, true)

	previousVersion := idempotencyReconcilePreviousVersion(t)
	downToVersion(t, e.dsn, previousVersion)
	requireVersion(t, e.dsn, previousVersion)
	assertReconcileWorkerFunctionsPresent(t, e.ctx, e.db, false)
	assertReconcileRoleExists(t, e.ctx, e.db, false)

	requireClaimedRowPreserved(t, e.read(claimedID))
	requireFailedRowPreserved(t, e.read(failedID))

	if err := Up(e.dsn); err != nil {
		t.Fatalf("up after down: %v", err)
	}
	requireVersion(t, e.dsn, e.head)
	assertReconcileWorkerFunctionsPresent(t, e.ctx, e.db, true)
	assertReconcileRoleExists(t, e.ctx, e.db, true)
}

func requireClaimedRowPreserved(t *testing.T, row reconcileLedgerObserved) {
	t.Helper()
	if !row.exists {
		t.Fatalf("claimed row after 000099 down missing: %+v", row)
	}
	if row.state != "claimed" {
		t.Fatalf("claimed row after 000099 down = %+v, want preserved claimed row", row)
	}
}

func requireFailedRowPreserved(t *testing.T, row reconcileLedgerObserved) {
	t.Helper()
	if !row.exists {
		t.Fatalf("failed_terminal row after 000099 down missing: %+v", row)
	}
	if row.state != "failed_terminal" {
		t.Fatalf("failed_terminal row after 000099 down = %+v, want preserved", row)
	}
	if row.reconcileAttempts != 5 {
		t.Fatalf("failed_terminal row after 000099 down = %+v, want preserved", row)
	}
}

func assertReconcileWorkerFunctionsPresent(
	t *testing.T, ctx context.Context, db *sql.DB, want bool,
) {
	t.Helper()
	var count int
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	if err := db.QueryRowContext(ctx, `
		SELECT count(*)
		  FROM pg_proc p
		  JOIN pg_namespace n ON n.oid = p.pronamespace
		 WHERE n.nspname = 'ibex_core'
		   AND p.proname IN (
		     'idempotency_reconcile_claim',
		     'idempotency_reconcile_retry',
		     'idempotency_reconcile_release',
		     'idempotency_reconcile_fail_terminal',
		     'idempotency_reconcile_finalize',
		     'retention_delete_terminal_idempotency'
		   )`).Scan(&count); err != nil {
		t.Fatalf("count reconcile worker functions: %v", err)
	}
	wantCount := 0
	if want {
		wantCount = len(reconcileWorkerFunctions)
	}
	if count != wantCount {
		t.Fatalf("reconcile worker function count = %d, want %d", count, wantCount)
	}
}

func assertReconcileRoleExists(t *testing.T, ctx context.Context, db *sql.DB, want bool) {
	t.Helper()
	var exists bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := db.QueryRowContext(ctx, `
		SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)`,
		idempotencyReconcileRole).Scan(&exists); err != nil {
		t.Fatalf("check reconcile role existence: %v", err)
	}
	if exists != want {
		t.Fatalf("role %s exists = %v, want %v", idempotencyReconcileRole, exists, want)
	}
}

func TestIdempotencyReconciliationWorker_ClaimValidation(t *testing.T) {
	e := newReconcileEnv(t)
	cases := []struct {
		name  string
		query string
	}{
		{"null operations", `SELECT * FROM ibex_core.idempotency_reconcile_claim(NULL::text[], 1, 30, 5)`},
		{"empty operations", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY[]::text[], 1, 30, 5)`},
		{"too many operations", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY(SELECT ('op' || g)::text FROM generate_series(1, 65) g), 1, 30, 5)`},
		{"null operation element", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create', NULL]::text[], 1, 30, 5)`},
		{"zero limit", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 0, 30, 5)`},
		{"oversized limit", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 65, 30, 5)`},
		{"null limit", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], NULL::integer, 30, 5)`},
		{"zero lease", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, 0, 5)`},
		{"negative lease", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, -1, 5)`},
		{"oversized lease", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, 3600.1, 5)`},
		{"null lease", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, NULL::double precision, 5)`},
		{"zero max attempts", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, 30, 0)`},
		{"oversized max attempts", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, 30, 101)`},
		{"null max attempts", `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create'], 1, 30, NULL::integer)`},
		{"finalize status too low", `SELECT ibex_core.idempotency_reconcile_finalize('00000000-0000-0000-0000-000000000001'::uuid, '00000000-0000-0000-0000-000000000002'::uuid, 1, 99, '\x'::bytea)`},
		{"finalize status too high", `SELECT ibex_core.idempotency_reconcile_finalize('00000000-0000-0000-0000-000000000001'::uuid, '00000000-0000-0000-0000-000000000002'::uuid, 1, 600, '\x'::bytea)`},
		{"finalize null status", `SELECT ibex_core.idempotency_reconcile_finalize('00000000-0000-0000-0000-000000000001'::uuid, '00000000-0000-0000-0000-000000000002'::uuid, 1, NULL::integer, '\x'::bytea)`},
		{"finalize null response", `SELECT ibex_core.idempotency_reconcile_finalize('00000000-0000-0000-0000-000000000001'::uuid, '00000000-0000-0000-0000-000000000002'::uuid, 1, 200, NULL::bytea)`},
		{"retention null cutoff", `SELECT ibex_core.retention_delete_terminal_idempotency(NULL::timestamptz)`},
		{"retention future cutoff", `SELECT ibex_core.retention_delete_terminal_idempotency(NOW() + INTERVAL '1 hour')`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e.requireSQLState("22023", reconcileCall{query: tc.query})
		})
	}
}
