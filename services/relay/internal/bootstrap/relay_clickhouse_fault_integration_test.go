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
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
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
	ctx   context.Context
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

	pinned, err := relayfence.OpenDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	reg := ibexmetrics.NewRelay("relay-ch-fault")
	checker, err := relayfence.NewSessionFenceChecker(pinned, reg)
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
	return &clickHouseFaultEnv{ctx: ctx, admin: admin, relay: relay, fault: fault, rowID: rowID, key: key}
}

func backdateOutboxAvailable(t *testing.T, admin *sql.DB, id uuid.UUID) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(),
		`UPDATE ibex_core.evidence_outbox SET available_at = NOW() - INTERVAL '1 second' WHERE id = $1`,
		id); err != nil {
		t.Fatalf("backdate available_at: %v", err)
	}
}

func setOutboxAttempts(t *testing.T, admin *sql.DB, id uuid.UUID, attempts int) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(),
		`UPDATE ibex_core.evidence_outbox SET attempts = $2 WHERE id = $1`,
		id, attempts); err != nil {
		t.Fatalf("set attempts: %v", err)
	}
}

// TestIntegration_RelayClickHouseFault opens and pings ClickHouse before
// entering subtests: an unset/unreachable CLICKHOUSE_TEST_NATIVE_DSN must SKIP
// this test at the parent level rather than PASS with skipped subtests. The
// ping also precedes any table mutation.
func TestIntegration_RelayClickHouseFault(t *testing.T) {
	chConn, _ := openClickHouseTestConn(t)
	t.Run("transient", func(t *testing.T) {
		runClickHouseFaultTransient(t, chConn)
	})
	t.Run("persistent", func(t *testing.T) {
		runClickHouseFaultPersistent(t, chConn)
	})
}

func runClickHouseFaultTransient(t *testing.T, chConn driver.Conn) {
	t.Helper()
	const (
		priorAttempts = 5
		maxAttempts   = 12
	)
	env := newClickHouseFaultEnv(t, chConn, "relay-ch-fault-transient", maxAttempts)
	// Attempt 6 gets retryBackoffSeconds(6) in [30s, 60s], which makes the
	// post-failure available_at assertion robust without waiting on wall time.
	setOutboxAttempts(t, env.admin, env.rowID, priorAttempts)

	batch := processRelayBatch(t, env.ctx, env.relay, "first process batch")
	observedAfter := readDatabaseNow(t, env.admin)
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Failed: 1})
	state := requireOutboxState(t, env.admin, env.rowID, outboxStateExpectation{
		status: "failed", attempts: priorAttempts + 1, checkAttempts: true,
	})
	requireContains(t, state.lastError, injectedClickHouseInsertFault)
	requireBackoffAfterFailure(t, state, observedAfter)
	requireFinalProjectionCount(t, env.fault.Conn, env.key, 0)

	backdateOutboxAvailable(t, env.admin, env.rowID)
	env.fault.failInsert.Store(false)

	batch = processRelayBatch(t, env.ctx, env.relay, "second process batch")
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1})
	state = requireOutboxState(t, env.admin, env.rowID, outboxStateExpectation{
		status: "delivered", attempts: priorAttempts + 2, checkAttempts: true,
	})
	requireMinInsertAttempts(t, env.fault, 2)
	waitForFinalProjectionCount(t, env.fault.Conn, env.key, 1)

	batch = processRelayBatch(t, env.ctx, env.relay, "third process batch")
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{})
}

func runClickHouseFaultPersistent(t *testing.T, chConn driver.Conn) {
	t.Helper()
	env := newClickHouseFaultEnv(t, chConn, "relay-ch-fault-persistent", 2)

	batch := processRelayBatch(t, env.ctx, env.relay, "first process batch")
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Failed: 1})
	backdateOutboxAvailable(t, env.admin, env.rowID)

	batch = processRelayBatch(t, env.ctx, env.relay, "second process batch")
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Poisoned: 1})
	state := requireOutboxState(t, env.admin, env.rowID, outboxStateExpectation{
		status: "poison", attempts: 2, checkAttempts: true,
	})
	requireContains(t, state.lastError, injectedClickHouseInsertFault)

	batch = processRelayBatch(t, env.ctx, env.relay, "third process batch")
	requireRelayBatch(t, batch, evidenceoutbox.RelayBatchResult{})
	requireFinalProjectionCount(t, env.fault.Conn, env.key, 0)
}

// requireBackoffAfterFailure compares available_at against a DB clock read
// immediately after ProcessBatch returned, not claimed_at (which would also
// count delivery time). mark_failure settles the failure just before returning
// and adds [30s, 60s] for attempt 6, so the observed margin must be 25-61s
// (5s slack for the post-return DB clock read). Omitted backoff leaves
// available_at at/before observedAfter and fails the lower bound.
func requireBackoffAfterFailure(t *testing.T, state outboxRowState, observedAfter time.Time) {
	t.Helper()
	delay := state.availableAt.Sub(observedAfter)
	if delay < 25*time.Second || delay > 61*time.Second {
		t.Fatalf("failed row available_at=%s observed_after=%s margin=%s, want 30-60s retry delay",
			state.availableAt, observedAfter, delay)
	}
}

func requireMinInsertAttempts(t *testing.T, fault *failingClickHouseConn, want int64) {
	t.Helper()
	if attempts := fault.insertAttempts.Load(); attempts < want {
		t.Fatalf("insert attempts=%d want >= %d", attempts, want)
	}
}
