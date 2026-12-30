//go:build integration

package idempotency

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	migratepg "github.com/Rick1330/ibex-harness/infra/migrations/postgres"
	"github.com/google/uuid"

	_ "github.com/lib/pq" // PostgreSQL driver for real-ledger integration tests
)

const defaultLedgerDSN = "postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable"

func ledgerDSN() string {
	if dsn := os.Getenv("POSTGRES_TEST_DSN"); dsn != "" {
		return dsn
	}
	return defaultLedgerDSN
}

func openLedgerDB(t *testing.T) *sql.DB {
	t.Helper()
	db, err := sql.Open("postgres", ledgerDSN())
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		t.Skipf("postgres not available: %v", err)
	}
	if err := migratepg.Up(ledgerDSN()); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	return db
}

// seedPrincipal inserts an org + agent under the service-account RLS scope and
// returns the principal plus a second principal in a different org.
func seedPrincipal(t *testing.T, db *sql.DB) (Principal, Principal) {
	t.Helper()
	ctx := context.Background()
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin: %v", err)
	}
	defer func() { _ = tx.Rollback() }()
	seed := func() Principal {
		suffix := uuid.NewString()
		var orgID, agentID uuid.UUID
		orgSlug := "ledger-it-" + suffix
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		if err := tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.organizations (name, slug) VALUES ($1, $2) RETURNING id`,
			"ledger-it", orgSlug,
		).Scan(&orgID); err != nil {
			t.Fatalf("insert org: %v", err)
		}
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		if err := tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.agents (org_id, name, slug) VALUES ($1, $2, $3) RETURNING id`,
			orgID, "ledger-it-agent", "ledger-it-agent-"+suffix,
		).Scan(&agentID); err != nil {
			t.Fatalf("insert agent: %v", err)
		}
		return Principal{OrgID: orgID, AgentID: agentID}
	}
	a, b := seed(), seed()
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit: %v", err)
	}
	return a, b
}

