//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/fence"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

const injectedClickHouseInsertFault = "injected clickhouse insert fault"

// failingClickHouseConn wraps a real ClickHouse connection and fails only the
// projection INSERT while failInsert is set. Other Exec statements (for example
// the tombstone ALTER TABLE DELETE compensation) pass through unchanged.
//
// Limitation: this is connector-level fault injection only. It proves relay
// failed/poison bookkeeping on an insert error, not wire-level partial acks,
// reconnect behavior, or ambiguous insert outcomes.
type failingClickHouseConn struct {
	driver.Conn
	failInsert     atomic.Bool
	insertAttempts atomic.Int64
	err            error
}

func (c *failingClickHouseConn) Exec(ctx context.Context, query string, args ...any) error {
	if strings.HasPrefix(strings.TrimSpace(query), "INSERT INTO ibex.evidence_events") {
		c.insertAttempts.Add(1)
		if c.failInsert.Load() {
			return c.err
		}
	}
	return c.Conn.Exec(ctx, query, args...)
}

type clickHouseFaultEnv struct {
	admin *sql.DB
	relay *evidenceoutbox.Relay
	fault *failingClickHouseConn
	rowID uuid.UUID
	key   projectionKey
}

func newClickHouseFaultEnv(t *testing.T, chConn driver.Conn, slug string, maxAttempts int) *clickHouseFaultEnv {
	t.Helper()
	ctx := context.Background()
	truncateEvidenceEvents(t, chConn)

	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, slug)
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	persisted, err := store.PersistRun(ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		t.Fatalf("persist run: %v", err)
	}
	rowID := requireSingleOutboxID(t, persisted)
	key := readOutboxKey(t, admin, rowID)

	fault := &failingClickHouseConn{Conn: chConn, err: errors.New(injectedClickHouseInsertFault)}
	fault.failInsert.Store(true)

	pinned, err := openRelayDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("openRelayDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	reg := ibexmetrics.NewRelay("relay-ch-fault")
	checker, err := fence.NewSessionFenceChecker(pinned, reg)
	if err != nil {
		t.Fatal(err)
	}
	sink, err := clickhousesink.New(fault, checker)
	if err != nil {
		t.Fatal(err)
	}
	relay, err := evidenceoutbox.NewRelay(pinned, newMetricsDeliverer(sink, reg, 0),
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: maxAttempts,
			Allowlist:   relayAllowlist(orgID, agentID),
		})
	if err != nil {
		t.Fatal(err)
	}
	return &clickHouseFaultEnv{admin: admin, relay: relay, fault: fault, rowID: rowID, key: key}
}

func backdateOutboxAvailable(t *testing.T, admin *sql.DB, id uuid.UUID) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(),
		`UPDATE ibex_core.evidence_outbox SET available_at = NOW() - INTERVAL '1 second' WHERE id = $1`,
		id); err != nil {
		t.Fatalf("backdate available_at: %v", err)
	}
}

func TestIntegration_RelayClickHouseFault(t *testing.T) {
	// Open and ping ClickHouse before entering subtests: an unset/unreachable
	// CLICKHOUSE_TEST_NATIVE_DSN must SKIP this test at the parent level rather
	// than PASS with skipped subtests. The ping also precedes any table mutation.
	chConn, _ := openClickHouseTestConn(t)

	t.Run("transient", func(t *testing.T) {
		env := newClickHouseFaultEnv(t, chConn, "relay-ch-fault-transient", 3)
		ctx := context.Background()

		batch, err := env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("first process batch: %v", err)
		}
		if batch.Claimed != 1 || batch.Failed != 1 || batch.Delivered != 0 || batch.Poisoned != 0 {
			t.Fatalf("first batch = %+v, want claimed=1 failed=1", batch)
		}
		state := readOutboxState(t, env.admin, env.rowID)
		if state.status != "failed" || state.attempts != 1 {
			t.Fatalf("state status=%s attempts=%d, want failed attempts=1", state.status, state.attempts)
		}
		if !strings.Contains(state.lastError, injectedClickHouseInsertFault) {
			t.Fatalf("last_error=%q want injected fault text", state.lastError)
		}
		// Deterministic backoff check against the row's own claim timestamp:
		// mark_failure sets available_at = NOW() + delay with delay >= 1s, and
		// claimed_at was written at claim time before the failure. Comparing to
		// wall-clock NOW() here races slow runners; comparing to claimed_at does
		// not, and still fails if the backoff delay is omitted.
		if !state.claimedAt.Valid {
			t.Fatalf("failed row claimed_at is NULL, want claim timestamp")
		}
		if delay := state.availableAt.Sub(state.claimedAt.Time); delay < time.Second {
			t.Fatalf("failed row available_at-claimed_at=%s (available_at=%s claimed_at=%s), want >= 1s backoff",
				delay, state.availableAt, state.claimedAt.Time)
		}
		if got := finalProjectionCount(t, env.fault.Conn, env.key); got != 0 {
			t.Fatalf("FINAL rows=%d want 0", got)
		}

		backdateOutboxAvailable(t, env.admin, env.rowID)
		env.fault.failInsert.Store(false)

		batch, err = env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("second process batch: %v", err)
		}
		if batch.Claimed != 1 || batch.Delivered != 1 || batch.Failed != 0 || batch.Poisoned != 0 {
			t.Fatalf("second batch = %+v, want claimed=1 delivered=1", batch)
		}
		state = readOutboxState(t, env.admin, env.rowID)
		if state.status != "delivered" || state.attempts != 2 {
			t.Fatalf("state status=%s attempts=%d, want delivered attempts=2", state.status, state.attempts)
		}
		if attempts := env.fault.insertAttempts.Load(); attempts < 2 {
			t.Fatalf("insert attempts=%d want >= 2", attempts)
		}
		waitForFinalProjectionCount(t, env.fault.Conn, env.key, 1)

		batch, err = env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("third process batch: %v", err)
		}
		if batch.Claimed != 0 {
			t.Fatalf("third batch = %+v, want claimed=0", batch)
		}
	})

	t.Run("persistent", func(t *testing.T) {
		env := newClickHouseFaultEnv(t, chConn, "relay-ch-fault-persistent", 2)
		ctx := context.Background()

		batch, err := env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("first process batch: %v", err)
		}
		if batch.Claimed != 1 || batch.Failed != 1 || batch.Delivered != 0 || batch.Poisoned != 0 {
			t.Fatalf("first batch = %+v, want claimed=1 failed=1", batch)
		}
		backdateOutboxAvailable(t, env.admin, env.rowID)

		batch, err = env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("second process batch: %v", err)
		}
		if batch.Claimed != 1 || batch.Poisoned != 1 || batch.Delivered != 0 || batch.Failed != 0 {
			t.Fatalf("second batch = %+v, want claimed=1 poisoned=1", batch)
		}
		state := readOutboxState(t, env.admin, env.rowID)
		if state.status != "poison" || state.attempts != 2 {
			t.Fatalf("state status=%s attempts=%d, want poison attempts=2", state.status, state.attempts)
		}
		if !strings.Contains(state.lastError, injectedClickHouseInsertFault) {
			t.Fatalf("last_error=%q want injected fault text", state.lastError)
		}

		batch, err = env.relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("third process batch: %v", err)
		}
		if batch.Claimed != 0 {
			t.Fatalf("third batch = %+v, want claimed=0", batch)
		}
		if got := finalProjectionCount(t, env.fault.Conn, env.key); got != 0 {
			t.Fatalf("FINAL rows=%d want 0", got)
		}
	})
}
