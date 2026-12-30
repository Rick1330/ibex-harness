package http

import (
	"bytes"
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
	dto "github.com/prometheus/client_model/go"
)

type bridgeLedger struct {
	finalized    int
	finalStatus  int
	finalBody    []byte
	finalizeErr  error
	released     int
	heartbeats   int
	lastClaimTok idempotency.ClaimToken
}

func (l *bridgeLedger) Claim(context.Context, idempotency.Principal, string, string) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{}, nil
}

func (l *bridgeLedger) ClaimWithOperation(context.Context, idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{}, nil
}

func (l *bridgeLedger) Finalize(_ context.Context, token idempotency.ClaimToken, status int, body []byte) error {
	l.finalized++
	l.lastClaimTok = token
	l.finalStatus = status
	l.finalBody = append([]byte(nil), body...)
	return l.finalizeErr
}

func (l *bridgeLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.released++
	return nil
}

func (l *bridgeLedger) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	l.heartbeats++
	return true, nil
}

type bridgeStore struct {
	committed  int
	released   int
	lastToken  idempotency.Token
	lastRecord idempotency.Record
	commitErr  error
}

func (s *bridgeStore) Claim(context.Context, idempotency.Token, idempotency.Fingerprint) (idempotency.Outcome, error) {
	return idempotency.Outcome{}, nil
}

func (s *bridgeStore) Commit(_ context.Context, token idempotency.Token, rec idempotency.Record) error {
	s.committed++
	s.lastToken = token
	s.lastRecord = rec
	return s.commitErr
}

func (s *bridgeStore) Release(context.Context, idempotency.Token, idempotency.Fingerprint) error {
	s.released++
	return nil
}

func TestUnit_FinishIdempotencyCommitted_LedgerFinalizesDeterministic503(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte(`{"error":"unavailable"}`))
	if ledger.finalized != 1 {
		t.Fatalf("finalized=%d token=%+v", ledger.finalized, ledger.lastClaimTok)
	}
	if ledger.lastClaimTok != claimToken {
		t.Fatalf("finalized=%d token=%+v", ledger.finalized, ledger.lastClaimTok)
	}
	if ledger.finalStatus != http.StatusServiceUnavailable {
		t.Fatalf("finalized status=%d body=%s", ledger.finalStatus, ledger.finalBody)
	}
	if string(ledger.finalBody) != `{"error":"unavailable"}` {
		t.Fatalf("finalized status=%d body=%s", ledger.finalStatus, ledger.finalBody)
	}
	if ledger.released != 0 {
		t.Fatalf("released=%d want 0", ledger.released)
	}
	if claim.Heartbeat != nil {
		t.Fatal("heartbeat was not stopped")
	}
}

func TestUnit_FinishIdempotencyCommitted_LedgerFinalizeFailureKeepsClaimBlocked(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{finalizeErr: errors.New("ledger down")}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte(`{"error":"unavailable"}`))
	if ledger.finalized != 1 {
		t.Fatalf("finalized=%d want 1", ledger.finalized)
	}
	if ledger.released != 0 {
		t.Fatalf("released=%d want 0 on finalize failure", ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; pending claim would expire and allow re-billing")
	}
}

func TestUnit_FinishIdempotencyCommitted_OversizeBodyKeepsClaimBlocked(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	body := make([]byte, validation.MaxProviderResponseBytes+1)
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, body)
	if ledger.finalized != 0 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 0/0", ledger.finalized, ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; oversize committed response must leave claim blocked")
	}
}

func TestUnit_FinishIdempotencyCommitted_StoreCommitsDeterministic503(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	orgID, fp := uuid.New(), idempotency.Fingerprint("fp")
	claim := &idempotencyClaim{OrgID: orgID, Key: "k", FP: fp}
	body := []byte(`{"error":"unavailable"}`)
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, body)
	if store.committed != 1 {
		t.Fatalf("committed=%d released=%d want 1/0", store.committed, store.released)
	}
	if store.released != 0 {
		t.Fatalf("committed=%d released=%d want 1/0", store.committed, store.released)
	}
	if store.lastToken != (idempotency.Token{OrgID: orgID, Key: "k"}) {
		t.Fatalf("token=%+v", store.lastToken)
	}
	if store.lastRecord.Fingerprint != fp {
		t.Fatalf("record=%+v", store.lastRecord)
	}
	if store.lastRecord.Status != http.StatusServiceUnavailable {
		t.Fatalf("record=%+v", store.lastRecord)
	}
	if string(store.lastRecord.Body) != string(body) {
		t.Fatalf("record=%+v", store.lastRecord)
	}
}

