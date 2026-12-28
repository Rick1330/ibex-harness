//go:build integration

package session

import (
	"context"
	"database/sql"
	"fmt"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	migratepg "github.com/Rick1330/ibex-harness/infra/migrations/postgres"
	"github.com/google/uuid"
)

const (
	defaultProducerRedactionPGDSN = "postgres://ibex:ibex@localhost:5433/ibex_test?sslmode=disable"
	relayRoleForE2E               = "ibex_evidence_relay"
)

func postgresTestDSNE2E() string {
	pgDSN := strings.TrimSpace(os.Getenv("POSTGRES_TEST_DSN"))
	if pgDSN == "" {
		return defaultProducerRedactionPGDSN
	}
	return pgDSN
}

func clickHouseNativeDSNE2E() string {
	return strings.TrimSpace(os.Getenv("CLICKHOUSE_TEST_NATIVE_DSN"))
}

type postgresDSNConfigE2E struct {
	dsn string
}

type relayRoleURLConfigE2E struct {
	dsn    string
	option string
}

// Test-local copy of services/relay/internal/bootstrap/wire.go pinRelayRole.
// This package cannot import services/relay/internal/...; the copy only pins a
// test connection and is not evidence about production wiring.
func pinRelayRoleE2E(cfg postgresDSNConfigE2E) (string, error) {
	dsn := strings.TrimSpace(cfg.dsn)
	if dsn == "" {
		return "", fmt.Errorf("producer redaction e2e: postgres DSN is empty")
	}
	option := "-c role=" + relayRoleForE2E
	if strings.Contains(dsn, "://") {
		return pinRelayRoleURLDSNE2E(relayRoleURLConfigE2E{dsn: dsn, option: option})
	}
	if strings.Contains(dsn, "options=") {
		return "", fmt.Errorf("producer redaction e2e: keyword-form DSN with options is not supported")
	}
	return dsn + " options='-c role=" + relayRoleForE2E + "'", nil
}

func pinRelayRoleURLDSNE2E(cfg relayRoleURLConfigE2E) (string, error) {
	u, err := url.Parse(cfg.dsn)
	if err != nil {
		return "", fmt.Errorf("producer redaction e2e: invalid postgres DSN")
	}
	q := u.Query()
	if existing := strings.TrimSpace(q.Get("options")); existing != "" {
		q.Set("options", existing+" "+cfg.option)
	} else {
		q.Set("options", cfg.option)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

func ensurePostgresEvidenceSchemaE2E(t *testing.T, cfg postgresDSNConfigE2E, db *sql.DB) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	ready, err := postgresEvidenceSchemaReadyE2E(ctx, db)
	if err != nil {
		t.Fatalf("check postgres evidence schema: %v", err)
	}
	if ready {
		return
	}
	// The shared test database may be empty outside CI. Migrate up only when
	// required objects are absent; never reset or drop the shared schema.
	if err := migratepg.Up(cfg.dsn); err != nil {
		t.Fatalf("migrate postgres evidence schema: %v", err)
	}
	recheckCtx, cancelRecheck := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancelRecheck()
	ready, err = postgresEvidenceSchemaReadyE2E(recheckCtx, db)
	if err != nil {
		t.Fatalf("recheck postgres evidence schema: %v", err)
	}
	if !ready {
		t.Fatal("postgres evidence schema is missing required relay/evidence objects after migrations")
	}
}

func postgresEvidenceSchemaReadyE2E(ctx context.Context, db *sql.DB) (bool, error) {
	var ready bool
	err := db.QueryRowContext(ctx, `
SELECT
  to_regclass('ibex_core.evidence_outbox') IS NOT NULL
  AND EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'ibex_core' AND table_name = 'sessions'
      AND column_name = 'evidence_fence_version'
  )
  AND EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'ibex_core'
      AND p.proname = 'evidence_outbox_check_session_fence'
      AND oidvectortypes(p.proargtypes) = 'uuid, uuid, bigint'
  )
  AND EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'ibex_core'
      AND p.proname = 'evidence_outbox_claim_pending'
      AND oidvectortypes(p.proargtypes) = 'integer, text[], text[]'
  )
  AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ibex_evidence_relay')`).Scan(&ready)
	return ready, err
}

func ensureClickHouseEvidenceTableE2E(t *testing.T, conn driver.Conn) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	// Include the tenant predicate even in this readiness probe so every
	// ClickHouse query in this file carries org_id.
	var count uint64
	if err := conn.QueryRow(ctx,
		`SELECT count() FROM ibex.evidence_events WHERE org_id = ? AND 1 = 0`,
		uuid.Nil,
	).Scan(&count); err != nil {
		t.Fatalf("clickhouse ibex.evidence_events is unavailable (run ClickHouse migrations): %v", err)
	}
}

func openPinnedRelayDBE2E(t *testing.T, cfg postgresDSNConfigE2E) *sql.DB {
	t.Helper()
	pinned, err := pinRelayRoleE2E(cfg)
	if err != nil {
		t.Fatalf("pin relay role: %v", err)
	}
	db, err := sql.Open("postgres", pinned)
	if err != nil {
		t.Fatalf("open relay postgres: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := db.PingContext(ctx); err != nil {
		t.Fatalf("relay postgres ping: %v", err)
	}
	var currentUser string
	if err := db.QueryRowContext(ctx, `SELECT current_user`).Scan(&currentUser); err != nil {
		t.Fatalf("select current_user: %v", err)
	}
	if currentUser != relayRoleForE2E {
		t.Fatalf("current_user=%q want %q", currentUser, relayRoleForE2E)
	}
	return db
}
