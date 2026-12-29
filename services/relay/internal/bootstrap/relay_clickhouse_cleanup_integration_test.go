//go:build integration

package bootstrap

import (
	"context"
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

const injectedClickHouseDeleteFault = "injected clickhouse delete fault"

// deleteFaultClickHouseConn wraps a real ClickHouse connection and fails only
// the tombstone compensation DELETE while failDelete is set; all other Exec and
// QueryRow calls delegate unchanged so projection INSERT and queries still work.
//
// Limitation: this is connector-level fault injection. It proves relay cleanup
// bookkeeping and poison compensation routing around a failed ClickHouse
// mutation, not wire-level partial acknowledgements or ambiguous mutation
// outcomes.
type deleteFaultClickHouseConn struct {
	driver.Conn
	failDelete     atomic.Bool
	deleteAttempts atomic.Int64
	err            error
}

func (c *deleteFaultClickHouseConn) Exec(ctx context.Context, query string, args ...any) error {
	if strings.HasPrefix(strings.TrimSpace(query), "ALTER TABLE ibex.evidence_events DELETE") {
		c.deleteAttempts.Add(1)
		if c.failDelete.Load() {
			return c.err
		}
	}
	return c.Conn.Exec(ctx, query, args...)
}

type clickHouseCleanupEnv struct {
	t       *testing.T
	fixture *tombstoneReplayFixture
	fault   *deleteFaultClickHouseConn
	relay   *evidenceoutbox.Relay
}

func newClickHouseCleanupEnv(t *testing.T, maxAttempts int) *clickHouseCleanupEnv {
	t.Helper()
	f := newTombstoneReplayFixture(t)
	f.collideTenantIdentity()
	fault := &deleteFaultClickHouseConn{Conn: f.chConn, err: errors.New(injectedClickHouseDeleteFault)}
	relay := newCleanupReplayRelay(t, f, fault, maxAttempts)
	return &clickHouseCleanupEnv{t: t, fixture: f, fault: fault, relay: relay}
}

func newCleanupReplayRelay(
	t *testing.T, f *tombstoneReplayFixture, conn driver.Conn, maxAttempts int,
) *evidenceoutbox.Relay {
	t.Helper()
	pinned, err := relayfence.OpenDB(f.ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	reg := ibexmetrics.NewRelay("relay-ch-cleanup")
	checker, err := relayfence.NewSessionFenceChecker(pinned, reg)
	if err != nil {
		t.Fatal(err)
	}
	sink, err := clickhousesink.New(conn, checker)
	if err != nil {
		t.Fatal(err)
	}
	allowlist := evidenceoutbox.RelayAllowlist{
		OrgIDs:   []uuid.UUID{f.tenantA.orgID, f.tenantB.orgID},
		AgentIDs: []uuid.UUID{f.tenantA.agentID, f.tenantB.agentID},
	}
	relay, err := evidenceoutbox.NewRelay(pinned, newMetricsDeliverer(sink, reg, 0),
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: maxAttempts,
			Allowlist:   allowlist,
		})
	if err != nil {
		t.Fatal(err)
	}
	return relay
}

func (e *clickHouseCleanupEnv) requireCleanupFailure(label string, wantAttempts int) {
	e.t.Helper()
	batch := processRelayBatch(e.t, e.fixture.ctx, e.relay, label)
	requireRelayBatch(e.t, batch, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	})
	state := requireOutboxState(e.t, e.fixture.admin, e.fixture.rowA, outboxStateExpectation{
		status: "failed", attempts: wantAttempts, checkAttempts: true,
	})
	requireContains(e.t, state.lastError, "projection cleanup pending")
	requireContains(e.t, state.lastError, injectedClickHouseDeleteFault)
	requireCleanupPending(e.t, e.fixture.admin, e.fixture.rowA, true)
}

// TestIntegration_RelayClickHouseCleanupObligation exercises the real ClickHouse
// tombstone compensation path: a failed exact-key DELETE keeps the row failed
// with the durable cleanup flag even at the attempt ceiling, then a successful
// compensation clears the flag and poisons the row while preserving the other
// tenant's colliding projection key.
func TestIntegration_RelayClickHouseCleanupObligation(t *testing.T) {
	env := newClickHouseCleanupEnv(t, 2)
	f := env.fixture
	f.deliverInitial(env.relay)
	f.softDeleteAndResetA()
	env.fault.failDelete.Store(true)

	env.requireCleanupFailure("first cleanup attempt", 1)
	requireFinalProjectionCount(t, f.chConn, f.keyA, 1)

	backdateOutboxAvailable(t, f.admin, f.rowA)
	env.requireCleanupFailure("cleanup attempt at max", 2)
	requireFinalProjectionCount(t, f.chConn, f.keyA, 1)

	env.fault.failDelete.Store(false)
	backdateOutboxAvailable(t, f.admin, f.rowA)
	f.requireReplayPoisonedA(env.relay)
	requireOutboxState(t, f.admin, f.rowA, outboxStateExpectation{
		status: "poison", attempts: 3, checkAttempts: true,
	})
	requireCleanupPending(t, f.admin, f.rowA, false)
	f.requireTenantBPreserved()
	f.requireNoFurtherClaims(env.relay)
	requireMinDeleteAttempts(t, env.fault, 3)
}

func requireMinDeleteAttempts(t *testing.T, fault *deleteFaultClickHouseConn, want int64) {
	t.Helper()
	if got := fault.deleteAttempts.Load(); got < want {
		t.Fatalf("delete attempts=%d want >= %d", got, want)
	}
}
