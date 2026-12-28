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

// finalProjectionRow is the FINAL projection state for one exact tenant key.
type finalProjectionRow struct {
	count   uint64
	payload string
}

func queryFinalProjection(t *testing.T, conn driver.Conn, key projectionKey) finalProjectionRow {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	var row finalProjectionRow
	if err := conn.QueryRow(ctx,
		`SELECT count(), max(payload) FROM ibex.evidence_events FINAL
		 WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?`,
		key.orgID, key.eventID, key.seq).Scan(&row.count, &row.payload); err != nil {
		t.Fatalf("query FINAL projection: %v", err)
	}
	return row
}

func finalProjectionCount(t *testing.T, conn driver.Conn, key projectionKey) uint64 {
	t.Helper()
	return queryFinalProjection(t, conn, key).count
}

func requireFinalProjectionCount(t *testing.T, conn driver.Conn, key projectionKey, want uint64) {
	t.Helper()
	if got := finalProjectionCount(t, conn, key); got != want {
		t.Fatalf("FINAL projection rows=%d want %d (org=%s event=%s seq=%d)",
			got, want, key.orgID, key.eventID, key.seq)
	}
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
	return queryFinalProjection(t, conn, key).payload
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

// outboxTimestampShift carries the relative available_at/created_at offsets
// applied to an outbox row.
type outboxTimestampShift struct {
	available time.Duration
	created   time.Duration
}

func setOutboxTimestamps(t *testing.T, admin *sql.DB, id uuid.UUID, shift outboxTimestampShift) {
	t.Helper()
	_, err := admin.ExecContext(context.Background(), `
		UPDATE ibex_core.evidence_outbox
		SET available_at = NOW() + make_interval(secs => $2::double precision),
		    created_at = NOW() + make_interval(secs => $3::double precision)
		WHERE id = $1`, id, shift.available.Seconds(), shift.created.Seconds())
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

func processRelayBatch(
	t *testing.T, ctx context.Context, relay *evidenceoutbox.Relay, label string,
) evidenceoutbox.RelayBatchResult {
	t.Helper()
	batch, err := relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("%s: %v", label, err)
	}
	return batch
}

func requireRelayBatch(t *testing.T, got, want evidenceoutbox.RelayBatchResult) {
	t.Helper()
	if got != want {
		t.Fatalf("batch = %+v, want %+v", got, want)
	}
}

type outboxStateExpectation struct {
	status        string
	attempts      int
	checkAttempts bool
}

func requireOutboxState(
	t *testing.T, admin *sql.DB, id uuid.UUID, want outboxStateExpectation,
) outboxRowState {
	t.Helper()
	state := readOutboxState(t, admin, id)
	if state.status != want.status {
		t.Fatalf("status=%s want %s", state.status, want.status)
	}
	if want.checkAttempts && state.attempts != want.attempts {
		t.Fatalf("status=%s attempts=%d, want status=%s attempts=%d",
			state.status, state.attempts, want.status, want.attempts)
	}
	return state
}

func requireContains(t *testing.T, got, wantSubstring string) {
	t.Helper()
	if !strings.Contains(got, wantSubstring) {
		t.Fatalf("value=%q want substring %q", got, wantSubstring)
	}
}

func readOutboxPayload(t *testing.T, admin *sql.DB, id uuid.UUID) string {
	t.Helper()
	var payload string
	if err := admin.QueryRowContext(context.Background(),
		`SELECT payload::text FROM ibex_core.evidence_outbox WHERE id = $1`, id).
		Scan(&payload); err != nil {
		t.Fatalf("read outbox payload id=%s: %v", id, err)
	}
	return payload
}
