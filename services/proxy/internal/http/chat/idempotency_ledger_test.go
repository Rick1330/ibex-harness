package chat

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
	dto "github.com/prometheus/client_model/go"
)

type chatLedgerFake struct {
	outcome    idempotency.ClaimOutcome
	claimErr   error
	finalErr   error
	releaseErr error
	released   bool
	principal  idempotency.Principal
	key        string
	hash       string
	operation  string
	finalized  bool
}

func (f *chatLedgerFake) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return f.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (f *chatLedgerFake) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	f.principal, f.key, f.hash, f.operation = request.Principal, request.Key, request.RequestHash, request.Operation
	if f.claimErr != nil {
		return idempotency.ClaimOutcome{}, f.claimErr
	}
	return f.outcome, nil
}

func (f *chatLedgerFake) Finalize(_ context.Context, _ idempotency.ClaimToken, _ int, _ []byte) error {
	f.finalized = true
	return f.finalErr
}

func (f *chatLedgerFake) Release(_ context.Context, _ idempotency.ClaimToken) error {
	f.released = true
	return f.releaseErr
}

func (f *chatLedgerFake) Heartbeat(_ context.Context, _ idempotency.ClaimToken) (bool, error) {
	return true, nil
}

type tenantChatLedgerFake struct {
	finalizedOrg uuid.UUID
	operation    string
}

func (f *tenantChatLedgerFake) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return f.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (f *tenantChatLedgerFake) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	f.operation = request.Operation
	if f.finalizedOrg == request.Principal.OrgID {
		return idempotency.ClaimOutcome{Kind: idempotency.ClaimReplay, Status: http.StatusOK, Response: []byte(`{"org":"a"}`)}, nil
	}
	return idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{
		ID: uuid.New(), Principal: request.Principal, Key: request.Key, RequestHash: request.RequestHash, Version: 1,
	}}, nil
}

func (f *tenantChatLedgerFake) Finalize(_ context.Context, claim idempotency.ClaimToken, _ int, _ []byte) error {
	f.finalizedOrg = claim.Principal.OrgID
	return nil
}

func (f *tenantChatLedgerFake) Release(context.Context, idempotency.ClaimToken) error { return nil }

func (f *tenantChatLedgerFake) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	return true, nil
}

func durableChatID(t *testing.T, ledger idempotency.Ledger) Idempotency {
	t.Helper()
	return Idempotency{
		Ledger: ledger, Metrics: metrics.NewProxy("chat-ledger-test"),
		Log: logger.Discard("chat-ledger-test"), Timeout: time.Second,
	}
}

func durableChatRequest(org, agent uuid.UUID, key string) (*http.Request, *llm.ChatCompletionRequest) {
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil)
	req.Header.Set(idempotencyHeader, key)
	req = req.WithContext(auth.WithContext(req.Context(), &auth.ValidateResult{OrgID: org, AgentID: agent}))
	return req, &llm.ChatCompletionRequest{Model: "gpt-test", Messages: []llm.Message{{Role: "user", Content: "hello"}}}
}

type recordingIDStore struct {
	released  bool
	committed bool
}

func (s *recordingIDStore) Claim(context.Context, idempotency.Token, idempotency.Fingerprint) (idempotency.Outcome, error) {
	return idempotency.Outcome{}, nil
}

func (s *recordingIDStore) Commit(context.Context, idempotency.Token, idempotency.Record) error {
	s.committed = true
	return nil
}

func (s *recordingIDStore) Release(context.Context, idempotency.Token, idempotency.Fingerprint) error {
	s.released = true
	return nil
}

func TestAbandonLedgerPathReleasesWithoutFinalize(t *testing.T) {
	fake := &chatLedgerFake{}
	id := durableChatID(t, fake)
	claim := &Claim{OrgID: uuid.New(), Key: "abandon-key", Ledger: &idempotency.ClaimToken{ID: uuid.New(), Version: 1}}
	id.Abandon(claim)
	if !fake.released || fake.finalized {
		t.Fatalf("released=%v finalized=%v", fake.released, fake.finalized)
	}
}

