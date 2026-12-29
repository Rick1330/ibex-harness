package bootstrap

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
)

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
