//go:build integration

package relayfence

import (
	"context"
	"os"
	"strings"
	"testing"
	"time"
)

// TestOpenDB_Integration exercises the real PostgreSQL success path for OpenDB.
// The database must already be migrated with the ibex_evidence_relay role
// granted to the login role; this test does not run migrations.
func TestOpenDB_Integration(t *testing.T) {
	dsn := strings.TrimSpace(os.Getenv("POSTGRES_TEST_DSN"))
	if dsn == "" {
		t.Skip("POSTGRES_TEST_DSN not set")
	}
	db, err := OpenDB(context.Background(), dsn, 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })

	if got := db.Stats().MaxOpenConnections; got != relayMaxOpenConns {
		t.Fatalf("MaxOpenConnections: got %d, want %d", got, relayMaxOpenConns)
	}
	var current string
	if err := db.QueryRowContext(context.Background(), `SELECT current_user`).Scan(&current); err != nil {
		t.Fatalf("query current_user: %v", err)
	}
	if current != RoleName {
		t.Fatalf("current_user: got %q, want %q", current, RoleName)
	}
}