// withAppRole runs fn inside a transaction that assumes the non-superuser
// ibex_app role, so FORCE RLS actually applies. The test DSN connects as the
// superuser (which bypasses RLS), mirroring
// infra/migrations/postgres/migrate_integration_test.go and
// packages/evidenceoutbox/store_rls_integration_test.go.
func withAppRole(ctx context.Context, db *sql.DB, orgID uuid.UUID, fn func(*sql.Tx) error) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		return fmt.Errorf("set role ibex_app: %w", err)
	}
	if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID.String()); err != nil {
		return fmt.Errorf("set org: %w", err)
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

func newTestLedger(t *testing.T, db *sql.DB, lease time.Duration) *PostgresLedger {
	t.Helper()
	ledger, err := NewPostgresLedger(db, lease)
	if err != nil {
		t.Fatalf("new ledger: %v", err)
	}
	return ledger
}

// ledgerFixture bundles the per-test subject (ledger plus the org/agent
// principal) with assertion helpers, so each test reads as a sequence of
// intent-revealing calls and no helper needs a long argument list.
type ledgerFixture struct {
	t      *testing.T
	ledger *PostgresLedger
	org    Principal
}

func newLedgerFixture(t *testing.T, lease time.Duration) ledgerFixture {
	db := openLedgerDB(t)
	p, _ := seedPrincipal(t, db)
	return ledgerFixture{t: t, ledger: newTestLedger(t, db, lease), org: p}
}

func newLedgerFixtureFor(t *testing.T, db *sql.DB, org Principal, lease time.Duration) ledgerFixture {
	return ledgerFixture{t: t, ledger: newTestLedger(t, db, lease), org: org}
}

func (f ledgerFixture) claim(key, hash string) ClaimOutcome {
	f.t.Helper()
	out, err := f.ledger.Claim(context.Background(), f.org, key, hash)
	if err != nil {
		f.t.Fatalf("claim %q: %v", key, err)
	}
	return out
}

func (f ledgerFixture) finalize(claim ClaimToken, status int, body string) {
	f.t.Helper()
	if err := f.ledger.Finalize(context.Background(), claim, status, []byte(body)); err != nil {
		f.t.Fatalf("finalize: %v", err)
	}
}

func (f ledgerFixture) release(claim ClaimToken) {
	f.t.Helper()
	if err := f.ledger.Release(context.Background(), claim); err != nil {
		f.t.Fatalf("release: %v", err)
	}
}

func (f ledgerFixture) requireKind(got ClaimOutcome, want ClaimKind) {
	f.t.Helper()
	if got.Kind != want {
		f.t.Fatalf("kind = %q, want %q", got.Kind, want)
	}
}

func (f ledgerFixture) requireReplay(got ClaimOutcome, status int, body string) {
	f.t.Helper()
	f.requireKind(got, ClaimReplay)
	if got.Status != status {
		f.t.Fatalf("status = %d, want %d", got.Status, status)
	}
	if string(got.Response) != body {
		f.t.Fatalf("response = %q, want %q", got.Response, body)
	}
}

func (f ledgerFixture) requireConflict(err error) {
	f.t.Helper()
	if !errors.Is(err, ErrLedgerConflict) {
		f.t.Fatalf("err = %v, want ErrLedgerConflict", err)
	}
}

func TestIntegration_PostgresLedger_ClaimFinalizeReplay(t *testing.T) {
	f := newLedgerFixture(t, 2*time.Minute)
	hash := HashRequest([]byte(`{"body":"a"}`))

	claim := f.claim("k-finalize", hash)
	f.requireKind(claim, ClaimOwned)
	f.finalize(claim.Claim, 201, `{"id":"m1"}`)

	f.requireReplay(f.claim("k-finalize", hash), 201, `{"id":"m1"}`)
	f.requireConflict(f.ledger.Finalize(context.Background(), claim.Claim, 201, []byte(`{"id":"m1"}`)))
}

func TestIntegration_PostgresLedger_ConflictOnDifferentHash(t *testing.T) {
	f := newLedgerFixture(t, 2*time.Minute)

	f.claim("k-conflict", HashRequest([]byte("a")))
	f.requireKind(f.claim("k-conflict", HashRequest([]byte("b"))), ClaimConflict)
}

func TestIntegration_PostgresLedger_InProgressThenReclaimFencesStaleOwner(t *testing.T) {
	f := newLedgerFixture(t, 150*time.Millisecond)
	hash := HashRequest([]byte("a"))

	first := f.claim("k-lease", hash)
	active := f.claim("k-lease", hash)
	if active.Kind != ClaimInProgress || active.RetryAfter <= 0 {
		t.Fatalf("active = %+v, want in_progress with retry_after", active)
	}

	time.Sleep(250 * time.Millisecond)
	reclaimed := f.claim("k-lease", hash)
	f.requireKind(reclaimed, ClaimOwned)
	if reclaimed.Claim.Version <= first.Claim.Version {
		t.Fatalf("reclaim version = %d, want > %d", reclaimed.Claim.Version, first.Claim.Version)
	}
	f.requireConflict(f.ledger.Finalize(context.Background(), first.Claim, 200, []byte("stale")))
	f.finalize(reclaimed.Claim, 200, "fresh")
}

func TestIntegration_PostgresLedger_ReleaseAndStaleRelease(t *testing.T) {
	f := newLedgerFixture(t, 2*time.Minute)
	hash := HashRequest([]byte("a"))

	claim := f.claim("k-release", hash)
	f.release(claim.Claim)
	f.requireConflict(f.ledger.Release(context.Background(), claim.Claim))

	// A released key can be claimed again as a brand new owner.
	f.requireKind(f.claim("k-release", hash), ClaimOwned)
}

func TestIntegration_PostgresLedger_RejectsInvalidClaim(t *testing.T) {
	f := newLedgerFixture(t, 2*time.Minute)
	if _, err := f.ledger.Claim(context.Background(), f.org, "", HashRequest([]byte("a"))); !errors.Is(err, ErrInvalidLedgerClaim) {
		t.Fatalf("err = %v, want ErrInvalidLedgerClaim", err)
	}
}

// assertSharedKeyVisible asserts, under ibex_app RLS, how many `shared-key`
// ledger rows are visible to orgID. The superuser DSN bypasses RLS, so the raw
// read must assume the non-superuser role to exercise the isolation policy.
func assertSharedKeyVisible(t *testing.T, db *sql.DB, orgID uuid.UUID, want int) {
	t.Helper()
	var n int
	err := withAppRole(context.Background(), db, orgID, func(tx *sql.Tx) error {
		return tx.QueryRowContext(context.Background(),
			`SELECT count(*) FROM ibex_core.idempotency_ledger WHERE dedupe_key='shared-key'`,
		).Scan(&n)
	})
	if err != nil {
		t.Fatalf("count ledger rows for org %s: %v", orgID, err)
	}
	if n != want {
		t.Fatalf("org %s row count = %d, want %d", orgID, n, want)
	}
}

// TestIntegration_PostgresLedger_RLSCrossOrgIsolation proves the ledger is
// scoped per (org, agent, key): the same key in two orgs never collides.
func TestIntegration_PostgresLedger_RLSCrossOrgIsolation(t *testing.T) {
	db := openLedgerDB(t)
	orgA, orgB := seedPrincipal(t, db)
	hash := HashRequest([]byte("same"))

	for _, org := range []Principal{orgA, orgB} {
		f := newLedgerFixtureFor(t, db, org, 2*time.Minute)
		f.requireKind(f.claim("shared-key", hash), ClaimOwned)
	}

	// A raw org-scoped read under ibex_app RLS sees exactly one row per org.
	assertSharedKeyVisible(t, db, orgA.OrgID, 1)
	assertSharedKeyVisible(t, db, orgB.OrgID, 1)
}

// ledgerReconciliationUpdate models the state a future reconciliation worker
// leaves behind. Each variable holds a literal statement so the fixture keeps
// the repo rule against computed SQL; the comment maps the state to its update.
type ledgerReconciliationUpdate struct {
	state string
	sql   string
}

// ledgerReconcilingUpdate writes reconciling, a null claim lease, and the
// required next-attempt schedule.
var ledgerReconcilingUpdate = ledgerReconciliationUpdate{
	state: "reconciling",
	sql: `UPDATE ibex_core.idempotency_ledger
		    SET state='reconciling', lease_expires_at=NULL,
		        reconcile_next_attempt_at=NOW() + interval '30 seconds', updated_at=NOW()
		  WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3
		    AND request_hash=$4 AND state='claimed'`,
}

// ledgerFailedTerminalUpdate writes a terminal reconciliation outcome.
var ledgerFailedTerminalUpdate = ledgerReconciliationUpdate{
	state: "failed_terminal",
	sql: `UPDATE ibex_core.idempotency_ledger
		    SET state='failed_terminal', lease_expires_at=NULL, updated_at=NOW()
		  WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3
		    AND request_hash=$4 AND state='claimed'`,
}

func markLedgerState(t *testing.T, db *sql.DB, claim ClaimToken, update ledgerReconciliationUpdate) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
	res, err := db.ExecContext(context.Background(), update.sql,
		claim.Principal.OrgID, claim.Principal.AgentID, claim.Key, claim.RequestHash)
	if err != nil {
		t.Fatalf("mark %s: %v", update.state, err)
	}
	requireRowsAffected(t, res, 1)
}