func TestUnit_FinishIdempotencyCommitted_CommitFailureDoesNotRelease(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{commitErr: context.DeadlineExceeded}
	h := chatCompletionHandler{idempotencyStore: store}
	claim := &idempotencyClaim{OrgID: uuid.New(), Key: "k", FP: "fp"}
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte("{}"))
	if store.committed != 1 {
		t.Fatalf("committed=%d want 1", store.committed)
	}
	if store.released != 0 {
		t.Fatalf("released=%d want 0 on commit failure", store.released)
	}
}

func TestUnit_FinishIdempotencyCertifiedWrappersMarkCommittedBodies(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	claim := &idempotencyClaim{OrgID: uuid.New(), Key: "k", FP: "fp"}
	for _, tc := range []struct {
		name   string
		status int
		body   []byte
		finish func(*idempotencyClaim, int, []byte)
	}{
		{
			name: "durable 200", status: http.StatusOK, body: []byte(`{"ok":true}`),
			finish: h.finishIdempotencyCertified,
		},
		{
			name: "committed 503", status: http.StatusServiceUnavailable, body: []byte(`{"error":"unavailable"}`),
			finish: h.finishIdempotencyCertifiedCommitted,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			tc.finish(claim, tc.status, tc.body)
			stripped, certified := stripEvidenceCertified(store.lastRecord.Body)
			if !certified {
				t.Fatalf("stored body missing certified marker: %q", store.lastRecord.Body)
			}
			if string(stripped) != string(tc.body) {
				t.Fatalf("stripped body=%q want %q", stripped, tc.body)
			}
		})
	}
}

func assertCertifiedRoundTrip(t *testing.T, body []byte) {
	t.Helper()
	marked := markEvidenceCertified(body)
	if len(marked) != len(evidenceCertifiedReplayPrefix)+len(body) {
		t.Fatalf("marked len=%d want %d", len(marked), len(evidenceCertifiedReplayPrefix)+len(body))
	}
	if !bytes.HasPrefix(marked, evidenceCertifiedReplayPrefix) {
		t.Fatal("marked body missing evidence-certified prefix")
	}
	if !bytes.Equal(marked[len(evidenceCertifiedReplayPrefix):], body) {
		t.Fatal("marked body does not equal prefix + body")
	}
	stripped, certified := stripEvidenceCertified(marked)
	if !certified {
		t.Fatal("stripEvidenceCertified did not detect certified marker")
	}
	if !bytes.Equal(stripped, body) {
		t.Fatal("stripped body does not equal original body")
	}
}

func TestUnit_MarkEvidenceCertified_PreservesPrefixAndBody(t *testing.T) {
	t.Parallel()
	t.Run("empty body", func(t *testing.T) {
		t.Parallel()
		assertCertifiedRoundTrip(t, []byte{})
	})
	t.Run("body up to response limit", func(t *testing.T) {
		t.Parallel()
		body := bytes.Repeat([]byte{0xAB}, validation.MaxProviderResponseBytes)
		assertCertifiedRoundTrip(t, body)
	})
}

func TestUnit_StripEvidenceCertified_UnmarkedBody(t *testing.T) {
	t.Parallel()
	body := []byte("plain response")
	stripped, certified := stripEvidenceCertified(body)
	if certified {
		t.Fatal("uncertified body reported as certified")
	}
	if !bytes.Equal(stripped, body) {
		t.Fatalf("stripped body=%q want %q", stripped, body)
	}
}

func TestUnit_FinishIdempotencyCommitted_NilClaimIsNoOp(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	h.finishIdempotencyCommitted(nil, http.StatusServiceUnavailable, []byte("{}"))
	if store.committed != 0 {
		t.Fatalf("committed=%d released=%d want 0/0", store.committed, store.released)
	}
	if store.released != 0 {
		t.Fatalf("committed=%d released=%d want 0/0", store.committed, store.released)
	}
}