func TestAbandonNilClaimIsNoop(t *testing.T) {
	id := durableChatID(t, &chatLedgerFake{})
	id.Abandon(nil)
}

func TestAbandonPrefersStoreWhenClaimHasNoLedgerToken(t *testing.T) {
	ledger := &chatLedgerFake{}
	store := &recordingIDStore{}
	id := Idempotency{
		Ledger: ledger, Store: store,
		Metrics: metrics.NewProxy("chat-abandon-test"), Log: logger.Discard("chat-abandon-test"),
		Timeout: time.Second,
	}
	claim := &Claim{OrgID: uuid.New(), Key: "abandon-key", FP: idempotency.Fingerprint("fp")}
	id.Abandon(claim)
	if !store.released || store.committed {
		t.Fatalf("store released=%v committed=%v", store.released, store.committed)
	}
	if ledger.released || ledger.finalized {
		t.Fatalf("ledger released=%v finalized=%v", ledger.released, ledger.finalized)
	}
}

func TestDurableChatLedgerOwnedAndFinalized(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1}}}
	id := durableChatID(t, fake)
	req, parsed := durableChatRequest(org, agent, "chat-key")
	claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
	assertOwnedLedgerClaim(t, claim, cont)
	assertLedgerPrincipalKey(t, fake, idempotency.Principal{OrgID: org, AgentID: agent}, "chat-key")
	assertLedgerOperation(t, fake.operation, operationChatCompletion)
	assertLedgerHash(t, fake.hash)
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))
	assertFinalizedLedger(t, fake)
	assertChatMetric(t, id.Metrics, metrics.IdempotencyMiss)
}

func assertOwnedLedgerClaim(t *testing.T, claim *Claim, cont bool) {
	t.Helper()
	if !cont {
		t.Fatalf("owned claim=%#v cont=%v", claim, cont)
	}
	if claim == nil {
		t.Fatalf("owned claim=%#v cont=%v", claim, cont)
	}
	if claim.Ledger == nil {
		t.Fatalf("owned claim=%#v cont=%v", claim, cont)
	}
}

func assertLedgerPrincipalKey(t *testing.T, fake *chatLedgerFake, wantPrincipal idempotency.Principal, wantKey string) {
	t.Helper()
	if fake.principal != wantPrincipal {
		t.Fatalf("principal=%+v want %+v", fake.principal, wantPrincipal)
	}
	if fake.key != wantKey {
		t.Fatalf("key=%q want %q", fake.key, wantKey)
	}
}

func assertLedgerOperation(t *testing.T, got, want string) {
	t.Helper()
	if got != want {
		t.Fatalf("operation=%q want %q", got, want)
	}
}

func assertLedgerHash(t *testing.T, hash string) {
	t.Helper()
	if len(hash) != 64 {
		t.Fatalf("hash=%q is not a 64-character ledger hash", hash)
	}
}

func assertFinalizedLedger(t *testing.T, fake *chatLedgerFake) {
	t.Helper()
	if !fake.finalized {
		t.Fatal("expected durable finalize")
	}
}

func TestDurableChatFingerprintIncludesNormalizedSkipMemoryMode(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1}}}
	id := durableChatID(t, fake)
	parsed := &llm.ChatCompletionRequest{Model: "gpt-test", Messages: []llm.Message{{Role: "user", Content: "hello"}}}
	withoutHeader, _ := durableChatRequest(org, agent, "without-header")
	if claim, cont := id.Resolve(httptest.NewRecorder(), withoutHeader, parsed); !cont || claim == nil {
		t.Fatal("baseline durable claim failed")
	}
	baseline := fake.hash
	withTruthyHeader, _ := durableChatRequest(org, agent, "truthy-header")
	withTruthyHeader.Header.Set(validation.HeaderSkipMemory, " TRUE ")
	if claim, cont := id.Resolve(httptest.NewRecorder(), withTruthyHeader, parsed); !cont || claim == nil {
		t.Fatal("truthy durable claim failed")
	}
	truthy := fake.hash
	if baseline == truthy {
		t.Fatal("skip-memory mode must change the durable request fingerprint")
	}
	withEquivalentHeader, _ := durableChatRequest(org, agent, "equivalent-header")
	withEquivalentHeader.Header.Set(validation.HeaderSkipMemory, "on")
	if claim, cont := id.Resolve(httptest.NewRecorder(), withEquivalentHeader, parsed); !cont || claim == nil {
		t.Fatal("equivalent durable claim failed")
	}
	if truthy != fake.hash {
		t.Fatal("equivalent truthy skip-memory values must share a fingerprint")
	}
}

