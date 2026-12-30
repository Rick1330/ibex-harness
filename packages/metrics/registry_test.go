package metrics

import (
	"database/sql"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	_ "github.com/lib/pq"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	dto "github.com/prometheus/client_model/go"
	"github.com/prometheus/common/expfmt"
)

func TestMetricsEndpoint_Format(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	seedProxySamples(reg)
	srv := httptest.NewServer(promhttp.HandlerFor(reg.Gatherer(), promhttp.HandlerOpts{}))
	defer srv.Close()

	resp, err := http.Get(srv.URL)
	if err != nil {
		t.Fatalf("get metrics: %v", err)
	}
	t.Cleanup(func() { _ = resp.Body.Close() })

	dec := expfmt.NewDecoder(resp.Body, expfmt.NewFormat(expfmt.TypeTextPlain))
	for {
		var mf dto.MetricFamily
		err := dec.Decode(&mf)
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatalf("parse metrics: %v", err)
		}
	}
}

func TestMetricsEndpoint_RequiredMetrics(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	seedProxySamples(reg)
	assertRequiredMetrics(t, reg.Gatherer(), ProxyRequiredMetricNames)
}

func TestAuthMetricsEndpoint_RequiredMetrics(t *testing.T) {
	t.Parallel()
	db, err := sql.Open("postgres", "postgres://localhost/unused?sslmode=disable")
	if err != nil {
		t.Fatalf("open db: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })

	reg := NewAuth(AuthConfig{ServiceName: "test-auth", DB: db})
	seedAuthSamples(reg)
	assertRequiredMetrics(t, reg.Gatherer(), AuthRequiredMetricNames)
}

func TestMetricLabels_NoHighCardinality(t *testing.T) {
	t.Parallel()
	proxyReg := NewProxy("test-proxy")
	authReg := NewAuth(AuthConfig{ServiceName: "test-auth"})
	relayReg := NewRelay("test-relay")

	assertNoForbiddenLabels(t, proxyReg.Gatherer())
	assertNoForbiddenLabels(t, authReg.Gatherer())
	assertNoForbiddenLabels(t, relayReg.Gatherer())
}

func TestHTTPMiddleware_RecordsRouteTemplate(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	mux := http.NewServeMux()
	mux.HandleFunc("/v1/health", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	})
	handler := HTTPMiddleware(reg)(mux)

	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodGet, "/v1/health", nil)
	handler.ServeHTTP(rec, req)

	names := gatherMetricNames(t, reg.Gatherer())
	if _, ok := names["ibex_proxy_requests_total"]; !ok {
		t.Fatal("missing ibex_proxy_requests_total")
	}
	body := scrapeMetrics(t, reg.Gatherer())
	if !containsRouteLabel(body, "/v1/health") {
		t.Fatalf("expected route=/v1/health in metrics, got:\n%s", body)
	}
}

func BenchmarkObserveHTTPRequest(b *testing.B) {
	reg := NewProxy("bench-proxy")
	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		reg.ObserveHTTPRequest(HTTPRequestObservation{
			Route: "/v1/test", Method: "GET", StatusCode: "200", Seconds: 0.001,
		})
	}
}

func BenchmarkObserveDBQuery(b *testing.B) {
	reg := NewAuth(AuthConfig{ServiceName: "bench-auth"})
	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		reg.ObserveDBQuery(DBQueryObservation{Operation: DBOpFindTokenByPrefix, Seconds: 0.001})
	}
}

func BenchmarkObserveValidateToken(b *testing.B) {
	reg := NewAuth(AuthConfig{ServiceName: "bench-auth"})
	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		reg.ObserveValidateToken(ValidateTokenObservation{Result: TokenResultOK, Seconds: 0.001})
	}
}

func BenchmarkIncRateLimit(b *testing.B) {
	reg := NewProxy("bench-proxy")
	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		reg.IncRateLimitAllowed()
	}
}

