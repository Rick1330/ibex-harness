//go:build integration

package session

import (
	"context"
	"database/sql"
	"testing"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	"github.com/Rick1330/ibex-harness/packages/telemetry"
	"github.com/google/uuid"

	_ "github.com/lib/pq" // PostgreSQL driver for integration tests
)

type producerRedactionE2EFixture struct {
	admin     *sql.DB
	relayDB   *sql.DB
	chConn    driver.Conn
	store     *evidenceoutbox.Store
	sink      *clickhousesink.Sink
	fenceRead *pkgsession.PostgresStore
}

func newProducerRedactionE2EFixture(t *testing.T) *producerRedactionE2EFixture {
	t.Helper()
	pgDSN := postgresDSNConfigE2E{dsn: postgresTestDSNE2E()}
	// Skip before any schema/row mutation when either dependency is unusable.
	admin := openSkippedPostgresE2E(t, pgDSN.dsn)
	chDSN, chConn := openSkippedClickHouseE2E(t)
	ensurePostgresEvidenceSchemaE2E(t, pgDSN, admin)
	ensureClickHouseEvidenceTableE2E(t, chConn)
	relayDB := openPinnedRelayDBE2E(t, pgDSN)
	return &producerRedactionE2EFixture{
		admin:     admin,
		relayDB:   relayDB,
		chConn:    chConn,
		store:     mustEvidenceStoreE2E(t, admin),
		sink:      mustClickHouseSinkE2E(t, chDSN, relayDB),
		fenceRead: mustFenceStoreE2E(t, admin),
	}
}

func openSkippedPostgresE2E(t *testing.T, dsn string) *sql.DB {
	t.Helper()
	admin, err := sql.Open("postgres", dsn)
	if err != nil {
		t.Fatalf("open postgres: %v", err)
	}
	t.Cleanup(func() { _ = admin.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	err = admin.PingContext(ctx)
	cancel()
	if err != nil {
		t.Skipf("postgres not available: %v", err)
	}
	return admin
}

func openSkippedClickHouseE2E(t *testing.T) (string, driver.Conn) {
	t.Helper()
	chDSN := clickHouseNativeDSNE2E()
	if chDSN == "" {
		t.Skip("CLICKHOUSE_TEST_NATIVE_DSN is not set")
	}
	options, err := clickhouse.ParseDSN(chDSN)
	if err != nil {
		t.Fatalf("parse clickhouse dsn: %v", err)
	}
	chConn, err := clickhouse.Open(options)
	if err != nil {
		t.Fatalf("open clickhouse: %v", err)
	}
	t.Cleanup(func() { _ = chConn.Close() })
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	err = chConn.Ping(ctx)
	cancel()
	if err != nil {
		t.Skipf("clickhouse not available: %v", err)
	}
	return chDSN, chConn
}

func mustFenceStoreE2E(t *testing.T, db *sql.DB) *pkgsession.PostgresStore {
	t.Helper()
	fenceRead, err := pkgsession.NewPostgresStore(pkgsession.PostgresStoreDeps{
		DB: db, Tracer: telemetry.NoopTracer("producer-redaction-e2e"),
	})
	if err != nil {
		t.Fatalf("session fence store: %v", err)
	}
	return fenceRead
}

func mustEvidenceStoreE2E(t *testing.T, db *sql.DB) *evidenceoutbox.Store {
	t.Helper()
	store, err := evidenceoutbox.NewStore(db)
	if err != nil {
		t.Fatalf("evidence store: %v", err)
	}
	return store
}

func mustClickHouseSinkE2E(t *testing.T, chDSN string, relayDB *sql.DB) *clickhousesink.Sink {
	t.Helper()
	checker, err := relayfence.NewSessionFenceChecker(relayDB, ibexmetrics.NewRelay("proxy-session-e2e"))
	if err != nil {
		t.Fatalf("new session fence checker: %v", err)
	}
	sink, err := clickhousesink.Open(context.Background(), chDSN, checker)
	if err != nil {
		t.Fatalf("open clickhouse sink: %v", err)
	}
	t.Cleanup(func() { _ = sink.Close() })
	return sink
}

func (f *producerRedactionE2EFixture) newRelay(t *testing.T, orgID, agentID uuid.UUID) *evidenceoutbox.Relay {
	t.Helper()
	relay, err := evidenceoutbox.NewRelay(f.relayDB, fencedSinkDelivererE2E{next: f.sink}, evidenceoutbox.RelayConfig{
		BatchSize:   64,
		MaxAttempts: 3,
		Allowlist: evidenceoutbox.RelayAllowlist{
			OrgIDs:   []uuid.UUID{orgID},
			AgentIDs: []uuid.UUID{agentID},
		},
	})
	if err != nil {
		t.Fatalf("new relay: %v", err)
	}
	return relay
}
