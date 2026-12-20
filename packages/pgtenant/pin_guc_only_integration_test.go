//go:build integration

package pgtenant_test

import (
	"context"
	"errors"
	"testing"

	"github.com/Rick1330/ibex-harness/infra/testing/pgprovision"
	"github.com/Rick1330/ibex-harness/infra/testing/runtimeconn"
	"github.com/google/uuid"
	"github.com/lib/pq"
)

// TestGUCOnly_RuntimeLoginFails42501 proves the tenant GUC alone is not enough
// under the real ibex_runtime login. ibex_runtime is NOINHERIT and holds no
// table grant of its own, so a transaction that sets app.current_org_id but
// never pins ibex_app must fail with SQLSTATE 42501 rather than read rows.
// This is the opposite failure of
// TestHazard_RolePinWithoutOrgGUC_ReturnsZeroRows, where the role pin alone
// returns zero rows; together they show the role pin is required and the GUC
// is required.
func TestGUCOnly_RuntimeLoginFails42501(t *testing.T) {
	ctx := context.Background()
	dsn := runtimeconn.DSN()

	owner := runtimeconn.OpenDB(t, dsn)
	// Register the owner close before seeding: cleanups run LIFO, so the
	// fixture deletes registered by seedHazardFixture run while owner is open.
	t.Cleanup(func() { _ = owner.Close() })

	orgID := uuid.New()
	seedHazardFixture(t, ctx, owner, orgID)

	pgprovision.CapabilityLogins(t, dsn)
	runtimeDB := runtimeconn.OpenRuntimeDB(t, dsn)
	t.Cleanup(func() { _ = runtimeDB.Close() })

	var currentUser string
	if err := runtimeDB.QueryRowContext(ctx, `SELECT current_user`).Scan(&currentUser); err != nil {
		t.Fatalf("select current_user: %v", err)
	}
	if currentUser != "ibex_runtime" {
		t.Fatalf("connected role = %q, want ibex_runtime", currentUser)
	}

	tx, err := runtimeDB.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin runtime tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()

	// The tenant GUC alone. No SET LOCAL ROLE ibex_app: this is the shape a
	// missing role pin leaves behind.
	if _, err := tx.ExecContext(ctx,
		`SELECT set_config('app.current_org_id', $1, true)`, orgID.String()); err != nil {
		t.Fatalf("set app.current_org_id: %v", err)
	}

	var visible int
	err = tx.QueryRowContext(ctx,
		`SELECT COUNT(*) FROM ibex_core.agents WHERE org_id = $1`, orgID).Scan(&visible)
	if err == nil {
		t.Fatalf("tenant read without role pin succeeded with %d rows, want SQLSTATE 42501", visible)
	}
	var pqErr *pq.Error
	if !errors.As(err, &pqErr) {
		t.Fatalf("tenant read without role pin: expected *pq.Error 42501, got %T: %v", err, err)
	}
	if pqErr.Code != "42501" {
		t.Fatalf("tenant read without role pin: SQLSTATE = %s, want 42501: %v", pqErr.Code, err)
	}
}
