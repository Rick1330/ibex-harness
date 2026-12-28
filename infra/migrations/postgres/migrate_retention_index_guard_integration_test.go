//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"testing"
)

const retentionGuardIndex = "idx_idempotency_ledger_finalized_updated"

// TestRetentionIndexGuardRefusesInvalidIndex proves 000086 stops a retry of
// 000085 from silently accepting an INVALID index left behind by an interrupted
// CONCURRENTLY build (or a cancelled one), and names the repair.
func TestRetentionIndexGuardRefusesInvalidIndex(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	// The refused migration leaves schema_migrations dirty at 000086 on purpose.
	// Reset on exit so the next test's `migrate up` starts from an empty database.
	t.Cleanup(func() { resetSchema(t, f.db) })
	rewindTo(t, f, 84)

	createInvalidRetentionIndex(t, ctx, f)
	assertRetentionIndexInvalid(t, ctx, f.db)

	err := Up(f.dsn)
	if err == nil {
		t.Fatal("expected 000086 to refuse the INVALID retention index")
	}
	for _, want := range []string{
		retentionGuardIndex,
		"INVALID",
		"DROP INDEX CONCURRENTLY ibex_core." + retentionGuardIndex + ";",
		"migrate force 84",
	} {
		if !strings.Contains(err.Error(), want) {
			t.Fatalf("guard error does not contain %q: %v", want, err)
		}
	}
}

// TestRetentionIndexRollbackKeepsIndex proves 000086's down is a no-op: a
// one-step rollback to 85 keeps the retention index, and reapplying 86 accepts
// the still-valid index without dropping or rebuilding it.
func TestRetentionIndexRollbackKeepsIndex(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	t.Cleanup(func() { resetSchema(t, f.db) })

	// Head moves as later migrations land; start this rollback check at 86 so it
	// still exercises only 000086's down/up cycle, then confirm Up returns to
	// whatever head this checkout carries.
	head, dirty, err := Version(f.dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || head < 86 {
		t.Fatalf("fixture version = %d (dirty=%v), want clean and >= 86", head, dirty)
	}
	rewindTo(t, f, 86)
	assertVersionAndRetentionIndex(t, ctx, f, 86)
	if err := Down(f.dsn); err != nil {
		t.Fatalf("down to 85: %v", err)
	}
	assertVersionAndRetentionIndex(t, ctx, f, 85)
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up to head: %v", err)
	}
	assertVersionAndRetentionIndex(t, ctx, f, head)
}

// assertVersionAndRetentionIndex checks the migration version, then confirms
// the retention index exists and is valid and ready.
func assertVersionAndRetentionIndex(t *testing.T, ctx context.Context, f *tenancyFixture, want uint) {
	t.Helper()
	version, dirty, err := Version(f.dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty || version != want {
		t.Fatalf("version = %d (dirty=%v), want %d", version, dirty, want)
	}
	var valid, ready bool
	err = f.db.QueryRowContext(ctx, `
		SELECT i.indisvalid, i.indisready
		  FROM pg_index i
		 WHERE i.indexrelid = to_regclass('ibex_core.idx_idempotency_ledger_finalized_updated')`).
		Scan(&valid, &ready)
	if err != nil {
		t.Fatalf("read retention index catalog flags at %d: %v", want, err)
	}
	if !valid || !ready {
		t.Fatalf("retention index at %d: indisvalid=%v indisready=%v, want both true", want, valid, ready)
	}
}

// createInvalidRetentionIndex cancels a CONCURRENTLY build with a
// statement_timeout while another transaction holds an older snapshot, which
// is the state an interrupted build leaves behind.
func createInvalidRetentionIndex(t *testing.T, ctx context.Context, f *tenancyFixture) {
	t.Helper()
	holder, err := f.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelRepeatableRead})
	if err != nil {
		t.Fatalf("begin snapshot holder: %v", err)
	}
	defer func() { _ = holder.Rollback() }()
	var count int
	if err := holder.QueryRowContext(ctx,
		`SELECT count(*) FROM ibex_core.idempotency_ledger`).Scan(&count); err != nil {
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
		CREATE INDEX CONCURRENTLY idx_idempotency_ledger_finalized_updated
		    ON ibex_core.idempotency_ledger (updated_at)
		    WHERE state = 'finalized'`)
	if err == nil {
		t.Fatal("expected concurrent build to time out behind the older snapshot")
	}
	if !strings.Contains(err.Error(), "statement timeout") &&
		!strings.Contains(err.Error(), "canceling statement") {
		t.Fatalf("expected statement_timeout cancellation, got: %v", err)
	}
}

// assertRetentionIndexInvalid reads the catalog directly: an INVALID index is
// present but has indisvalid = false.
func assertRetentionIndexInvalid(t *testing.T, ctx context.Context, db *sql.DB) {
	t.Helper()
	var valid, ready bool
	err := db.QueryRowContext(ctx, `
		SELECT i.indisvalid, i.indisready
		  FROM pg_index i
		 WHERE i.indexrelid = to_regclass('ibex_core.idx_idempotency_ledger_finalized_updated')`).
		Scan(&valid, &ready)
	if err != nil {
		t.Fatalf("read retention index catalog flags: %v", err)
	}
	if valid {
		t.Fatalf("expected INVALID retention index, got indisvalid=%v indisready=%v", valid, ready)
	}
}
