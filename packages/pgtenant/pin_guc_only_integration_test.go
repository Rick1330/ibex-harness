//go:build integration

package pgtenant_test

import (
	"context"
	"database/sql"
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

// seedTwoHazardFixtures seeds two independent organizations, one agent each,
// and returns their IDs.
func seedTwoHazardFixtures(t *testing.T, ctx context.Context, owner *sql.DB) (uuid.UUID, uuid.UUID) {
	t.Helper()
	orgA := uuid.New()
	orgB := uuid.New()
	seedHazardFixture(t, ctx, owner, orgA)
	seedHazardFixture(t, ctx, owner, orgB)
	return orgA, orgB
}

// bypassTx binds a transaction to the test so helpers need no explicit context
// or *testing.T parameter.
type bypassTx struct {
	t  *testing.T
	tx *sql.Tx
}

// exec runs a statement in the transaction and fails the test with label on error.
func (b bypassTx) exec(label, query string, args ...any) {
	b.t.Helper()
	if _, err := b.tx.ExecContext(b.t.Context(), query, args...); err != nil {
		b.t.Fatalf("%s: %v", label, err)
	}
}

// count runs a COUNT query in the transaction and fails the test with label on error.
func (b bypassTx) count(label, query string, args ...any) int {
	b.t.Helper()
	var count int
	if err := b.tx.QueryRowContext(b.t.Context(), query, args...).Scan(&count); err != nil {
		b.t.Fatalf("%s: %v", label, err)
	}
	return count
}

// beginBypassGucTx starts a runtime transaction pinned to ibex_app with the
// retired bypass GUC set and orgID selected as the current tenant.
func beginBypassGucTx(t *testing.T, ctx context.Context, runtimeDB *sql.DB, orgID uuid.UUID) *sql.Tx {
	t.Helper()
	tx, err := runtimeDB.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin runtime tx: %v", err)
	}
	t.Cleanup(func() { _ = tx.Rollback() })

	bt := bypassTx{t: t, tx: tx}
	bt.exec("set local role ibex_app", `SET LOCAL ROLE ibex_app`)
	// The retired bypass GUC, set the way the old policy would have honoured.
	bt.exec("set app.is_service_account",
		`SELECT set_config('app.is_service_account', 'true', true)`)
	bt.exec("set app.current_org_id",
		`SELECT set_config('app.current_org_id', $1, true)`, orgID.String())
	return tx
}

func countAllAgents(bt bypassTx) int {
	bt.t.Helper()
	return bt.count("unfiltered tenant read", `SELECT COUNT(*) FROM ibex_core.agents`)
}

func countAgentsInOrg(bt bypassTx, orgID uuid.UUID) int {
	bt.t.Helper()
	return bt.count("foreign tenant read",
		`SELECT COUNT(*) FROM ibex_core.agents WHERE org_id = $1`, orgID)
}

// TestServiceAccountGUC_DoesNotGrantBypass proves the retired
// app.is_service_account GUC grants no cross-tenant reach under the real
// ibex_runtime login. Migration 000063 replaced the forgeable GUC with
// current_user predicates; setting it to 'true' alongside a pinned ibex_app role
// and one tenant's org GUC must still expose only that tenant's row.
func TestServiceAccountGUC_DoesNotGrantBypass(t *testing.T) {
	ctx := context.Background()
	dsn := runtimeconn.DSN()

	owner := runtimeconn.OpenDB(t, dsn)
	// Register the owner close before seeding: cleanups run LIFO, so the
	// fixture deletes registered by seedHazardFixture run while owner is open.
	t.Cleanup(func() { _ = owner.Close() })

	orgA, orgB := seedTwoHazardFixtures(t, ctx, owner)

	pgprovision.CapabilityLogins(t, dsn)
	runtimeDB := runtimeconn.OpenRuntimeDB(t, dsn)
	t.Cleanup(func() { _ = runtimeDB.Close() })

	bt := bypassTx{t: t, tx: beginBypassGucTx(t, ctx, runtimeDB, orgA)}

	if visible := countAllAgents(bt); visible != 1 {
		t.Fatalf("unfiltered rows visible = %d, want 1 (only org A); "+
			"app.is_service_account must grant no bypass", visible)
	}
	if foreign := countAgentsInOrg(bt, orgB); foreign != 0 {
		t.Fatalf("foreign rows visible = %d, want 0; "+
			"app.is_service_account must not bypass RLS", foreign)
	}
}
