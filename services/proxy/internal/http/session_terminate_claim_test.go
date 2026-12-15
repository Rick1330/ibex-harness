package http

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionbuffer"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionenqueue"
	"github.com/google/uuid"
	dto "github.com/prometheus/client_model/go"
)

const (
	claimTestBearer    = "worker-bearer-token-value"
	claimTestClientKey = "worker-claim-key-new-value"
	claimTestServerKey = "worker-claim-key-rotated-value"
)

type workerSeen struct {
	auth  string
	claim string
}

func claimValidUnder(claim string, key []byte) bool {
	parts := strings.Split(claim, ":")
	if len(parts) != 7 {
		return false
	}
	mac := hmac.New(sha256.New, key)
	_, _ = mac.Write([]byte(strings.Join(parts[:6], ":")))
	return hmac.Equal([]byte(parts[6]), []byte(hex.EncodeToString(mac.Sum(nil))))
}

func waitWorkerSeen(t *testing.T, seen <-chan workerSeen) workerSeen {
	t.Helper()
	select {
	case got := <-seen:
		return got
	case <-time.After(2 * time.Second):
		t.Fatal("worker did not receive the enqueue request")
		return workerSeen{}
	}
}

func gatherProxyMetricFamilies(t *testing.T, reg *metrics.ProxyRegistry) []*dto.MetricFamily {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}
	return mfs
}

func findEnqueueMetricFamily(families []*dto.MetricFamily) *dto.MetricFamily {
	for _, mf := range families {
		if mf.GetName() == "ibex_proxy_extraction_enqueue_total" {
			return mf
		}
	}
	return nil
}

func requireEnqueueMetricFamily(t *testing.T, reg *metrics.ProxyRegistry) *dto.MetricFamily {
	t.Helper()
	family := findEnqueueMetricFamily(gatherProxyMetricFamilies(t, reg))
	if family == nil {
		t.Fatal("ibex_proxy_extraction_enqueue_total metric missing")
	}
	return family
}

func metricLabels(m *dto.Metric) map[string]string {
	labels := make(map[string]string, len(m.GetLabel()))
	for _, lp := range m.GetLabel() {
		labels[lp.GetName()] = lp.GetValue()
	}
	return labels
}

func isFailedHTTPEnqueueMetric(m *dto.Metric) bool {
	labels := metricLabels(m)
	return labels["result"] == "failed" && labels["reason"] == "http"
}

func failedHTTPEnqueueCount(t *testing.T, reg *metrics.ProxyRegistry) float64 {
	t.Helper()
	family := requireEnqueueMetricFamily(t, reg)
	for _, m := range family.GetMetric() {
		if isFailedHTTPEnqueueMetric(m) {
			return m.GetCounter().GetValue()
		}
	}
	return 0
}

// TestUnit_SessionTerminate_RejectedClaimRetainsBufferAndCountsFailure drives
// the rotated-key case end to end: the proxy signs with its active claim key,
// a worker still holding a different active key rejects the claim with 403
// claim_invalid, and the terminate path fails open, retains the buffered turn,
// and records result=failed reason=http.
func TestUnit_SessionTerminate_RejectedClaimRetainsBufferAndCountsFailure(t *testing.T) {
	t.Parallel()
	org, agent, sid := uuid.New(), uuid.New(), uuid.New()
	const ext = "ext-claim-rejected"
	store := &terminateStoreFake{result: session.CompleteOK, sessionID: sid}
	buf, _ := terminateBufferAndEnqueue(t, org, agent, ext)
	seen := make(chan workerSeen, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		auth := r.Header.Get("Authorization")
		claim := r.Header.Get(extractionenqueue.ClaimHeader)
		seen <- workerSeen{auth: auth, claim: claim}
		if auth != "Bearer "+claimTestBearer {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		if !claimValidUnder(claim, []byte(claimTestServerKey)) {
			w.WriteHeader(http.StatusForbidden)
			_, _ = w.Write([]byte(`{"error":"claim_invalid"}`))
			return
		}
		w.WriteHeader(http.StatusAccepted)
	}))
	t.Cleanup(srv.Close)
	reg := metrics.NewProxy("proxy-test-claim-reject")
	h := sessionTerminateHandler{
		store: store, buffer: buf,
		enqueue: extractionenqueue.New(extractionenqueue.Config{
			BaseURL: srv.URL, Token: claimTestBearer, ClaimKey: claimTestClientKey,
		}),
		log: logger.Discard("t"), metrics: reg,
		enqueueFlight: newTerminateEnqueueFlight(),
	}
	serveTerminateOnce(t, serveOnceArgs{h: &h, org: org, agent: agent, ext: ext})
	got := waitWorkerSeen(t, seen)
	if got.auth != "Bearer "+claimTestBearer {
		t.Fatalf("Authorization=%q want Bearer %s", got.auth, claimTestBearer)
	}
	if !claimValidUnder(got.claim, []byte(claimTestClientKey)) {
		t.Fatal("claim MAC is not signed with ClaimKey")
	}
	if claimValidUnder(got.claim, []byte(claimTestBearer)) {
		t.Fatal("claim MAC must not be signed with bearer Token")
	}
	if claimValidUnder(got.claim, []byte(claimTestServerKey)) {
		t.Fatal("claim unexpectedly valid under the server's rotated key")
	}
	assertBufferTurnCount(t, bufferCountArgs{
		buf:  buf,
		key:  extractionbuffer.LookupKey{OrgID: org, AgentID: agent, ExternalID: ext},
		want: 1,
	})
	if got := failedHTTPEnqueueCount(t, reg); got != 1 {
		t.Fatalf("enqueue failed/http metric=%v want 1", got)
	}
}
