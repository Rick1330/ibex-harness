package bootstrap

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
	dto "github.com/prometheus/client_model/go"
)

type stubRelay struct {
	recoverN       int64
	recoverErr     error
	recoverOlder   time.Duration
	recoverBlock   bool
	batchResult    evidenceoutbox.RelayBatchResult
	batchErr       error
	batchCalls     atomic.Int64
	recoverCalls   atomic.Int64
	cleanupBacklog int64
	cleanupErr     error
	cleanupCalls   atomic.Int64
}

func (s *stubRelay) CleanupBacklog(context.Context) (int64, error) {
	s.cleanupCalls.Add(1)
	if s.cleanupErr != nil {
		return 0, s.cleanupErr
	}
	return s.cleanupBacklog, nil
}

func (s *stubRelay) ProcessBatch(context.Context) (evidenceoutbox.RelayBatchResult, error) {
	s.batchCalls.Add(1)
	return s.batchResult, s.batchErr
}

func (s *stubRelay) RecoverInFlight(ctx context.Context, olderThan time.Duration) (int64, error) {
	s.recoverCalls.Add(1)
	s.recoverOlder = olderThan
	if s.recoverBlock {
		// Block until the operation context times out, so the error is a real
		// operation deadline rather than a synthetic error value.
		<-ctx.Done()
		return 0, ctx.Err()
	}
	return s.recoverN, s.recoverErr
}

func loopTestDeps(stub *stubRelay) (loopDeps, *ibexmetrics.RelayRegistry) {
	reg := ibexmetrics.NewRelay("test-relay")
	return loopDeps{
		relay:   stub,
		metrics: reg,
		log:     logger.Discard("relay-test"),
		cfg: config.Config{
			PollInterval:     time.Millisecond,
			BatchSize:        1,
			MaxAttempts:      1,
			RecoverAfter:     time.Second,
			OperationTimeout: time.Second,
			ErrorBackoff:     time.Millisecond,
		},
	}, reg
}

func TestRunOnce_RecordsBatchOutcome(t *testing.T) {
	stub := &stubRelay{
		recoverN: 2,
		batchResult: evidenceoutbox.RelayBatchResult{
			Claimed: 3, Delivered: 2, Failed: 1, Poisoned: 0, CleanupPending: 2,
		},
	}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err != nil {
		t.Fatalf("runOnce: %v", err)
	}
	if stub.recoverOlder != time.Second {
		t.Fatalf("recover olderThan: got %s", stub.recoverOlder)
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_claimed_total":          3,
		"ibex_relay_delivered_total":        2,
		"ibex_relay_retried_total":          1,
		"ibex_relay_recovered_total":        2,
		"ibex_relay_dead_letter_total":      0,
		"ibex_relay_cleanup_failures_total": 2,
		"ibex_relay_recover_errors_total":   0,
	})
	if got := metricSeriesCount(t, reg, "ibex_relay_batch_duration_seconds"); got != 1 {
		t.Fatalf("batch duration series: %d", got)
	}
}

func assertMetrics(t *testing.T, reg *ibexmetrics.RelayRegistry, want map[string]float64) {
	t.Helper()
	for name, expected := range want {
		if got := metricValue(t, reg, name); got != expected {
			t.Fatalf("%s: got %v want %v", name, got, expected)
		}
	}
}

func TestRunOnce_RecoverFailureSkipsBatch(t *testing.T) {
	stub := &stubRelay{recoverErr: errors.New("db down")}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("recover failure must surface")
	}
	if stub.batchCalls.Load() != 0 {
		t.Fatalf("batch must not run after recover failure, calls=%d", stub.batchCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_recover_errors_total":   1,
		"ibex_relay_cleanup_failures_total": 0,
		"ibex_relay_claimed_total":          0,
		"ibex_relay_delivered_total":        0,
		"ibex_relay_retried_total":          0,
		"ibex_relay_dead_letter_total":      0,
	})
}

