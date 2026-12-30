package http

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
	"github.com/Rick1330/ibex-harness/packages/session"
	"github.com/google/uuid"
)

type terminateLedgerFake struct {
	outcome     idempotency.ClaimOutcome
	claimErr    error
	finalizeErr error
	operation   string
}

func (f *terminateLedgerFake) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return f.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (f *terminateLedgerFake) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	f.operation = request.Operation
	return f.outcome, f.claimErr
}
func (f *terminateLedgerFake) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	return f.finalizeErr
}

func (f *terminateLedgerFake) Release(context.Context, idempotency.ClaimToken) error {
	return nil
}

func (f *terminateLedgerFake) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	return true, nil
}

func TestSessionTerminateLedgerBranches(t *testing.T) {
	runTerminateKeyValidationBranches(t)
	runTerminateLedgerOutcomeBranches(t)
}

func terminateLedgerBranchFixture(t *testing.T, ledger idempotency.Ledger, sid uuid.UUID) (sessionTerminateHandler, *terminateStoreFake) {
	store := &terminateStoreFake{result: session.CompleteOK, sessionID: sid}
	return newTerminateHandler(t, terminateHandlerArgs{store: store, metric: "ledger-branches", ledger: ledger}), store
}

func terminateLedgerBranchRequest(t *testing.T, org, agent uuid.UUID, key string) *http.Request {
	return terminateAuthedRequest(t, terminateReqParams{org: org, agent: agent, externalID: "ledger-ext", body: `{"status":"completed"}`, idempotencyKey: key})
}

func runTerminateKeyValidationBranches(t *testing.T) {
	org, agent, sid := uuid.New(), uuid.New(), uuid.New()
	base := func(ledger idempotency.Ledger) (sessionTerminateHandler, *terminateStoreFake) {
		return terminateLedgerBranchFixture(t, ledger, sid)
	}
	request := func(key string) *http.Request {
		return terminateLedgerBranchRequest(t, org, agent, key)
	}

	t.Run("missing key", func(t *testing.T) {
		h, store := base(&terminateLedgerFake{})
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, request(""))
		if rec.Code != http.StatusBadRequest || store.calls.Load() != 0 {
			t.Fatalf("status=%d calls=%d", rec.Code, store.calls.Load())
		}
	})
	t.Run("oversized key", func(t *testing.T) {
		h, store := base(&terminateLedgerFake{})
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, request(strings.Repeat("k", 257)))
		if rec.Code != http.StatusBadRequest || store.calls.Load() != 0 {
			t.Fatalf("status=%d calls=%d", rec.Code, store.calls.Load())
		}
	})

	t.Run("claim failure", func(t *testing.T) {
		h, store := base(&terminateLedgerFake{claimErr: errors.New("ledger down")})
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, request("claim-failure"))
		if rec.Code != http.StatusServiceUnavailable || store.calls.Load() != 0 {
			t.Fatalf("status=%d calls=%d", rec.Code, store.calls.Load())
		}
	})
}

type terminateOutcomeFixture struct {
	org, agent, sid uuid.UUID
}

type terminateOutcomeCase struct {
	name          string
	key           string
	outcomeKind   idempotency.ClaimKind
	outcomeStatus int
	outcomeBody   string
	retryAfter    time.Duration
	finalizeErr   error
	wantCode      int
	wantExactBody string
	wantContains  string
	wantRetry     string
	wantCalls     int32
	wantOperation string
}