func requireRowsAffected(t *testing.T, res sql.Result, want int64) {
	t.Helper()
	got, err := res.RowsAffected()
	if err != nil {
		t.Fatalf("rows affected: %v", err)
	}
	if got != want {
		t.Fatalf("rows affected = %d, want %d", got, want)
	}
}

// ledgerStateSnapshot reads a row's state and version to prove a claim
// resolution did not mutate it.
func ledgerStateSnapshot(t *testing.T, ctx context.Context, db *sql.DB, claim ClaimToken) (string, int64) {
	t.Helper()
	var state string
	var version int64
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
	if err := db.QueryRowContext(ctx,
		`SELECT state, version FROM ibex_core.idempotency_ledger
		  WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3`,
		claim.Principal.OrgID, claim.Principal.AgentID, claim.Key).Scan(&state, &version); err != nil {
		t.Fatalf("snapshot ledger row: %v", err)
	}
	return state, version
}

func TestIntegration_PostgresLedger_ClaimStoresOperationScope(t *testing.T) {
	f := newLedgerFixture(t, 2*time.Minute)
	hash := HashRequest([]byte("operation"))
	out, err := f.ledger.ClaimWithOperation(context.Background(), ClaimRequest{
		Principal: f.org, Key: "k-operation", RequestHash: hash, Operation: "chat.completion",
	})
	if err != nil || out.Kind != ClaimOwned {
		t.Fatalf("outcome=%+v err=%v want owned", out, err)
	}
	var scope sql.NullString
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
	if err := f.ledger.db.QueryRowContext(context.Background(),
		`SELECT operation_scope FROM ibex_core.idempotency_ledger
		  WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3`,
		f.org.OrgID, f.org.AgentID, "k-operation").Scan(&scope); err != nil {
		t.Fatalf("read operation scope: %v", err)
	}
	if !scope.Valid || scope.String != "chat.completion" {
		t.Fatalf("operation_scope = %+v, want chat.completion", scope)
	}
	legacy := f.claim("k-legacy-operation", HashRequest([]byte("legacy")))
	f.requireKind(legacy, ClaimOwned)
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
	if err := f.ledger.db.QueryRowContext(context.Background(),
		`SELECT operation_scope FROM ibex_core.idempotency_ledger
		  WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3`,
		f.org.OrgID, f.org.AgentID, "k-legacy-operation").Scan(&scope); err != nil {
		t.Fatalf("read legacy operation scope: %v", err)
	}
	if scope.Valid {
		t.Fatalf("legacy operation_scope = %q, want NULL", scope.String)
	}
}

