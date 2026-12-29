//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"testing"
)

// cleanupIndexGuardScenario describes how to put the cleanup index into a
// shape 000092 must refuse, and how (if at all) to repair it afterwards.
type cleanupIndexGuardScenario struct {
	label  string
	create func(t *testing.T, ctx context.Context, f *tenancyFixture)
	wants  []string
	drop   func(t *testing.T, ctx context.Context, f *tenancyFixture)
}

// runCleanupIndexGuardRefusal drives a scenario through 000092's index guard,
// asserting the refusal text, and applies the advertised repair when the
// scenario provides a way to drop the bad relation or index first.
func runCleanupIndexGuardRefusal(t *testing.T, s cleanupIndexGuardScenario) {
	t.Helper()
	f := newTenancyFixture(t)
	ctx := t.Context()
	// The refused migration leaves schema_migrations dirty at 000092 on purpose.
	// Reset on exit so the next test's `migrate up` starts from an empty database.
	t.Cleanup(func() { resetSchema(t, f.db) })
	var head uint
	if s.drop != nil {
		head = requireCleanHead(t, f)
	}
	rewindTo(t, f, relayCleanupBacklogVersion)

	s.create(t, ctx, f)
	err := Up(f.dsn)
	if err == nil {
		t.Fatalf("expected 000092 to refuse %s", s.label)
	}
	requireErrorContainsAll(t, err, s.wants)

	if s.drop == nil {
		return
	}
	s.drop(t, ctx, f)
	repairCleanupIndexWithForce(t, ctx, f, head)
}

func mustExec(t *testing.T, ctx context.Context, f *tenancyFixture, statement string) {
	t.Helper()
	if _, err := f.db.ExecContext(ctx, statement); err != nil {
		t.Fatalf("exec %q: %v", strings.TrimSpace(statement), err)
	}
}

func requireErrorContainsAll(t *testing.T, err error, wants []string) {
	t.Helper()
	for _, want := range wants {
		if !strings.Contains(err.Error(), want) {
			t.Fatalf("guard error does not contain %q: %v", want, err)
		}
	}
}

// TestRelayCleanupBacklogIndexGuardRefusesBadIndex drives every shape 000092
// must refuse through the same guard, one subtest per bad shape.
func TestRelayCleanupBacklogIndexGuardRefusesBadIndex(t *testing.T) {
	cases := []struct {
		name     string
		scenario cleanupIndexGuardScenario
	}{
		{"InvalidIndex", cleanupIndexGuardInvalidIndexScenario()},
		{"NonIndex", cleanupIndexGuardNonIndexScenario()},
		{"UniqueIndex", cleanupIndexGuardUniqueIndexScenario()},
		{"WrongShapeIndex", cleanupIndexGuardWrongShapeIndexScenario()},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			runCleanupIndexGuardRefusal(t, tc.scenario)
		})
	}
}

// cleanupIndexGuardWants builds the shared repair expectations for an index
// shape refusal, inserting the scenario-specific reason after the index name.
func cleanupIndexGuardWants(reason string) []string {
	return []string{
		relayCleanupBacklogIndex,
		reason,
		"DROP INDEX CONCURRENTLY ibex_core." + relayCleanupBacklogIndex + ";",
		"migrate force 90",
	}
}

// execCleanupIndexGuardSQL adapts a fixed SQL statement to a scenario hook.
func execCleanupIndexGuardSQL(
	statement string,
) func(t *testing.T, ctx context.Context, f *tenancyFixture) {
	return func(t *testing.T, ctx context.Context, f *tenancyFixture) {
		mustExec(t, ctx, f, statement)
	}
}

// cleanupIndexGuardInvalidIndexScenario models an INVALID index left behind by
// an interrupted CONCURRENTLY build; 000092 must name the repair.
func cleanupIndexGuardInvalidIndexScenario() cleanupIndexGuardScenario {
	return cleanupIndexGuardScenario{
		label: "the INVALID cleanup index",
		create: func(t *testing.T, ctx context.Context, f *tenancyFixture) {
			createInvalidCleanupIndex(t, ctx, f)
			requireCleanupIndexFlags(t, ctx, f.db, false)
		},
		wants: cleanupIndexGuardWants("INVALID"),
	}
}

// cleanupIndexGuardNonIndexScenario models a non-index relation wearing the
// index name; the repair drops the relation, forces to 90, and migrates up.
func cleanupIndexGuardNonIndexScenario() cleanupIndexGuardScenario {
	return cleanupIndexGuardScenario{
		label: "a non-index relation with the index name",
		create: execCleanupIndexGuardSQL(`
		CREATE TABLE ibex_core.idx_evidence_outbox_cleanup_pending (org_id uuid)`),
		wants: []string{
			relayCleanupBacklogIndex,
			"is not an index",
			"Rename or drop the relation",
			"migrate force 90",
			"migrate up",
		},
		drop: execCleanupIndexGuardSQL(`
		DROP TABLE ibex_core.idx_evidence_outbox_cleanup_pending`),
	}
}

// cleanupIndexGuardUniqueIndexScenario models a valid UNIQUE partial index with
// the expected name; dropping it, forcing to 90, and migrating up rebuilds it.
func cleanupIndexGuardUniqueIndexScenario() cleanupIndexGuardScenario {
	return cleanupIndexGuardScenario{
		label: "a valid UNIQUE index",
		create: execCleanupIndexGuardSQL(`
		CREATE UNIQUE INDEX idx_evidence_outbox_cleanup_pending
		    ON ibex_core.evidence_outbox (org_id)
		    WHERE projection_cleanup_pending`),
		wants: cleanupIndexGuardWants("wrong-shape"),
		drop: execCleanupIndexGuardSQL(
			`DROP INDEX CONCURRENTLY ibex_core.idx_evidence_outbox_cleanup_pending`),
	}
}