func terminateOutcomeCases() []terminateOutcomeCase {
	return []terminateOutcomeCase{
		{
			name: "replay", key: "replay", outcomeKind: idempotency.ClaimReplay,
			outcomeStatus: http.StatusOK, outcomeBody: `{"data":{"replayed":true}}`,
			wantCode: http.StatusOK, wantExactBody: `{"data":{"replayed":true}}`, wantCalls: 1,
		},
		{
			name: "conflict", key: "conflict", outcomeKind: idempotency.ClaimConflict,
			wantCode: http.StatusConflict,
		},
		{
			name: "in progress", key: "in-progress", outcomeKind: idempotency.ClaimInProgress,
			retryAfter: 2 * time.Second, wantCode: http.StatusConflict, wantRetry: "3",
		},
		{
			name: "terminal failure", key: "terminal-failure", outcomeKind: idempotency.ClaimTerminalFailed,
			wantCode: http.StatusConflict, wantContains: "IDEMPOTENCY_TERMINAL_FAILURE",
		},
		{
			name: "unknown outcome fails closed", key: "unknown-outcome", outcomeKind: idempotency.ClaimKind("mystery"),
			wantCode: http.StatusServiceUnavailable,
		},
		{
			name: "owned records operation", key: "owned-operation", outcomeKind: idempotency.ClaimOwned,
			wantCode: http.StatusOK, wantCalls: 1, wantOperation: operationSessionTerminate,
		},
		{
			name: "finalize failure", key: "finalize-failure", outcomeKind: idempotency.ClaimOwned,
			finalizeErr: errors.New("finalize down"),
			wantCode:    http.StatusServiceUnavailable, wantCalls: 1,
		},
	}
}

func runTerminateLedgerOutcomeBranches(t *testing.T) {
	fixture := terminateOutcomeFixture{org: uuid.New(), agent: uuid.New(), sid: uuid.New()}
	for _, tc := range terminateOutcomeCases() {
		t.Run(tc.name, func(t *testing.T) { fixture.run(t, tc) })
	}
}

func (f terminateOutcomeFixture) ledgerFake(tc terminateOutcomeCase) *terminateLedgerFake {
	outcome := idempotency.ClaimOutcome{
		Kind: tc.outcomeKind, Status: tc.outcomeStatus,
		Response: []byte(tc.outcomeBody), RetryAfter: tc.retryAfter,
	}
	if tc.outcomeKind == idempotency.ClaimOwned {
		outcome.Claim = idempotency.ClaimToken{
			ID:          uuid.New(),
			Principal:   idempotency.Principal{OrgID: f.org, AgentID: f.agent},
			Key:         tc.key,
			RequestHash: "hash",
			Version:     1,
		}
	}
	return &terminateLedgerFake{outcome: outcome, finalizeErr: tc.finalizeErr}
}

func (f terminateOutcomeFixture) run(t *testing.T, tc terminateOutcomeCase) {
	t.Helper()
	fake := f.ledgerFake(tc)
	h, store := terminateLedgerBranchFixture(t, fake, f.sid)
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, terminateLedgerBranchRequest(t, f.org, f.agent, tc.key))
	assertTerminateOutcomeStatus(t, rec, tc.wantCode)
	assertTerminateOutcomeBody(t, rec, tc)
	assertTerminateOutcomeRetry(t, rec, tc.wantRetry)
	assertTerminateOutcomeCalls(t, store, tc.wantCalls)
	assertTerminateOutcomeOperation(t, fake, tc.wantOperation)
}

func assertTerminateOutcomeStatus(t *testing.T, rec *httptest.ResponseRecorder, want int) {
	t.Helper()
	if rec.Code != want {
		t.Fatalf("status=%d body=%q want %d", rec.Code, rec.Body.String(), want)
	}
}

func assertTerminateOutcomeBody(t *testing.T, rec *httptest.ResponseRecorder, tc terminateOutcomeCase) {
	t.Helper()
	if tc.wantExactBody != "" {
		assertTerminateExactBody(t, rec.Body.String(), tc.wantExactBody)
	}
	if tc.wantContains != "" {
		assertTerminateBodyContains(t, rec.Body.String(), tc.wantContains)
	}
}

func assertTerminateExactBody(t *testing.T, got, want string) {
	t.Helper()
	if got != want {
		t.Fatalf("body=%q want %q", got, want)
	}
}

func assertTerminateBodyContains(t *testing.T, body, want string) {
	t.Helper()
	if !strings.Contains(body, want) {
		t.Fatalf("body=%s want %s", body, want)
	}
}

