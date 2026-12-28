//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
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

// shutdownFixture bundles the seeded tenant, persisted outbox row, and runtime
// configuration used by the shutdown/recovery case.
type shutdownFixture struct {
	t       *testing.T
	ctx     context.Context
	chConn  driver.Conn
	admin   *sql.DB
	orgID   uuid.UUID
	agentID uuid.UUID
	rowID   uuid.UUID
	key     projectionKey
	cfg     config.Config
}

func newShutdownFixture(t *testing.T) *shutdownFixture {
	t.Helper()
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
	return &shutdownFixture{
		t: t, ctx: ctx, chConn: chConn, admin: admin,
		orgID: orgID, agentID: agentID, rowID: rowID, key: key, cfg: cfg,
	}
}

func (f *shutdownFixture) requireAbandonedClaim(label string) {
	f.t.Helper()
	state := readOutboxState(f.t, f.admin, f.rowID)
	if state.status != "in_flight" || state.attempts != 1 {
		f.t.Fatalf("%s row status=%s attempts=%d, want in_flight attempts=1",
			label, state.status, state.attempts)
	}
	if got := finalProjectionCount(f.t, f.chConn, f.key); got != 0 {
		f.t.Fatalf("%s projection rows=%d want 0", label, got)
	}
}

func (f *shutdownFixture) backdateClaimedAt() {
	f.t.Helper()
	if _, err := f.admin.ExecContext(f.ctx,
		`UPDATE ibex_core.evidence_outbox SET claimed_at = NOW() - INTERVAL '5 seconds' WHERE id = $1`,
		f.rowID); err != nil {
		f.t.Fatalf("backdate claimed_at: %v", err)
	}
}

func (f *shutdownFixture) requireRecoveryAndDelivery(rt2 *runtime) {
	f.t.Helper()
	recovered, err := rt2.relay.RecoverInFlight(f.ctx, f.cfg.RecoverAfter)
	if err != nil {
		f.t.Fatalf("RecoverInFlight: %v", err)
	}
	if recovered != 1 {
		f.t.Fatalf("recovered=%d want 1", recovered)
	}
	batch := processRelayBatch(f.t, f.ctx, rt2.relay, "process recovered batch")
	requireRelayBatch(f.t, batch, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1})
	requireOutboxState(f.t, f.admin, f.rowID, outboxStateExpectation{
		status: "delivered", attempts: 2, checkAttempts: true,
	})
	waitForFinalProjectionCount(f.t, f.chConn, f.key, 1)
}

func (f *shutdownFixture) requireNoPostRecoveryClaims(rt2 *runtime) {
	f.t.Helper()
	batch := processRelayBatch(f.t, f.ctx, rt2.relay, "post-recovery process batch")
	if batch.Claimed != 0 {
		f.t.Fatalf("post-recovery batch = %+v, want claimed=0", batch)
	}
}

type blockedServe struct {
	fixture          *shutdownFixture
	rt               *runtime
	gate             *gateFencedDeliverer
	done             chan int
	signalCh         chan os.Signal
	closedOnShutdown atomic.Bool
	goroutineStarted bool
	signalSent       bool
	finished         bool
}

func startBlockedServe(t *testing.T, f *shutdownFixture) *blockedServe {
	t.Helper()
	reg1 := ibexmetrics.NewRelay("relay-shutdown-it")
	rt1, err := openRuntime(f.ctx, f.cfg, reg1)
	if err != nil {
		t.Fatalf("openRuntime rt1: %v", err)
	}
	serve := &blockedServe{
		fixture:  f,
		rt:       rt1,
		gate:     newGateFencedDeliverer(errors.New("gate deliverer released")),
		done:     make(chan int, 1),
		signalCh: make(chan os.Signal, 1),
	}
	t.Cleanup(serve.cleanup)
	if err := serve.installBlockingRelay(); err != nil {
		t.Fatal(err)
	}
	serve.goroutineStarted = true
	go func() {
		serve.done <- serveRelay(f.cfg, logger.Discard("relay-shutdown-it"), reg1, rt1, serve.signalCh)
	}()
	return serve
}

func (s *blockedServe) cleanup() {
	s.fixture.t.Helper()
	if s.goroutineStarted && !s.finished {
		s.sendShutdownSignal()
		if _, ok := s.awaitDone(); !ok {
			s.fixture.t.Error("serveRelay did not exit during cleanup")
		}
	}
	s.gate.cleanup()
	if !s.closedOnShutdown.Load() {
		_ = closeRuntime(s.rt)
	}
}

func (s *blockedServe) sendShutdownSignal() {
	if s.signalSent {
		return
	}
	s.signalSent = true
	s.signalCh <- syscall.SIGTERM
}

func (s *blockedServe) recordDone() {
	s.finished = true
	s.closedOnShutdown.Store(true)
}

func (s *blockedServe) awaitDone() (int, bool) {
	select {
	case code := <-s.done:
		s.recordDone()
		return code, true
	case <-time.After(10 * time.Second):
		return 0, false
	}
}

func (s *blockedServe) installBlockingRelay() error {
	blockingRelay, err := evidenceoutbox.NewRelay(s.rt.db, s.gate,
		evidenceoutbox.RelayConfig{
			BatchSize:   16,
			MaxAttempts: 3,
			Allowlist:   relayAllowlist(s.fixture.orgID, s.fixture.agentID),
		})
	if err != nil {
		return err
	}
	s.rt.relay = blockingRelay
	return nil
}

func (s *blockedServe) waitEntered() {
	select {
	case <-s.gate.entered:
	case code := <-s.done:
		s.recordDone()
		s.fixture.t.Fatalf("serveRelay exited before delivery entered: code=%d", code)
	case <-time.After(10 * time.Second):
		s.fixture.t.Fatal("timed out waiting for delivery to enter")
	}
}

func (s *blockedServe) stopWithDrainTimeout() {
	s.sendShutdownSignal()
	code, ok := s.awaitDone()
	if !ok {
		s.fixture.t.Fatal("serveRelay did not exit after SIGTERM")
	}
	if code != 1 {
		s.fixture.t.Fatalf("drain timeout exit code=%d want 1", code)
	}
}

func (s *blockedServe) releaseAndWaitReturned() {
	s.gate.closeRelease()
	s.gate.waitReturned(s.fixture.t)
}

func openRecoveryRuntime(t *testing.T, f *shutdownFixture) (*runtime, func() error) {
	t.Helper()
	reg2 := ibexmetrics.NewRelay("relay-shutdown-recovery-it")
	rt2, err := openRuntime(f.ctx, f.cfg, reg2)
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
	return rt2, closeRT2
}