func TestRunOnce_CanceledParentDuringRecoverDoesNotCountError(t *testing.T) {
	stub := &stubRelay{recoverErr: fmt.Errorf("recover: %w", context.Canceled)}
	deps, reg := loopTestDeps(stub)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := runOnce(ctx, deps); err == nil {
		t.Fatal("canceled parent recovery must still surface the error")
	}
	if stub.batchCalls.Load() != 0 {
		t.Fatalf("batch must not run after parent cancellation, calls=%d", stub.batchCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_recover_errors_total": 0,
	})
}

func TestRunOnce_RecoverTimeoutWithLiveParentCountsError(t *testing.T) {
	stub := &stubRelay{recoverBlock: true}
	deps, reg := loopTestDeps(stub)
	deps.cfg.OperationTimeout = 20 * time.Millisecond
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("recover failure must surface")
	}
	if stub.batchCalls.Load() != 0 {
		t.Fatalf("batch must not run after recover failure, calls=%d", stub.batchCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_recover_errors_total": 1,
	})
}

func TestRunOnce_BatchFailureRecordsErrorResult(t *testing.T) {
	stub := &stubRelay{batchErr: errors.New("claim failed")}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("batch failure must surface")
	}
	if stub.batchCalls.Load() != 1 {
		t.Fatalf("batch calls: %d", stub.batchCalls.Load())
	}
	if got := metricSeriesCount(t, reg, "ibex_relay_batches_total"); got != 1 {
		t.Fatalf("batch result series: %d", got)
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_cleanup_failures_total": 0,
		"ibex_relay_recover_errors_total":   0,
	})
}

func TestCleanupBacklogRefreshTimeout(t *testing.T) {
	cases := []struct {
		name             string
		operationTimeout time.Duration
		want             time.Duration
	}{
		// Values above the refresh cap clamp to cleanupBacklogMaxRefreshTimeout.
		{"above cap", 30 * time.Second, cleanupBacklogMaxRefreshTimeout},
		// Exactly at the cap stays at the cap.
		{"at cap", cleanupBacklogMaxRefreshTimeout, cleanupBacklogMaxRefreshTimeout},
		// Values below the cap are used as the cycle budget.
		{"below cap", 2 * time.Second, 2 * time.Second},
		// Non-positive falls back to the cap; cfg validation enforces >= 1s,
		// so this guards the helper directly.
		{"zero fallback", 0, cleanupBacklogMaxRefreshTimeout},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := cleanupBacklogRefreshTimeout(config.Config{OperationTimeout: tc.operationTimeout})
			if got != tc.want {
				t.Fatalf("cleanupBacklogRefreshTimeout(%s) = %s, want %s",
					tc.operationTimeout, got, tc.want)
			}
		})
	}
}

func TestRunOnce_RefreshesCleanupBacklog(t *testing.T) {
	stub := &stubRelay{cleanupBacklog: 3}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err != nil {
		t.Fatalf("runOnce: %v", err)
	}
	if stub.cleanupCalls.Load() != 1 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_cleanup_backlog_rows":                 3,
		"ibex_relay_cleanup_backlog_refresh_errors_total": 0,
	})
}

func TestRunOnce_CleanupBacklogFailureIsNonFatalAndRetainsGauge(t *testing.T) {
	stub := &stubRelay{cleanupBacklog: 7}
	deps, reg := loopTestDeps(stub)
	var buf bytes.Buffer
	log, err := logger.New(logger.Config{Service: "relay-test", Writer: &buf})
	if err != nil {
		t.Fatal(err)
	}
	deps.log = log
	if err := runOnce(context.Background(), deps); err != nil {
		t.Fatalf("first run: %v", err)
	}
	stub.cleanupErr = errors.New("backlog query down")
	if err := runOnce(context.Background(), deps); err != nil {
		t.Fatalf("cleanup failure must not fail the cycle: %v", err)
	}
	if stub.cleanupCalls.Load() != 2 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_cleanup_backlog_rows":                 7,
		"ibex_relay_cleanup_backlog_refresh_errors_total": 1,
	})
	if !strings.Contains(buf.String(), "cleanup backlog refresh failed") {
		t.Fatalf("expected warn log, got %q", buf.String())
	}
}

