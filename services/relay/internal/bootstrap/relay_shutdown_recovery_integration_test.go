//go:build integration

package bootstrap

import (
	"context"
	"errors"
	"os"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	ibexconfig "github.com/Rick1330/ibex-harness/packages/config"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// gateFencedDeliverer blocks inside delivery until release is closed, ignoring
// ctx so a drain timeout can be observed deterministically.
type gateFencedDeliverer struct {
	entered      chan struct{}
	release      chan struct{}
	returned     chan struct{}
	started      atomic.Bool
	enteredOnce  sync.Once
	releaseOnce  sync.Once
	returnedOnce sync.Once
	err          error
}

func newGateFencedDeliverer(err error) *gateFencedDeliverer {
	return &gateFencedDeliverer{
		entered:  make(chan struct{}),
		release:  make(chan struct{}),
		returned: make(chan struct{}),
		err:      err,
	}
}

func (d *gateFencedDeliverer) Deliver(_ context.Context, row evidenceoutbox.OutboxRow) error {
	if row.TombstoneFence == nil {
		return errors.New("gate deliverer: row missing tombstone fence")
	}
	return d.DeliverWithTombstoneFence(context.Background(), row, *row.TombstoneFence)
}

func (d *gateFencedDeliverer) DeliverWithTombstoneFence(_ context.Context, _ evidenceoutbox.OutboxRow, _ evidenceoutbox.TombstoneFence) error {
	d.started.Store(true)
	d.enteredOnce.Do(func() { close(d.entered) })
	select {
	case <-d.release:
	}
	d.returnedOnce.Do(func() { close(d.returned) })
	return d.err
}

func (d *gateFencedDeliverer) closeRelease() {
	d.releaseOnce.Do(func() { close(d.release) })
}

func (d *gateFencedDeliverer) waitReturned(t *testing.T) {
	t.Helper()
	if !d.started.Load() {
		return
	}
	select {
	case <-d.returned:
	case <-time.After(5 * time.Second):
		t.Fatal("gate deliverer did not return after release")
	}
}

func (d *gateFencedDeliverer) cleanup() {
	d.closeRelease()
	if !d.started.Load() {
		return
	}
	select {
	case <-d.returned:
	case <-time.After(5 * time.Second):
	}
}

// TestIntegration_RelayShutdownRecovery proves a drain timeout leaves the
// abandoned claim in_flight (never acknowledged), and a fresh runtime recovers
// that stale claim and delivers it exactly as a restart would.
func TestIntegration_RelayShutdownRecovery(t *testing.T) {
	ctx := context.Background()
	chConn, chDSN := openClickHouseTestConn(t)
	truncateEvidenceEvents(t, chConn)

	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, "relay-shutdown-recovery")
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

	cfg := config.Config{
		PostgresDSN:      ibexconfig.Secret(relaytest.DSN()),
		ClickHouseDSN:    ibexconfig.Secret(chDSN),
		PollInterval:     time.Hour,
		BatchSize:        16,
		MaxAttempts:      3,
		RecoverAfter:     time.Second,
		OperationTimeout: 5 * time.Second,
		ErrorBackoff:     time.Second,
		ShutdownTimeout:  300 * time.Millisecond,
		Port:             "0",
		AllowedOrgIDs:    []uuid.UUID{orgID},
		AllowedAgentIDs:  []uuid.UUID{agentID},
	}

	reg1 := ibexmetrics.NewRelay("relay-shutdown-it")
	rt1, err := openRuntime(ctx, cfg, reg1)
	if err != nil {
		t.Fatalf("openRuntime rt1: %v", err)
	}
	// serveRelay's shutdown hooks close rt1.sink and rt1.db once shutdown runs.
	// Track that so cleanup only closes rt1 on an early failure before that.
	var rt1ClosedOnShutdown atomic.Bool
	t.Cleanup(func() {
		if !rt1ClosedOnShutdown.Load() {
			_ = closeRuntime(rt1)
		}
	})

	gate := newGateFencedDeliverer(errors.New("gate deliverer released"))
	t.Cleanup(gate.cleanup)
	blockingRelay, err := evidenceoutbox.NewRelay(rt1.db, gate,
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: 3,
			Allowlist:   relayAllowlist(orgID, agentID),
		})
	if err != nil {
		t.Fatal(err)
	}
	rt1.relay = blockingRelay

	signalCh := make(chan os.Signal, 1)
	done := make(chan int, 1)
	go func() {
		done <- serveRelay(cfg, logger.Discard("relay-shutdown-it"), reg1, rt1, signalCh)
	}()

	select {
	case <-gate.entered:
	case code := <-done:
		rt1ClosedOnShutdown.Store(true)
		t.Fatalf("serveRelay exited before delivery entered: code=%d", code)
	case <-time.After(10 * time.Second):
		t.Fatal("timed out waiting for delivery to enter")
	}

	state := readOutboxState(t, admin, rowID)
	if state.status != "in_flight" || state.attempts != 1 {
		t.Fatalf("claimed row status=%s attempts=%d, want in_flight attempts=1", state.status, state.attempts)
	}
	if got := finalProjectionCount(t, chConn, key); got != 0 {
		t.Fatalf("blocked delivery projected %d rows want 0", got)
	}

	signalCh <- syscall.SIGTERM
	var code int
	select {
	case code = <-done:
		rt1ClosedOnShutdown.Store(true)
	case <-time.After(10 * time.Second):
		t.Fatal("serveRelay did not exit after SIGTERM")
	}
	if code != 1 {
		t.Fatalf("drain timeout exit code=%d want 1", code)
	}

	state = readOutboxState(t, admin, rowID)
	if state.status != "in_flight" || state.attempts != 1 {
		t.Fatalf("post-timeout row status=%s attempts=%d, want in_flight attempts=1", state.status, state.attempts)
	}
	if got := finalProjectionCount(t, chConn, key); got != 0 {
		t.Fatalf("post-timeout projection rows=%d want 0", got)
	}

	// serveRelay does not expose its loopDone channel, but shutdown has already
	// returned after closing rt1.sink and rt1.db (drain timed out while the gate
	// ignored ctx). Releasing the gate only after serveRelay returned means the
	// unblocked loop can at most attempt bookkeeping against those closed pools,
	// which fails closed and cannot mutate shared state. waitReturned then
	// confirms the blocked delivery goroutine has finished before recovery.
	gate.closeRelease()
	gate.waitReturned(t)

	if _, err := admin.ExecContext(ctx,
		`UPDATE ibex_core.evidence_outbox SET claimed_at = NOW() - INTERVAL '5 seconds' WHERE id = $1`,
		rowID); err != nil {
		t.Fatalf("backdate claimed_at: %v", err)
	}

	reg2 := ibexmetrics.NewRelay("relay-shutdown-recovery-it")
	rt2, err := openRuntime(ctx, cfg, reg2)
	if err != nil {
		t.Fatalf("openRuntime rt2: %v", err)
	}
	var closeRT2Once sync.Once
	var closeRT2Err error
	closeRT2 := func() error {
		closeRT2Once.Do(func() { closeRT2Err = closeRuntime(rt2) })
		return closeRT2Err
	}
	t.Cleanup(func() { _ = closeRT2() })

	recovered, err := rt2.relay.RecoverInFlight(ctx, cfg.RecoverAfter)
	if err != nil {
		t.Fatalf("RecoverInFlight: %v", err)
	}
	if recovered != 1 {
		t.Fatalf("recovered=%d want 1", recovered)
	}
	batch, err := rt2.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("process recovered batch: %v", err)
	}
	if batch.Claimed != 1 || batch.Delivered != 1 || batch.Failed != 0 || batch.Poisoned != 0 {
		t.Fatalf("recovered batch = %+v, want claimed=1 delivered=1", batch)
	}
	state = readOutboxState(t, admin, rowID)
	if state.status != "delivered" || state.attempts != 2 {
		t.Fatalf("recovered row status=%s attempts=%d, want delivered attempts=2", state.status, state.attempts)
	}
	waitForFinalProjectionCount(t, chConn, key, 1)

	batch, err = rt2.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("post-recovery process batch: %v", err)
	}
	if batch.Claimed != 0 {
		t.Fatalf("post-recovery batch = %+v, want claimed=0", batch)
	}
	if err := closeRT2(); err != nil {
		t.Fatalf("closeRuntime rt2: %v", err)
	}
}