type reconciliationStateCase struct {
	key           string
	hashInput     string
	update        ledgerReconciliationUpdate
	wantKind      ClaimKind
	wantRetry     bool
	wantEmptyBody bool
}

var ledgerReconcilingNotReclaimedCase = reconciliationStateCase{
	key: "k-reconciling", hashInput: "reconciling",
	update: ledgerReconcilingUpdate, wantKind: ClaimInProgress, wantRetry: true,
}

var ledgerFailedTerminalNotReclaimedCase = reconciliationStateCase{
	key: "k-failed-terminal", hashInput: "failed",
	update: ledgerFailedTerminalUpdate, wantKind: ClaimTerminalFailed, wantEmptyBody: true,
}

func runReconciliationNotReclaimedCase(t *testing.T, tc reconciliationStateCase) {
	t.Helper()
	f := newLedgerFixture(t, 2*time.Minute)
	hash := HashRequest([]byte(tc.hashInput))
	owned := f.claim(tc.key, hash)
	markLedgerState(t, f.ledger.db, owned.Claim, tc.update)

	out := f.claim(tc.key, hash)
	f.requireKind(out, tc.wantKind)
	assertReconciliationDetails(t, tc, out)
	assertReconciliationRowUnchanged(t, f, tc, owned.Claim)
	f.requireKind(f.claim(tc.key, HashRequest([]byte("other"))), ClaimConflict)
	f.requireConflict(f.ledger.Finalize(context.Background(), owned.Claim, 200, []byte("stale")))
}