func TestDurableChatLedgerReplay(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimReplay, Status: 201, Response: []byte(`{"ok":true}`)}}
	id := durableChatID(t, fake)
	req, parsed := durableChatRequest(org, agent, "chat-key")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, parsed)
	if !cont || claim == nil || !claim.Replay || claim.Hit.Status != http.StatusCreated {
		t.Fatalf("replay claim=%#v cont=%v status=%d", claim, cont, rec.Code)
	}
	assertChatMetric(t, id.Metrics, metrics.IdempotencyHit)
}

func TestDurableChatLedgerConflict(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimConflict}}
	id := durableChatID(t, fake)
	req, parsed := durableChatRequest(org, agent, "chat-key")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, parsed)
	if cont || claim != nil || rec.Code != http.StatusConflict {
		t.Fatalf("conflict claim=%#v cont=%v status=%d", claim, cont, rec.Code)
	}
	assertChatMetric(t, id.Metrics, metrics.IdempotencyConflict)
}

type ledgerRefusalCase struct {
	outcome    idempotency.ClaimOutcome
	metric     string
	wantBody   string
	wantHeader string
	wantValue  string
	wantStatus int
}

type ledgerRefusalResult struct {
	rec   *httptest.ResponseRecorder
	claim *Claim
	cont  bool
}

func ledgerRefusalStatus(tc ledgerRefusalCase) int {
	if tc.wantStatus != 0 {
		return tc.wantStatus
	}
	return http.StatusConflict
}

func runLedgerRefusalCase(t *testing.T, tc ledgerRefusalCase) {
	t.Helper()
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: tc.outcome}
	id := durableChatID(t, fake)
	req, parsed := durableChatRequest(org, agent, "chat-key")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, parsed)
	assertLedgerRefusalOutcome(t, ledgerRefusalResult{rec: rec, claim: claim, cont: cont}, tc)
	assertLedgerRefusalDetails(t, rec, tc)
	assertChatMetric(t, id.Metrics, tc.metric)
}

func assertLedgerRefusalOutcome(t *testing.T, result ledgerRefusalResult, tc ledgerRefusalCase) {
	t.Helper()
	if result.cont {
		t.Fatalf("claim=%#v cont=%v status=%d", result.claim, result.cont, result.rec.Code)
	}
	if result.claim != nil {
		t.Fatalf("claim=%#v cont=%v status=%d", result.claim, result.cont, result.rec.Code)
	}
	if want := ledgerRefusalStatus(tc); result.rec.Code != want {
		t.Fatalf("claim=%#v cont=%v status=%d want %d", result.claim, result.cont, result.rec.Code, want)
	}
}

func assertLedgerRefusalDetails(t *testing.T, rec *httptest.ResponseRecorder, tc ledgerRefusalCase) {
	t.Helper()
	if tc.wantHeader != "" {
		assertChatHeader(t, rec, tc.wantHeader, tc.wantValue)
	}
	if tc.wantBody != "" {
		assertChatBodyContains(t, rec, tc.wantBody)
	}
}

func assertChatHeader(t *testing.T, rec *httptest.ResponseRecorder, name, want string) {
	t.Helper()
	if got := rec.Header().Get(name); got != want {
		t.Fatalf("%s=%q want %q", name, got, want)
	}
}