func TestRunOnce_CleanupBacklogFailureDoesNotBlockDelivery(t *testing.T) {
	stub := &stubRelay{
		batchResult: evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1},
		cleanupErr:  errors.New("backlog query down"),
	}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err != nil {
		t.Fatalf("cleanup failure must not fail the cycle: %v", err)
	}
	if stub.batchCalls.Load() != 1 {
		t.Fatalf("batch calls: %d", stub.batchCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_delivered_total":                      1,
		"ibex_relay_cleanup_backlog_rows":                 0,
		"ibex_relay_cleanup_backlog_refresh_errors_total": 1,
	})
}

func TestRunOnce_RefreshesBacklogAfterRecoverFailure(t *testing.T) {
	stub := &stubRelay{recoverErr: errors.New("db down"), cleanupBacklog: 5}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("recover failure must surface")
	}
	if stub.batchCalls.Load() != 0 {
		t.Fatalf("batch calls: %d", stub.batchCalls.Load())
	}
	if stub.cleanupCalls.Load() != 1 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_recover_errors_total":                 1,
		"ibex_relay_cleanup_backlog_rows":                 5,
		"ibex_relay_cleanup_backlog_refresh_errors_total": 0,
	})
}

func TestRunOnce_RefreshesBacklogAfterPartialBatch(t *testing.T) {
	stub := &stubRelay{
		batchResult:    evidenceoutbox.RelayBatchResult{Claimed: 2, Delivered: 1, Failed: 1},
		batchErr:       errors.New("finalize failed"),
		cleanupBacklog: 4,
	}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("batch error must surface")
	}
	if stub.cleanupCalls.Load() != 1 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_cleanup_backlog_rows": 4,
	})
}

func TestRunOnce_CanceledParentSkipsCleanupBacklogRefresh(t *testing.T) {
	stub := &stubRelay{
		recoverErr:     fmt.Errorf("recover: %w", context.Canceled),
		cleanupBacklog: 9,
	}
	deps, reg := loopTestDeps(stub)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := runOnce(ctx, deps); err == nil {
		t.Fatal("canceled parent recovery must surface the error")
	}
	if stub.cleanupCalls.Load() != 0 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_cleanup_backlog_rows":                 0,
		"ibex_relay_cleanup_backlog_refresh_errors_total": 0,
	})
}

func TestRunOnce_CycleBudgetExhaustedStillRefreshesCleanupBacklog(t *testing.T) {
	stub := &stubRelay{recoverBlock: true, cleanupBacklog: 6}
	deps, reg := loopTestDeps(stub)
	deps.cfg.OperationTimeout = 20 * time.Millisecond
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("recover failure must surface")
	}
	if stub.batchCalls.Load() != 0 {
		t.Fatalf("batch calls: %d", stub.batchCalls.Load())
	}
	if stub.cleanupCalls.Load() != 1 {
		t.Fatalf("cleanup calls: %d", stub.cleanupCalls.Load())
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_recover_errors_total": 1,
		"ibex_relay_cleanup_backlog_rows": 6,
	})
}

func TestRunLoop_StopsWhenContextCanceled(t *testing.T) {
	stub := &stubRelay{}
	deps, _ := loopTestDeps(stub)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	runLoop(ctx, deps)
	if stub.batchCalls.Load() != 0 || stub.recoverCalls.Load() != 0 {
		t.Fatalf("canceled loop must not run cycles: batch=%d recover=%d", stub.batchCalls.Load(), stub.recoverCalls.Load())
	}
}

