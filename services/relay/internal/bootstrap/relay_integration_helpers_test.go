//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"os"
	"strings"
	"testing"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

// openClickHouseTestConn opens a real ClickHouse driver connection, skipping
// when CLICKHOUSE_TEST_NATIVE_DSN is unset or unreachable. Callers must invoke
// this before mutating PostgreSQL or ClickHouse state so an unconfigured
// environment skips cleanly.
//
// These integration tests mutate shared state (the ibex_core PostgreSQL schema
// and the ibex.evidence_events ClickHouse table) and must be run serialized
// with `go test -p 1`; parallel package runs would corrupt each other's state.
func openClickHouseTestConn(t *testing.T) (driver.Conn, string) {
	t.Helper()
	dsn := strings.TrimSpace(os.Getenv("CLICKHOUSE_TEST_NATIVE_DSN"))
	if dsn == "" {
		t.Skip("CLICKHOUSE_TEST_NATIVE_DSN is not set")
	}
	options, err := clickhouse.ParseDSN(dsn)
	if err != nil {
		t.Fatalf("parse clickhouse dsn: %v", err)
	}
	conn, err := clickhouse.Open(options)
	if err != nil {
		t.Fatalf("open clickhouse: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := conn.Ping(ctx); err != nil {
		_ = conn.Close()
		t.Skipf("ClickHouse at CLICKHOUSE_TEST_NATIVE_DSN is unreachable: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	return conn, dsn
}

func truncateEvidenceEvents(t *testing.T, conn driver.Conn) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := conn.Exec(ctx, "TRUNCATE TABLE ibex.evidence_events"); err != nil {
		t.Fatalf("truncate evidence_events: %v", err)
	}
}

// projectionKey is the tenant-scoped exact projection identity.
type projectionKey struct {
	orgID   uuid.UUID
	eventID uuid.UUID
	seq     int64
}

func finalProjectionCount(t *testing.T, conn driver.Conn, key projectionKey) uint64 {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	var count uint64
	if err := conn.QueryRow(ctx,
		`SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?`,
		key.orgID, key.eventID, key.seq).Scan(&count); err != nil {
		t.Fatalf("query FINAL projection count: %v", err)
	}
	return count
}

func waitForFinalProjectionCount(t *testing.T, conn driver.Conn, key projectionKey, want uint64) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for {
		got := finalProjectionCount(t, conn, key)
		if got == want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("FINAL projection rows=%d want %d (org=%s event=%s seq=%d)",
				got, want, key.orgID, key.eventID, key.seq)
		}
		time.Sleep(50 * time.Millisecond)
	}
}

func finalProjectionPayload(t *testing.T, conn driver.Conn, key projectionKey) string {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	var payload string
	if err := conn.QueryRow(ctx,
		`SELECT payload FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ? LIMIT 1`,
		key.orgID, key.eventID, key.seq).Scan(&payload); err != nil {
		t.Fatalf("query FINAL projection payload: %v", err)
	}
	return payload
}

// outboxRowState is the relay bookkeeping slice asserted by the integration tests.
type outboxRowState struct {
	status      string
	attempts    int
	lastError   string
	availableAt time.Time
	claimedAt   sql.NullTime
	deliveredAt sql.NullTime
}

func readOutboxState(t *testing.T, admin *sql.DB, id uuid.UUID) outboxRowState {
	t.Helper()
	var state outboxRowState
	err := admin.QueryRowContext(context.Background(), `
		SELECT delivery_status, attempts, COALESCE(last_error, ''),
		       available_at, claimed_at, delivered_at
		FROM ibex_core.evidence_outbox WHERE id = $1`, id).
		Scan(&state.status, &state.attempts, &state.lastError,
			&state.availableAt, &state.claimedAt, &state.deliveredAt)
	if err != nil {
		t.Fatalf("read outbox state id=%s: %v", id, err)
	}
	return state
}

func readOutboxKey(t *testing.T, admin *sql.DB, id uuid.UUID) projectionKey {
	t.Helper()
	var key projectionKey
	err := admin.QueryRowContext(context.Background(),
		`SELECT org_id, event_id, aggregate_seq FROM ibex_core.evidence_outbox WHERE id = $1`, id).
		Scan(&key.orgID, &key.eventID, &key.seq)
	if err != nil {
		t.Fatalf("read outbox key id=%s: %v", id, err)
	}
	return key
}

func setOutboxTimestamps(t *testing.T, admin *sql.DB, id uuid.UUID, availableShift, createdShift time.Duration) {
	t.Helper()
	_, err := admin.ExecContext(context.Background(), `
		UPDATE ibex_core.evidence_outbox
		SET available_at = NOW() + make_interval(secs => $2::double precision),
		    created_at = NOW() + make_interval(secs => $3::double precision)
		WHERE id = $1`, id, availableShift.Seconds(), createdShift.Seconds())
	if err != nil {
		t.Fatalf("set outbox timestamps id=%s: %v", id, err)
	}
}

func requireSingleOutboxID(t *testing.T, persisted evidenceoutbox.PersistResult) uuid.UUID {
	t.Helper()
	if len(persisted.OutboxIDs) != 1 {
		t.Fatalf("expected 1 outbox row, got %d", len(persisted.OutboxIDs))
	}
	return persisted.OutboxIDs[0]
}
