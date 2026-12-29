package metrics

import (
	"testing"

	dto "github.com/prometheus/client_model/go"
)

func TestRelayMetricsEndpoint_RequiredMetrics(t *testing.T) {
	t.Parallel()
	reg := NewRelay("test-relay")
	seedRelaySamples(reg)
	assertRequiredMetrics(t, reg.Gatherer(), RelayRequiredMetricNames)
}

func TestRelayMetrics_FreshNewCountersAreZero(t *testing.T) {
	t.Parallel()
	reg := NewRelay("test-relay")
	families := gatherFamilies(t, reg.Gatherer())
	for _, name := range []string{
		"ibex_relay_cleanup_failures_total",
		"ibex_relay_recover_errors_total",
		"ibex_relay_cleanup_backlog_refresh_errors_total",
	} {
		requireCounterValue(t, families, name, 0)
	}
}

func TestRelayMetrics_FreshCleanupBacklogGaugeIsZero(t *testing.T) {
	t.Parallel()
	reg := NewRelay("test-relay")
	families := gatherFamilies(t, reg.Gatherer())
	requireGaugeValue(t, families, "ibex_relay_cleanup_backlog_rows", 0)
}

func TestRelayMetrics_CleanupBacklogSetters(t *testing.T) {
	t.Parallel()
	reg := NewRelay("test-relay")
	reg.CleanupBacklogGauge().Set(3)
	requireGaugeValue(t, gatherFamilies(t, reg.Gatherer()), "ibex_relay_cleanup_backlog_rows", 3)
	reg.CleanupBacklogGauge().Set(0)
	requireGaugeValue(t, gatherFamilies(t, reg.Gatherer()), "ibex_relay_cleanup_backlog_rows", 0)
	reg.IncCleanupBacklogRefreshErrors()
	requireCounterValue(t, gatherFamilies(t, reg.Gatherer()),
		"ibex_relay_cleanup_backlog_refresh_errors_total", 1)
}

func requireGaugeValue(t *testing.T, families map[string]*dto.MetricFamily, name string, want float64) {
	t.Helper()
	mf := families[name]
	if mf == nil {
		t.Fatalf("missing %s family", name)
	}
	if mf.GetType() != dto.MetricType_GAUGE {
		t.Fatalf("%s type=%v want GAUGE", name, mf.GetType())
	}
	samples := mf.GetMetric()
	if len(samples) != 1 {
		t.Fatalf("%s samples=%d want 1", name, len(samples))
	}
	if got := samples[0].GetGauge().GetValue(); got != want {
		t.Fatalf("%s = %v, want %v", name, got, want)
	}
}

func requireCounterValue(t *testing.T, families map[string]*dto.MetricFamily, name string, want float64) {
	t.Helper()
	mf := families[name]
	if mf == nil {
		t.Fatalf("missing %s family", name)
	}
	if mf.GetType() != dto.MetricType_COUNTER {
		t.Fatalf("%s type=%v want COUNTER", name, mf.GetType())
	}
	samples := mf.GetMetric()
	if len(samples) != 1 {
		t.Fatalf("%s samples=%d want 1", name, len(samples))
	}
	if got := samples[0].GetCounter().GetValue(); got != want {
		t.Fatalf("%s = %v, want %v", name, got, want)
	}
}

func TestUnit_BoundRelayLabel(t *testing.T) {
	t.Parallel()
	if got := boundRelayLabel(RelayBatchOK, relayBatchResults); got != RelayBatchOK {
		t.Fatalf("got %q", got)
	}
	if got := boundRelayLabel("weird", relayBatchResults); got != RelayBatchError {
		t.Fatalf("fallback got %q", got)
	}
	if got := boundRelayLabel(RelayDeliveryError, relayDeliveryResults); got != RelayDeliveryError {
		t.Fatalf("got %q", got)
	}
	if got := boundRelayLabel("weird", relayDeliveryResults); got != RelayDeliveryError {
		t.Fatalf("fallback got %q", got)
	}
	if got := boundRelayLabel(RelayFenceStale, relayFenceOutcomes); got != RelayFenceStale {
		t.Fatalf("got %q", got)
	}
	if got := boundRelayLabel("weird", relayFenceOutcomes); got != RelayFenceError {
		t.Fatalf("fallback got %q", got)
	}
}

func seedRelaySamples(reg *RelayRegistry) {
	reg.ObserveBatch(RelayBatchOK, 0.001)
	reg.ObserveBatch(RelayBatchError, 0.002)
	reg.ObserveBatch("not-a-real-result", 0.001)
	reg.AddClaimed(1)
	reg.AddClaimed(0)
	reg.AddDelivered(1)
	reg.AddRetried(1)
	reg.AddDeadLettered(1)
	reg.AddRecovered(1)
	reg.IncCleanupFailure()
	reg.IncRecoverErrors()
	reg.CleanupBacklogGauge().Set(7)
	reg.IncCleanupBacklogRefreshErrors()
	reg.ObserveDelivery(RelayDeliveryOK, 0.001)
	reg.ObserveDelivery(RelayDeliveryError, 0.001)
	reg.ObserveDelivery("weird", 0.001)
	reg.ObserveFenceCheck(RelayFenceAlive, 0.001)
	reg.ObserveFenceCheck(RelayFenceTombstoned, 0.001)
	reg.ObserveFenceCheck(RelayFenceStale, 0.001)
	reg.ObserveFenceCheck(RelayFenceNotFound, 0.001)
	reg.ObserveFenceCheck(RelayFenceError, 0.001)
	reg.ObserveFenceCheck("weird", 0.001)
}