// requireCleanHead returns the clean migration head version.
func requireCleanHead(t *testing.T, f *tenancyFixture) uint {
	t.Helper()
	head, dirty, err := Version(f.dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || head < relayCleanupBacklogGuardVersion {
		t.Fatalf("fixture version = %d (dirty=%v), want clean and >= %d",
			head, dirty, relayCleanupBacklogGuardVersion)
	}
	return head
}

// repairCleanupIndexWithForce applies the advertised repair tail: force the
// version back to 90 and migrate up so 000091 rebuilds the index and 000092
// re-validates it.
func repairCleanupIndexWithForce(
	t *testing.T, ctx context.Context, f *tenancyFixture, head uint,
) {
	t.Helper()
	if err := Force(f.dsn, relayCleanupBacklogVersion); err != nil {
		t.Fatalf("force %d: %v", relayCleanupBacklogVersion, err)
	}
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up after repair: %v", err)
	}
	assertVersionAndCleanupIndex(t, ctx, f, head)
}

// cleanupIndexGuardWrongShapeIndexScenario models a valid index with the
// expected name but a different definition, which 000092 must refuse.
func cleanupIndexGuardWrongShapeIndexScenario() cleanupIndexGuardScenario {
	return cleanupIndexGuardScenario{
		label: "a valid wrong-shape index",
		create: execCleanupIndexGuardSQL(`
		CREATE INDEX idx_evidence_outbox_cleanup_pending
		    ON ibex_core.evidence_outbox (org_id)`),
		wants: cleanupIndexGuardWants("wrong-shape"),
	}
}

// TestRelayCleanupBacklogIndexRollbackKeepsIndex proves 000092's down is a
// no-op: a one-step rollback to 91 keeps the index, and reapplying returns to
// whatever head this checkout carries without dropping it.
func TestRelayCleanupBacklogIndexRollbackKeepsIndex(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	t.Cleanup(func() { resetSchema(t, f.db) })
	head := requireCleanHead(t, f)

	rewindTo(t, f, relayCleanupBacklogGuardVersion)
	assertVersionAndCleanupIndex(t, ctx, f, relayCleanupBacklogGuardVersion)

	if err := Down(f.dsn); err != nil {
		t.Fatalf("down to 91: %v", err)
	}
	assertVersionAndCleanupIndex(t, ctx, f, relayCleanupBacklogIndexVersion)

	if err := Up(f.dsn); err != nil {
		t.Fatalf("up to head: %v", err)
	}
	assertVersionAndCleanupIndex(t, ctx, f, head)
}

// assertVersionAndCleanupIndex checks the migration version, then confirms the
// cleanup backlog index exists and is valid and ready.
func assertVersionAndCleanupIndex(
	t *testing.T, ctx context.Context, f *tenancyFixture, want uint,
) {
	t.Helper()
	version, dirty, err := Version(f.dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || version != want {
		t.Fatalf("version = %d (dirty=%v), want %d", version, dirty, want)
	}
	requireCleanupIndexFlags(t, ctx, f.db, true)
}

// requireCleanupIndexFlags reads the catalog directly for the cleanup backlog
// index and asserts indisvalid (and indisready when the index should be usable).
func requireCleanupIndexFlags(
	t *testing.T, ctx context.Context, db *sql.DB, wantValid bool,
) {
	t.Helper()
	var valid, ready bool
	err := db.QueryRowContext(ctx, `
		SELECT i.indisvalid, i.indisready
		  FROM pg_index i
		 WHERE i.indexrelid = to_regclass('ibex_core.idx_evidence_outbox_cleanup_pending')`).
		Scan(&valid, &ready)
	if err != nil {
		t.Fatalf("read cleanup index catalog flags: %v", err)
	}
	if valid != wantValid {
		t.Fatalf("cleanup index indisvalid=%v indisready=%v, want indisvalid=%v",
			valid, ready, wantValid)
	}
	if wantValid && !ready {
		t.Fatalf("cleanup index indisready=%v, want true", ready)
	}
}

// createInvalidCleanupIndex cancels a CONCURRENTLY build with a
// statement_timeout while another transaction holds an older snapshot, which is
// the state an interrupted build leaves behind.
func createInvalidCleanupIndex(t *testing.T, ctx context.Context, f *tenancyFixture) {
	t.Helper()
	holder, err := f.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelRepeatableRead})
	if err != nil {
		t.Fatalf("begin snapshot holder: %v", err)
	}
	defer func() { _ = holder.Rollback() }()
	var count int
	if err := holder.QueryRowContext(ctx,
		`SELECT count(*) FROM ibex_core.evidence_outbox`).Scan(&count); err != nil {
		t.Fatalf("snapshot holder query: %v", err)
	}

	builder, err := f.db.Conn(ctx)
	if err != nil {
		t.Fatalf("acquire builder connection: %v", err)
	}
	defer func() { _ = builder.Close() }()
	if _, err := builder.ExecContext(ctx, `SET statement_timeout = '150ms'`); err != nil {
		t.Fatalf("set statement_timeout: %v", err)
	}
	_, err = builder.ExecContext(ctx, `
		CREATE INDEX CONCURRENTLY idx_evidence_outbox_cleanup_pending
		    ON ibex_core.evidence_outbox (org_id)
		    WHERE projection_cleanup_pending`)
	if err == nil {
		t.Fatal("expected concurrent build to time out behind the older snapshot")
	}
	if !strings.Contains(err.Error(), "statement timeout") &&
		!strings.Contains(err.Error(), "canceling statement") {
		t.Fatalf("expected statement_timeout cancellation, got: %v", err)
	}
}