func assertReconciliationDetails(t *testing.T, tc reconciliationStateCase, out ClaimOutcome) {
	t.Helper()
	if tc.wantRetry {
		assertPositiveRetryAfter(t, out.RetryAfter)
	}
	if tc.wantEmptyBody {
		assertNoTerminalBody(t, out)
	}
}

func assertPositiveRetryAfter(t *testing.T, retryAfter time.Duration) {
	t.Helper()
	if retryAfter <= 0 {
		t.Fatalf("retry_after = %v, want positive", retryAfter)
	}
}

func assertNoTerminalBody(t *testing.T, out ClaimOutcome) {
	t.Helper()
	if out.Status != 0 {
		t.Fatalf("terminal outcome carried status/body: %+v", out)
	}
	if len(out.Response) != 0 {
		t.Fatalf("terminal outcome carried status/body: %+v", out)
	}
}

func assertReconciliationRowUnchanged(t *testing.T, f ledgerFixture, tc reconciliationStateCase, claim ClaimToken) {
	t.Helper()
	state, version := ledgerStateSnapshot(t, context.Background(), f.ledger.db, claim)
	if state != tc.update.state {
		t.Fatalf("row mutated to state=%s version=%d", state, version)
	}
	if version != claim.Version {
		t.Fatalf("row mutated to state=%s version=%d", state, version)
	}
}

func TestIntegration_PostgresLedger_ReconcilingIsNotReclaimed(t *testing.T) {
	runReconciliationNotReclaimedCase(t, ledgerReconcilingNotReclaimedCase)
}

func TestIntegration_PostgresLedger_FailedTerminalIsNotReclaimed(t *testing.T) {
	runReconciliationNotReclaimedCase(t, ledgerFailedTerminalNotReclaimedCase)
}

func TestIntegration_PostgresLedger_ReconciliationRLSIsolation(t *testing.T) {
	db := openLedgerDB(t)
	orgA, orgB := seedPrincipal(t, db)
	t.Cleanup(func() { cleanupLedgerOrgs(t, db, orgA, orgB) })
	ctx := context.Background()
	hash := HashRequest([]byte("isolated"))
	fA := newLedgerFixtureFor(t, db, orgA, 2*time.Minute)
	owned := fA.claim("k-isolated", hash)
	markLedgerState(t, db, owned.Claim, ledgerReconcilingUpdate)

	fB := newLedgerFixtureFor(t, db, orgB, 2*time.Minute)
	fB.requireKind(fB.claim("k-isolated", hash), ClaimOwned)
	fA.requireKind(fA.claim("k-isolated", hash), ClaimInProgress)

	err := withAppRole(ctx, db, orgB.OrgID, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
		res, err := tx.ExecContext(ctx,
			`UPDATE ibex_core.idempotency_ledger
			    SET state='failed_terminal', lease_expires_at=NULL
			  WHERE organization_id=$1 AND dedupe_key=$2`,
			orgA.OrgID, "k-isolated")
		if err != nil {
			return err
		}
		requireRowsAffected(t, res, 0)
		return nil
	})
	if err != nil {
		t.Fatalf("cross-tenant update under ibex_app: %v", err)
	}
	if state, _ := ledgerStateSnapshot(t, ctx, db, owned.Claim); state != "reconciling" {
		t.Fatalf("org A row state = %s, want reconciling", state)
	}
}

// cleanupLedgerOrgs removes a test's fixture rows so repeated runs against one
// database do not accumulate orgs.
func cleanupLedgerOrgs(t *testing.T, db *sql.DB, principals ...Principal) {
	t.Helper()
	for _, p := range principals {
		for _, stmt := range []string{
			`DELETE FROM ibex_core.legal_holds WHERE org_id=$1`,
			`DELETE FROM ibex_core.idempotency_ledger WHERE organization_id=$1`,
			`DELETE FROM ibex_core.agents WHERE org_id=$1`,
			`DELETE FROM ibex_core.organizations WHERE id=$1`,
		} {
			if _, err := db.Exec(stmt, p.OrgID); err != nil {
				t.Errorf("cleanup %q: %v", stmt, err)
			}
		}
	}
}