func TestUnit_IsSuccessfulStatus_Bounds(t *testing.T) {
	t.Parallel()
	for _, tc := range []struct {
		status int
		want   bool
	}{
		{status: 199, want: false},
		{status: 200, want: true},
		{status: 299, want: true},
		{status: 300, want: false},
	} {
		if got := isSuccessfulStatus(tc.status); got != tc.want {
			t.Errorf("isSuccessfulStatus(%d)=%v want %v", tc.status, got, tc.want)
		}
	}
}

func TestUnit_FinalizeCommittedLedger_RequiresBothLedgerHandles(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claimWithoutLedger := &idempotencyClaim{OrgID: uuid.New(), Key: "k"}
	withHandlerLedger := chatCompletionHandler{terminationLedger: ledger}
	if withHandlerLedger.finalizeCommittedLedger(committedIdempotencyInput{
		id: withHandlerLedger.idemp(), claim: claimWithoutLedger,
	}) {
		t.Fatal("finalizeCommittedLedger accepted a claim without a ledger token")
	}
	withClaimLedger := &idempotencyClaim{OrgID: uuid.New(), Key: "k", Ledger: &claimToken}
	emptyHandler := chatCompletionHandler{}
	if emptyHandler.finalizeCommittedLedger(committedIdempotencyInput{
		id: emptyHandler.idemp(), claim: withClaimLedger,
	}) {
		t.Fatal("finalizeCommittedLedger accepted a handler without a ledger")
	}
	if ledger.finalized != 0 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 0/0", ledger.finalized, ledger.released)
	}
}

func TestUnit_FinishIdempotencyCommitted_NoLedgerNoStoreKeepsClaimBlocked(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1",
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	emptyHandler := chatCompletionHandler{}
	emptyHandler.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte("{}"))
	if ledger.finalized != 0 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 0/0", ledger.finalized, ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; uncommitted claim must stay blocked")
	}
}

func TestUnit_FinishIdempotencyCommitted_OversizeBodyLogsWarning(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	var buf bytes.Buffer
	log, err := logger.New(logger.Config{Service: "idempotency-bridge-test", Writer: &buf})
	if err != nil {
		t.Fatal(err)
	}
	h := chatCompletionHandler{terminationLedger: ledger, log: log}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-x", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, make([]byte, validation.MaxProviderResponseBytes+1))
	if !strings.Contains(buf.String(), "idempotency commit skipped") {
		t.Fatalf("log output=%q want oversize commit warning", buf.String())
	}
	if ledger.finalized != 0 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 0/0", ledger.finalized, ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; oversize committed response must leave claim blocked")
	}
}

func TestUnit_FinishIdempotencyCommitted_FinalizeFailureLogsAndCountsMetric(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{finalizeErr: errors.New("ledger down")}
	reg := metrics.NewProxy("idempotency-bridge-finalize-failure-test")
	h := chatCompletionHandler{terminationLedger: ledger, log: logger.Discard("idempotency-bridge-test"), metrics: reg}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte("{}"))
	if ledger.finalized != 1 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 1/0", ledger.finalized, ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; finalize failure must keep claim blocked")
	}
	assertIdempotencyRedisErrorMetric(t, reg)
}

func assertIdempotencyRedisErrorMetric(t *testing.T, reg *metrics.ProxyRegistry) {
	t.Helper()
	families, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatalf("gather metrics: %v", err)
	}
	if !idempotencyMetricIncremented(families, metrics.IdempotencyRedisError) {
		t.Fatalf("idempotency metric %q was not incremented", metrics.IdempotencyRedisError)
	}
}

func idempotencyMetricIncremented(families []*dto.MetricFamily, result string) bool {
	for _, family := range families {
		if family.GetName() != "ibex_proxy_idempotency_total" {
			continue
		}
		if metricFamilyHasResult(family, result) {
			return true
		}
	}
	return false
}

func metricFamilyHasResult(family *dto.MetricFamily, result string) bool {
	for _, metric := range family.GetMetric() {
		if metricHasLabel(metric, "result", result) && metric.GetCounter().GetValue() >= 1 {
			return true
		}
	}
	return false
}

func metricHasLabel(metric *dto.Metric, name, value string) bool {
	for _, label := range metric.GetLabel() {
		if label.GetName() == name {
			return label.GetValue() == value
		}
	}
	return false
}