func TestRunLoop_ExitsAfterCancelDuringPoll(t *testing.T) {
	stub := &stubRelay{}
	deps, _ := loopTestDeps(stub)
	deps.cfg.PollInterval = time.Hour
	cancel, done := startRelayLoop(t, deps)
	waitFor(t, func() bool { return stub.batchCalls.Load() == 1 })
	stopRelayLoop(t, cancel, done)
}

// startRelayLoop runs runLoop in a goroutine and returns its cancel func and a
// channel closed when the loop returns.
func startRelayLoop(t *testing.T, deps loopDeps) (context.CancelFunc, <-chan struct{}) {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() {
		defer close(done)
		runLoop(ctx, deps)
	}()
	return cancel, done
}

func stopRelayLoop(t *testing.T, cancel context.CancelFunc, done <-chan struct{}) {
	t.Helper()
	cancel()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("loop did not stop after cancel")
	}
}

func metricSeriesCount(t *testing.T, reg *ibexmetrics.RelayRegistry, name string) int {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatal(err)
	}
	for _, mf := range mfs {
		if mf.GetName() == name {
			return len(mf.GetMetric())
		}
	}
	return 0
}

func metricValue(t *testing.T, reg *ibexmetrics.RelayRegistry, name string) float64 {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatal(err)
	}
	for _, mf := range mfs {
		if mf.GetName() != name {
			continue
		}
		metrics := mf.GetMetric()
		if len(metrics) != 1 {
			t.Fatalf("%s: got %d series want 1", name, len(metrics))
		}
		if c := metrics[0].GetCounter(); c != nil {
			return c.GetValue()
		}
		if g := metrics[0].GetGauge(); g != nil {
			return g.GetValue()
		}
		t.Fatalf("%s: unsupported metric type", name)
	}
	t.Fatalf("metric %s not found", name)
	return 0
}

func waitFor(t *testing.T, cond func() bool) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		if cond() {
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("condition not reached")
}

func TestRunOnce_PartialBatchRecordsCompletedWork(t *testing.T) {
	stub := &stubRelay{
		batchResult: evidenceoutbox.RelayBatchResult{
			Claimed: 2, Delivered: 1, Failed: 1, CleanupPending: 1,
		},
		batchErr: errors.New("finalize failed"),
	}
	deps, reg := loopTestDeps(stub)
	if err := runOnce(context.Background(), deps); err == nil {
		t.Fatal("batch error must surface")
	}
	assertMetrics(t, reg, map[string]float64{
		"ibex_relay_claimed_total":          2,
		"ibex_relay_delivered_total":        1,
		"ibex_relay_retried_total":          1,
		"ibex_relay_cleanup_failures_total": 1,
		"ibex_relay_recover_errors_total":   0,
	})
	if got := metricSeriesCount(t, reg, "ibex_relay_batches_total"); got != 1 {
		t.Fatalf("batch result series: %d", got)
	}
	if got := metricLabelValue(t, reg, metricLabelQuery{
		name: "ibex_relay_batches_total", labelName: "result",
		labelValue: ibexmetrics.RelayBatchError,
	}); got != 1 {
		t.Fatalf("batch error result: got %v want 1", got)
	}
}

type metricLabelQuery struct {
	name       string
	labelName  string
	labelValue string
}

func metricLabelValue(
	t *testing.T, reg *ibexmetrics.RelayRegistry, q metricLabelQuery,
) float64 {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatal(err)
	}
	value, found := findLabeledCounter(mfs, q)
	if !found {
		t.Fatalf("metric %s{%s=%s} not found", q.name, q.labelName, q.labelValue)
	}
	return value
}

func findLabeledCounter(mfs []*dto.MetricFamily, q metricLabelQuery) (float64, bool) {
	for _, mf := range mfs {
		if mf.GetName() == q.name {
			return firstLabeledCounter(mf.GetMetric(), q)
		}
	}
	return 0, false
}

func firstLabeledCounter(metrics []*dto.Metric, q metricLabelQuery) (float64, bool) {
	for _, metric := range metrics {
		if value, ok := labeledCounterValue(metric, q); ok {
			return value, true
		}
	}
	return 0, false
}