// TestIntegration_PostgresLedger_InspectClassifiesStates proves Inspect reports
// live claims, expired claims, finalized rows, and unsupported states per org,
// and sees nothing for another tenant.
func TestIntegration_PostgresLedger_InspectClassifiesStates(t *testing.T) {
	db := openLedgerDB(t)
	orgA, orgB := seedPrincipal(t, db)
	t.Cleanup(func() { cleanupLedgerOrgs(t, db, orgA, orgB) })
	ctx := context.Background()

	seedInspectStates(t, ctx, db, orgA)

	inspect := newTestLedger(t, db, time.Minute)
	want := LedgerInspection{Claimed: 2, ClaimedExpired: 1, Finalized: 1, Reconciling: 1, FailedTerminal: 1, Held: true}
	if got := inspectOrgSnapshot(t, ctx, inspect, orgA); got != want {
		t.Fatalf("org A inspection = %+v, want %+v", got, want)
	}
	// A second read returns the same counts: inspection does not mutate.
	if again := inspectOrgSnapshot(t, ctx, inspect, orgA); again != want {
		t.Fatalf("second org A inspection = %+v, want %+v", again, want)
	}
	if empty := inspectOrgSnapshot(t, ctx, inspect, orgB); empty != (LedgerInspection{}) {
		t.Fatalf("org B inspection = %+v, want zero counts", empty)
	}
}

// seedInspectStates seeds one ledger row per inspectable bucket for orgA and an
// active legal hold: a live claim, a finalized row, an expired claim, and
// directly updated reconciling and failed_terminal rows (no Go adapter writes
// those states until M2b's reconciler lands).
func seedInspectStates(t *testing.T, ctx context.Context, db *sql.DB, orgA Principal) {
	t.Helper()
	long := newLedgerFixtureFor(t, db, orgA, 2*time.Minute)
	long.requireKind(long.claim("inspect-owned", HashRequest([]byte("owned"))), ClaimOwned)
	done := long.claim("inspect-finalized", HashRequest([]byte("finalized")))
	long.finalize(done.Claim, 200, `{"ok":true}`)

	short := newLedgerFixtureFor(t, db, orgA, 150*time.Millisecond)
	short.requireKind(short.claim("inspect-expiring", HashRequest([]byte("expiring"))), ClaimOwned)
	time.Sleep(250 * time.Millisecond)

	reconciling := long.claim("inspect-reconciling", HashRequest([]byte("reconciling")))
	markLedgerState(t, db, reconciling.Claim, ledgerReconcilingUpdate)
	failed := long.claim("inspect-failed", HashRequest([]byte("failed")))
	markLedgerState(t, db, failed.Claim, ledgerFailedTerminalUpdate)

	// An active legal hold (cleared_at IS NULL) for org A only: inspection must
	// report it for A and never for B.
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every value is a bound argument.
	if _, err := db.ExecContext(ctx,
		`INSERT INTO ibex_core.legal_holds (org_id, reason, set_by) VALUES ($1, $2, $3)`,
		orgA.OrgID, "inspect hold", uuid.New(),
	); err != nil {
		t.Fatalf("insert legal hold: %v", err)
	}
}

// inspectOrgSnapshot returns one org's inspection, failing the test on error.
func inspectOrgSnapshot(t *testing.T, ctx context.Context, ledger *PostgresLedger, org Principal) LedgerInspection {
	t.Helper()
	got, err := ledger.Inspect(ctx, org)
	if err != nil {
		t.Fatalf("inspect org %s: %v", org.OrgID, err)
	}
	return got
}