func assertChatBodyContains(t *testing.T, rec *httptest.ResponseRecorder, want string) {
	t.Helper()
	if body := rec.Body.String(); !strings.Contains(body, want) {
		t.Fatalf("body=%s want %s", body, want)
	}
}

func TestDurableChatLedgerInProgressReturnsRetryAfter(t *testing.T) {
	runLedgerRefusalCase(t, ledgerRefusalCase{
		outcome:    idempotency.ClaimOutcome{Kind: idempotency.ClaimInProgress, RetryAfter: 2 * time.Second},
		metric:     metrics.IdempotencyInProgress,
		wantHeader: "Retry-After",
		wantValue:  "3",
	})
}

func TestDurableChatLedgerTerminalFailureReturnsConflict(t *testing.T) {
	runLedgerRefusalCase(t, ledgerRefusalCase{
		outcome:  idempotency.ClaimOutcome{Kind: idempotency.ClaimTerminalFailed},
		metric:   metrics.IdempotencyTerminalFailure,
		wantBody: "IDEMPOTENCY_TERMINAL_FAILURE",
	})
}

func TestDurableChatLedgerUnknownOutcomeFailsClosed(t *testing.T) {
	runLedgerRefusalCase(t, ledgerRefusalCase{
		outcome:    idempotency.ClaimOutcome{Kind: idempotency.ClaimKind("mystery")},
		metric:     metrics.IdempotencyRedisError,
		wantStatus: http.StatusServiceUnavailable,
	})
}

func assertChatMetric(t *testing.T, reg *metrics.ProxyRegistry, result string) {
	t.Helper()
	families, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatalf("gather metrics: %v", err)
	}
	for _, family := range families {
		if family.GetName() != "ibex_proxy_idempotency_total" {
			continue
		}
		for _, metric := range family.GetMetric() {
			if metricLabel(metric, "result") == result && metric.GetCounter().GetValue() != 0 {
				return
			}
		}
	}
	t.Fatalf("idempotency metric %q was not incremented", result)
}

func metricLabel(metric *dto.Metric, name string) string {
	for _, label := range metric.GetLabel() {
		if label.GetName() == name {
			return label.GetValue()
		}
	}
	return ""
}

func TestDurableChatLedgerClaimFailureFailsClosed(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	id := durableChatID(t, &chatLedgerFake{claimErr: errors.New("database unavailable")})
	req, parsed := durableChatRequest(org, agent, "chat-key")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, parsed)
	if cont || claim != nil || rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("claim=%#v cont=%v status=%d", claim, cont, rec.Code)
	}
}

func TestDurableChatLedgerMissingKeyFailsClosed(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	id := durableChatID(t, &chatLedgerFake{})
	req, parsed := durableChatRequest(org, agent, "")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, parsed)
	if cont || claim != nil || rec.Code != http.StatusBadRequest {
		t.Fatalf("claim=%#v cont=%v status=%d", claim, cont, rec.Code)
	}
}

func TestDurableChatLedgerRequiresAuthenticatedPrincipal(t *testing.T) {
	org := uuid.New()
	id := durableChatID(t, &chatLedgerFake{})
	tests := map[string]*http.Request{
		"missing auth":  httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil),
		"missing agent": httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(auth.WithContext(context.Background(), &auth.ValidateResult{OrgID: org})),
	}
	for name, req := range tests {
		t.Run(name, func(t *testing.T) {
			req.Header.Set(idempotencyHeader, "chat-key")
			rec := httptest.NewRecorder()
			claim, cont := id.Resolve(rec, req, &llm.ChatCompletionRequest{Model: "gpt-test"})
			if cont || claim != nil || rec.Code != http.StatusServiceUnavailable {
				t.Fatalf("claim=%#v cont=%v status=%d", claim, cont, rec.Code)
			}
		})
	}
}

func TestDurableChatLedgerStreamIsRejected(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	id := durableChatID(t, &chatLedgerFake{})
	req, _ := durableChatRequest(org, agent, "stream-key")
	rec := httptest.NewRecorder()
	claim, cont := id.Resolve(rec, req, &llm.ChatCompletionRequest{Model: "gpt-test", Stream: true})
	if cont || claim != nil || rec.Code != http.StatusBadRequest {
		t.Fatalf("claim=%#v cont=%v status=%d", claim, cont, rec.Code)
	}
}

