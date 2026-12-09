//go:build integration

package testutil

import (
	"context"
	"database/sql"
	"fmt"
	"testing"
	"time"

	_ "github.com/lib/pq"
)

// OpenDB opens a Postgres connection and skips the test when the database is unreachable.
func OpenDB(t testing.TB, dsn string) *sql.DB {
	t.Helper()
	db, err := sql.Open("postgres", dsn)
	if err != nil {
		t.Fatalf("open db: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		_ = db.Close()
		t.Skipf("postgres not available: %v", err)
	}
	return db
}

// WithServiceAccount runs fn in one transaction on the fixture connection.
//
// It no longer sets app.is_service_account: migration 000063 stopped every
// tenant policy reading that GUC, so setting it was a no-op that kept a
// forgeable term alive in the tests. Fixtures that need cross-tenant seeding
// run on the owner login the test DSN already provides, where RLS is not
// enforced; a fixture that must prove isolation uses WithAppRole instead.
func WithServiceAccount(ctx context.Context, db *sql.DB, fn func(tx *sql.Tx) error) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("begin tx: %w", err)
	}
	defer func() { _ = tx.Rollback() }()
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// WithAppRole runs fn in a transaction using the ibex_app role (RLS enforced).
func WithAppRole(ctx context.Context, db *sql.DB, fn func(tx *sql.Tx) error) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("begin tx: %w", err)
	}
	defer func() { _ = tx.Rollback() }()
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		return fmt.Errorf("set role: %w", err)
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// MustSetOrgContext sets app.current_org_id on the transaction (RLS tenant scope).
func MustSetOrgContext(t testing.TB, tx *sql.Tx, orgID string) {
	t.Helper()
	ctx := context.Background()
	if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
		t.Fatalf("set org context: %v", err)
	}
}
