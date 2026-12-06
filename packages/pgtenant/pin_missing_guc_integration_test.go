//go:build integration

package pgtenant_test

import (
	"context"
	"database/sql"
	"testing"

	"github.com/Rick1330/ibex-harness/infra/testing/runtimeconn"
	"github.com/google/uuid"
)

// seedHazardFixture inserts one organization and one agent as the owner and
// asserts the row is visible to its author. It registers the delete cleanup, so
// a failed assertion cannot leave the fixture behind for the next run.
//
// The test DSN connects as the migration owner, a superuser, so the seed
// bypasses RLS without writing a tenant GUC.
func seedHazardFixture(t *testing.T, ctx context.Context, db *sql.DB, orgID uuid.UUID) {
	t.Helper()
	agentID := uuid.New()
	slug := "s08-" + orgID.String()[:8]

	t.Cleanup(func() {
		_, _ = db.ExecContext(context.Background(),
			`DELETE FROM ibex_core.agents WHERE org_id = $1`, orgID)
		_, _ = db.ExecContext(context.Background(),
			`DELETE FROM ibex_core.organizations WHERE id = $1`, orgID)
	})

	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if _, err := db.ExecContext(ctx,
		`INSERT INTO ibex_core.organizations (id, name, slug) VALUES ($1, $2, $3)`,
		orgID, "S08 characterisation", slug); err != nil {
		t.Fatalf("seed organization: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
	if _, err := db.ExecContext(ctx,
		`INSERT INTO ibex_core.agents (id, org_id, name, slug) VALUES ($1, $2, $3, $4)`,
		agentID, orgID, "S08 agent", slug); err != nil {
		t.Fatalf("seed agent: %v", err)
	}
	assertSeededAsOwner(t, ctx, db, orgID)
}

// assertSeededAsOwner fails unless exactly the one seeded agent is visible to
// the owner login that wrote it.
func assertSeededAsOwner(t *testing.T, ctx context.Context, db *sql.DB, orgID uuid.UUID) {
	t.Helper()
	var seeded int
	if err := db.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ibex_core.agents WHERE org_id = $1`, orgID).Scan(&seeded); err != nil {
		t.Fatalf("count seeded row as owner: %v", err)
	}
	if seeded != 1 {
		t.Fatalf("seeded rows = %d, want 1", seeded)
	}
}

// TestHazard_RolePinWithoutOrgGUC_ReturnsZeroRows characterises a hazard, not an
// isolation guarantee. It is deliberately NOT an isolation test and must not be
// cited as evidence that tenant isolation works: it shows that a role-only pin
// returns zero rows instead of failing, which is the silent failure the S08
// guard exists to prevent.
//
// SET LOCAL ROLE ibex_app inside a transaction succeeds. The tenant read that
// follows also succeeds. It returns zero rows, because app.current_org_id is
// unset and the RLS policy compares org_id to NULL -- not false, not an error,
// zero rows. A real tenant read and a miss are indistinguishable at the call
// site, which is why the owner-login test suite cannot see a missing pin and
// why the static guard checks the role pin and the GUC together.
//
// The test asserts the current behaviour, not the desired one: it passes while
// the hazard exists. If a future migration makes an unset selector raise (for
// example by using current_setting without the missing_ok form and a NOT NULL
// cast), this test should fail and the characterisation should be revisited.
func TestHazard_RolePinWithoutOrgGUC_ReturnsZeroRows(t *testing.T) {
	ctx := context.Background()
	db := runtimeconn.OpenDB(t, runtimeconn.DSN())
	t.Cleanup(func() { _ = db.Close() })

	orgID := uuid.New()
	seedHazardFixture(t, ctx, db, orgID)

	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin: %v", err)
	}
	defer func() { _ = tx.Rollback() }()

	// The role pin alone. No set_config, no pgtenant.PinOrg: this is exactly the
	// shape a missing pin leaves behind.
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		t.Fatalf("set local role: %v", err)
	}

	var visible int
	if err := tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ibex_core.agents WHERE org_id = $1`, orgID).Scan(&visible); err != nil {
		t.Fatalf("tenant read after role-only pin: %v", err)
	}
	if visible != 0 {
		t.Fatalf("rows visible without app.current_org_id = %d, want 0; "+
			"the hazard is no longer silent, revisit the characterisation", visible)
	}
}