func TestDurableChatLedgerTransientFailureReleasesOwnedClaim(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{
		Kind:  idempotency.ClaimOwned,
		Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1},
	}}
	id := durableChatID(t, fake)
	req, parsed := durableChatRequest(org, agent, "retry-key")
	claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
	if !cont || claim == nil {
		t.Fatalf("claim=%#v cont=%v", claim, cont)
	}
	id.Finish(claim, http.StatusBadGateway, []byte(`{"error":"temporary"}`))
	if !fake.released || fake.finalized {
		t.Fatalf("released=%v finalized=%v", fake.released, fake.finalized)
	}
}

func TestDurableChatLedgerFinalizeAndReleaseFailuresAreHandled(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	t.Run("finalize failure", func(t *testing.T) {
		fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{
			Kind:  idempotency.ClaimOwned,
			Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1},
		}, finalErr: errors.New("finalize unavailable")}
		id := durableChatID(t, fake)
		req, parsed := durableChatRequest(org, agent, "finalize-failure")
		claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
		if !cont || claim == nil {
			t.Fatalf("claim=%#v cont=%v", claim, cont)
		}
		id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))
		if !fake.finalized {
			t.Fatal("expected finalize attempt")
		}
	})
	t.Run("oversize release and release failure", func(t *testing.T) {
		fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{
			Kind:  idempotency.ClaimOwned,
			Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1},
		}, releaseErr: errors.New("release unavailable")}
		id := durableChatID(t, fake)
		req, parsed := durableChatRequest(org, agent, "oversize")
		claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
		if !cont || claim == nil {
			t.Fatalf("claim=%#v cont=%v", claim, cont)
		}
		body := []byte(strings.Repeat("x", int(validation.MaxProviderResponseBytes)+1))
		id.Finish(claim, http.StatusOK, body)
		if !fake.released {
			t.Fatal("expected oversize response to release claim")
		}
	})
}

func TestDurableChatFinishNoopAndCaptureRelease(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	fake := &chatLedgerFake{outcome: idempotency.ClaimOutcome{
		Kind:  idempotency.ClaimOwned,
		Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1},
	}}
	id := durableChatID(t, fake)
	id.Finish(nil, http.StatusOK, []byte(`{}`))

	req, parsed := durableChatRequest(org, agent, "capture-release")
	claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
	if !cont || claim == nil {
		t.Fatalf("claim=%#v cont=%v", claim, cont)
	}
	cw := &CapturingWriter{ResponseWriter: httptest.NewRecorder()}
	_, _ = cw.Write([]byte(strings.Repeat("x", int(validation.MaxProviderResponseBytes)+1)))
	id.FinishCapture(claim, cw)
	if !fake.released {
		t.Fatal("expected capped capture to release durable claim")
	}
}

func TestDurableChatLedgerDoesNotReplayAcrossTenants(t *testing.T) {
	orgA, orgB, agent := uuid.New(), uuid.New(), uuid.New()
	fake := &tenantChatLedgerFake{}
	id := durableChatID(t, fake)
	reqA, parsed := durableChatRequest(orgA, agent, "same-key")
	claimA, cont := id.Resolve(httptest.NewRecorder(), reqA, parsed)
	if !cont || claimA == nil || claimA.Replay {
		t.Fatalf("organization A claim=%#v cont=%v", claimA, cont)
	}
	id.Finish(claimA, http.StatusOK, []byte(`{"org":"a"}`))
	reqB, parsedB := durableChatRequest(orgB, agent, "same-key")
	claimB, cont := id.Resolve(httptest.NewRecorder(), reqB, parsedB)
	if !cont || claimB == nil || claimB.Replay || claimB.OrgID != orgB {
		t.Fatalf("organization B claim=%#v cont=%v", claimB, cont)
	}
}