func assertTerminateOutcomeRetry(t *testing.T, rec *httptest.ResponseRecorder, want string) {
	t.Helper()
	if want == "" {
		return
	}
	if got := rec.Header().Get("Retry-After"); got != want {
		t.Fatalf("Retry-After=%q want %q", got, want)
	}
}

func assertTerminateOutcomeCalls(t *testing.T, store *terminateStoreFake, want int32) {
	t.Helper()
	if got := store.calls.Load(); got != want {
		t.Fatalf("store calls=%d want %d", got, want)
	}
}

func assertTerminateOutcomeOperation(t *testing.T, fake *terminateLedgerFake, want string) {
	t.Helper()
	if want == "" {
		return
	}
	if fake.operation != want {
		t.Fatalf("operation=%q want %q", fake.operation, want)
	}
}

func TestSessionTerminateKeyCountsCharacters(t *testing.T) {
	// 256 multibyte characters is 768 bytes: the bound is characters, like
	// the ledger column and every other runtime.
	sid := uuid.New()
	h := newTerminateHandler(t, terminateHandlerArgs{
		store:  &terminateStoreFake{result: session.CompleteOK, sessionID: sid},
		metric: "rune-boundary",
		ledger: &terminateLedgerFake{outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned}},
	})
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, terminateAuthedRequest(t, terminateReqParams{
		org: uuid.New(), agent: uuid.New(), externalID: "rune-ext",
		body: `{"status":"completed"}`, idempotencyKey: strings.Repeat("世", 256),
	}))
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
}

func TestSessionTerminateFingerprintBindsSessionAndBody(t *testing.T) {
	id := terminateIdentity{externalID: "ext-1"}
	body := terminateRequestBody{Status: "completed"}
	first, err := terminateRequestFingerprint(id, body)
	if err != nil {
		t.Fatal(err)
	}
	second, err := terminateRequestFingerprint(id, body)
	if err != nil {
		t.Fatal(err)
	}
	if first != second || first == "" {
		t.Fatalf("fingerprint unstable: %q %q", first, second)
	}

	otherSession, err := terminateRequestFingerprint(terminateIdentity{externalID: "ext-2"}, body)
	if err != nil {
		t.Fatal(err)
	}
	if otherSession == first {
		t.Fatal("session id must change the fingerprint")
	}

	otherBody, err := terminateRequestFingerprint(id, terminateRequestBody{Reason: "reset", Status: "completed"})
	if err != nil {
		t.Fatal(err)
	}
	if otherBody == first {
		t.Fatal("body must change the fingerprint")
	}
}

func TestSessionTerminateWriteClaimOutcomeWithoutLedgerIsNoop(t *testing.T) {
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/v1/sessions/ext/terminate", nil)
	handled := (sessionTerminateHandler{}).writeClaimOutcome(rec, req, terminateIdentity{}, idempotency.ClaimOutcome{Kind: idempotency.ClaimReplay})
	if handled || rec.Body.Len() != 0 {
		t.Fatalf("handled=%v body=%q want no-op without ledger", handled, rec.Body.String())
	}
}

func TestSessionTerminateReplayRecoveryFailureBranches(t *testing.T) {
	id := terminateIdentity{orgID: uuid.New(), agentID: uuid.New(), externalID: "recovery-ext"}
	var nilHandler sessionTerminateHandler
	nilHandler.recoverReplayEnqueue(context.Background(), id)
	errHandler := sessionTerminateHandler{store: &terminateStoreFake{err: errors.New("lookup failed")}}
	errHandler.recoverReplayEnqueue(context.Background(), id)
	notFoundHandler := sessionTerminateHandler{store: &terminateStoreFake{result: session.CompleteNotFound}}
	notFoundHandler.recoverReplayEnqueue(context.Background(), id)
	loggedErrHandler := sessionTerminateHandler{
		store: &terminateStoreFake{err: errors.New("lookup failed")},
		log:   logger.Discard("t"),
	}
	loggedErrHandler.recoverReplayEnqueue(context.Background(), id)
}