func labeledCounterValue(metric *dto.Metric, q metricLabelQuery) (float64, bool) {
	if !hasMetricLabel(metric, q.labelName, q.labelValue) {
		return 0, false
	}
	counter := metric.GetCounter()
	if counter == nil {
		return 0, false
	}
	return counter.GetValue(), true
}

func hasMetricLabel(metric *dto.Metric, name, value string) bool {
	for _, label := range metric.GetLabel() {
		if label.GetName() == name && label.GetValue() == value {
			return true
		}
	}
	return false
}

func TestWithJitter_WithinBounds(t *testing.T) {
	d := 10 * time.Second
	for i := 0; i < 200; i++ {
		got := withJitter(d)
		if got < d/2 || got >= d {
			t.Fatalf("withJitter(%s) = %s, want [%s, %s)", d, got, d/2, d)
		}
	}
	if got := withJitter(0); got != 0 {
		t.Fatalf("withJitter(0) = %s, want 0", got)
	}
	if got := withJitter(time.Nanosecond); got != time.Nanosecond {
		t.Fatalf("withJitter(ns) = %s, want 1ns", got)
	}
}

func TestDoubleBackoff(t *testing.T) {
	if got := doubleBackoff(time.Second); got != 2*time.Second {
		t.Fatalf("got %s", got)
	}
	if got := doubleBackoff(50 * time.Second); got != loopMaxBackoff {
		t.Fatalf("cap: got %s", got)
	}
	if got := doubleBackoff(0); got != loopMaxBackoff {
		t.Fatalf("zero: got %s", got)
	}
}

func TestRunLoop_BacksOffAfterFailureAndStopsOnCancel(t *testing.T) {
	stub := &stubRelay{batchErr: errors.New("claim failed")}
	deps, _ := loopTestDeps(stub)
	deps.cfg.ErrorBackoff = time.Millisecond
	deps.cfg.PollInterval = time.Millisecond
	cancel, done := startRelayLoop(t, deps)
	waitFor(t, func() bool { return stub.batchCalls.Load() >= 3 })
	stopRelayLoop(t, cancel, done)
}

type blockingRelay struct {
	started chan struct{}
	once    sync.Once
}

func (b *blockingRelay) RecoverInFlight(context.Context, time.Duration) (int64, error) {
	return 0, nil
}

func (b *blockingRelay) CleanupBacklog(context.Context) (int64, error) {
	return 0, nil
}

func (b *blockingRelay) ProcessBatch(ctx context.Context) (evidenceoutbox.RelayBatchResult, error) {
	// The loop can call ProcessBatch again if this call returns while the parent
	// context is still active, so close started at most once.
	b.once.Do(func() { close(b.started) })
	<-ctx.Done()
	return evidenceoutbox.RelayBatchResult{}, nil
}

func TestRunLoop_BreaksWhenCanceledDuringCycle(t *testing.T) {
	stub := &blockingRelay{started: make(chan struct{})}
	deps, _ := loopTestDeps(nil)
	deps.relay = stub
	cancel, done := startRelayLoop(t, deps)
	select {
	case <-stub.started:
	case <-time.After(5 * time.Second):
		t.Fatal("loop never started a batch")
	}
	stopRelayLoop(t, cancel, done)
}

func TestSleepUntil_NonPositiveWait(t *testing.T) {
	if !sleepUntil(context.Background(), 0) {
		t.Fatal("non-positive wait with live context must return true")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if sleepUntil(ctx, 0) {
		t.Fatal("non-positive wait with canceled context must return false")
	}
}

func TestDoubleBackoff_ClampsAtMax(t *testing.T) {
	if got := doubleBackoff(loopMaxBackoff); got != loopMaxBackoff {
		t.Fatalf("clamp: got %s want %s", got, loopMaxBackoff)
	}
}