func seedProxySamples(reg *ProxyRegistry) {
	reg.ObserveHTTPRequest(HTTPRequestObservation{
		Route: "/health", Method: http.MethodGet, StatusCode: "200", Seconds: 0.001,
	})
	reg.IncRateLimitAllowed()
	reg.IncProviderRequest("openai", "2xx")
	reg.IncProviderRetry("openai")
	reg.ObserveProviderDurationSeconds("openai", 0.001)
	reg.ObserveAuthDurationSeconds(0.001)
	reg.ObserveStreamDuration(StreamObservation{Provider: "openai", Status: "ok", Seconds: 0.01})
	reg.IncStreamClientDisconnect()
	reg.IncStreamUpstreamDisconnect()
	reg.IncStreamBackpressure()
	reg.SetAsyncQueueDepth(1)
	reg.IncAsyncDropped()
	reg.IncAuthCacheHit("lru")
	reg.IncAuthCacheMiss("lru")
	reg.IncAuthCacheMiss("bloom")
	reg.SetAuthCacheLRUSize(1)
	reg.IncAuthCacheLRUEviction()
	reg.IncAuthCacheBloomFP()
	reg.IncRevocationInvalidate()
	reg.IncDirectiveCacheHit()
	reg.IncDirectiveCacheMiss()
	reg.IncDirectiveResolveError()
	reg.ObserveDirectiveResolveSeconds(0.001)
	reg.IncDirectiveInvalidate()
	reg.IncCacheHit("lru")
	reg.IncCacheMiss("lru")
	reg.IncDeny()
	reg.IncInvalidate()
	reg.SetLRUSize(1)
	reg.SetModelPolicyEnabled(true)
	reg.IncProviderFallback("provider_5xx")
	reg.IncSessionGetOrCreate("created")
	reg.ObserveSessionGetOrCreateSeconds(0.001)
	reg.IncSessionCheckpoint("ok")
	reg.IncSessionComplete("ok")
	reg.IncSessionSweeperMarked("abandoned")
	reg.IncSessionSweeperRun("ok")
	reg.IncSessionGetOrCreate("not-a-real-result")
	reg.IncSessionCheckpoint("also-invalid")
	reg.IncSessionComplete("nope")
	reg.IncSessionSweeperMarked("weird")
	reg.IncSessionSweeperRun("weird")
	reg.IncExtractionEnqueue("success", "ok")
	reg.IncExtractionEnqueue("failed", "http")
	reg.IncExtractionEnqueue("skipped", "empty_buffer")
	(*ProxyRegistry)(nil).IncExtractionEnqueue("success", "ok")
	reg.IncClickHouseFlush("ok")
	reg.IncClickHouseFlush("error")
	reg.AddClickHouseFlushRows(1)
	reg.AddClickHouseDroppedRows(1)
	reg.ObserveClickHouseFlushSeconds(0.001)
	reg.IncIdempotency(IdempotencyMiss)
	reg.IncIdempotency(IdempotencyHit)
	reg.IncIdempotency("not-a-real-result")
	reg.ObserveIdempotencyDurationSeconds(0.001)
	reg.ObserveNonStreamingProxyOverhead(false, 0.012)
	reg.ObserveNonStreamingProxyOverhead(true, 0.018)
	reg.ObserveContextAssembleSeconds(0.008)
	(*ProxyRegistry)(nil).ObserveNonStreamingProxyOverhead(false, 0.001)
	(*ProxyRegistry)(nil).ObserveContextAssembleSeconds(0.001)
}

func TestUnit_BoundSessionResult(t *testing.T) {
	t.Parallel()
	if got := boundSessionResult("created", sessionGetOrCreateResults); got != "created" {
		t.Fatalf("got %q", got)
	}
	if got := boundSessionResult("weird", sessionGetOrCreateResults); got != "error" {
		t.Fatalf("fallback got %q", got)
	}
}

func TestUnit_BoundIdempotencyResult(t *testing.T) {
	t.Parallel()
	cases := []struct {
		in   string
		want string
	}{
		{in: IdempotencyHit, want: IdempotencyHit},
		{in: IdempotencyMiss, want: IdempotencyMiss},
		{in: IdempotencyConflict, want: IdempotencyConflict},
		{in: IdempotencyInProgress, want: IdempotencyInProgress},
		{in: IdempotencyRedisError, want: IdempotencyRedisError},
		{in: IdempotencySkipped, want: IdempotencySkipped},
		{in: IdempotencyTerminalFailure, want: IdempotencyTerminalFailure},
		{in: "not-a-real-result", want: IdempotencyRedisError},
	}
	for _, tc := range cases {
		if got := boundIdempotencyResult(tc.in); got != tc.want {
			t.Fatalf("boundIdempotencyResult(%q)=%q want %q", tc.in, got, tc.want)
		}
	}
}

func TestProxyRegistry_AsyncBackpressureMetricsRegistered(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	reg.SetAsyncQueueDepth(2)
	reg.IncAsyncDropped()
	names := gatherMetricNames(t, reg.Gatherer())
	for _, name := range []string{
		"ibex_proxy_async_queue_depth",
		"ibex_proxy_async_dropped_total",
	} {
		if _, ok := names[name]; !ok {
			t.Fatalf("missing required metric %q", name)
		}
	}
}

func TestProxyRegistry_ContextAssembleFallbackRegistered(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	reg.IncContextAssembleFallback("DeadlineExceeded")
	reg.IncContextAssembleFallback("")
	names := gatherMetricNames(t, reg.Gatherer())
	if _, ok := names["ibex_proxy_context_assemble_fallback_total"]; !ok {
		t.Fatal("missing ibex_proxy_context_assemble_fallback_total")
	}
	var nilReg *ProxyRegistry
	nilReg.IncContextAssembleFallback("Unavailable")
}

func TestProxyRegistry_AuthAndProviderDurationRegistered(t *testing.T) {
	t.Parallel()

	reg := NewProxy("test-proxy")

	reg.ObserveAuthDurationSeconds(0.001)
	reg.ObserveProviderDurationSeconds("mock", 0.002)

	names := gatherMetricNames(t, reg.Gatherer())
	for _, name := range []string{
		"ibex_proxy_auth_duration_seconds",
		"ibex_proxy_provider_duration_seconds",
	} {
		if _, ok := names[name]; !ok {
			t.Fatalf("missing required metric %q", name)
		}
	}
}

func TestProxyRegistry_ObserveDurationNilSafe(t *testing.T) {
	t.Parallel()

	var nilReg *ProxyRegistry
	empty := &ProxyRegistry{}

	nilReg.ObserveAuthDurationSeconds(0.001)
	nilReg.ObserveProviderDurationSeconds("mock", 0.001)
	empty.ObserveAuthDurationSeconds(0.001)
	empty.ObserveProviderDurationSeconds("mock", 0.001)
}

func TestProxyRegistry_AuthCacheSeriesMaterializedUnseeded(t *testing.T) {
	t.Parallel()
	reg := NewProxy("test-proxy")
	body := scrapeMetrics(t, reg.Gatherer())
	for _, want := range []string{
		`ibex_proxy_auth_cache_hits_total{tier="lru"}`,
		`ibex_proxy_auth_cache_misses_total{tier="lru"}`,
		`ibex_proxy_auth_cache_misses_total{tier="bloom"}`,
	} {
		if !strings.Contains(body, want) {
			t.Fatalf("missing series %q in:\n%s", want, body)
		}
	}
}

func seedAuthSamples(reg *AuthRegistry) {
	reg.ObserveValidateToken(ValidateTokenObservation{Result: TokenResultOK, Seconds: 0.001})
	reg.ObserveValidateAgent(ValidateAgentObservation{Result: AgentResultOK, Seconds: 0.001})
	reg.IncGRPCRequest(GRPCRequestLabels{Method: "ValidateToken", Status: "OK"})
	reg.ObserveDBQuery(DBQueryObservation{Operation: DBOpFindTokenByPrefix, Seconds: 0.001})
	reg.ObserveHTTPRequest(HTTPRequestObservation{
		Route: "/health", Method: http.MethodGet, StatusCode: "200", Seconds: 0.001,
	})
	reg.IncRevocationPublish(RevocationPublishOK)
	reg.IncRevocationPublish(RevocationPublishError)
	reg.IncRevocationPublish("unexpected-label") // normalized to error
}

func TestNopQueryObserver_ObserveDBQuery(t *testing.T) {
	t.Parallel()
	var obs NopQueryObserver
	obs.ObserveDBQuery(DBQueryObservation{Operation: DBOpFindTokenByPrefix, Seconds: 0.01})
}

func assertRequiredMetrics(t *testing.T, gatherer prometheus.Gatherer, required []string) {
	t.Helper()
	names := gatherMetricNames(t, gatherer)
	for _, name := range required {
		if _, ok := names[name]; !ok {
			t.Fatalf("missing required metric %q", name)
		}
	}
}

func gatherMetricNames(t *testing.T, gatherer prometheus.Gatherer) map[string]struct{} {
	t.Helper()
	mfs, err := gatherer.Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}
	names := make(map[string]struct{}, len(mfs))
	for _, mf := range mfs {
		names[mf.GetName()] = struct{}{}
	}
	return names
}

func scrapeMetrics(t *testing.T, gatherer prometheus.Gatherer) string {
	t.Helper()
	rec := httptest.NewRecorder()
	Handler(gatherer).ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/metrics", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("metrics status: got %d", rec.Code)
	}
	body, err := io.ReadAll(rec.Body)
	if err != nil {
		t.Fatalf("read body: %v", err)
	}
	return string(body)
}

func containsRouteLabel(body, route string) bool {
	return strings.Contains(body, `route="`+route+`"`)
}

func assertNoForbiddenLabels(t *testing.T, gatherer prometheus.Gatherer) {
	t.Helper()
	mfs, err := gatherer.Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}
	forbidden := make(map[string]struct{}, len(ForbiddenLabelNames))
	for _, name := range ForbiddenLabelNames {
		forbidden[name] = struct{}{}
	}
	for _, mf := range mfs {
		for _, m := range mf.GetMetric() {
			checkMetricLabels(t, mf.GetName(), m, forbidden)
		}
	}
}

func checkMetricLabels(t *testing.T, metricName string, m *dto.Metric, forbidden map[string]struct{}) {
	t.Helper()
	for _, lp := range m.GetLabel() {
		if _, bad := forbidden[lp.GetName()]; bad {
			t.Fatalf("metric %q uses forbidden label %q", metricName, lp.GetName())
		}
	}
}
