package http

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/session"
	"github.com/google/uuid"
)

type terminationHeartbeatLedger struct {
	mu          sync.Mutex
	outcome     idempotency.ClaimOutcome
	events      []string
	beats       int
	finalized   int
	released    int
	interval    time.Duration
	heartbeatFn func(context.Context) (bool, error)
	finalizeErr error
	releaseErr  error
	operation   string
}

func (l *terminationHeartbeatLedger) record(event string) {
	l.events = append(l.events, event)
}

func (l *terminationHeartbeatLedger) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (l *terminationHeartbeatLedger) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("claim")
	l.operation = request.Operation
	out := l.outcome
	if out.Kind == idempotency.ClaimOwned {
		if out.Claim.ID == uuid.Nil {
			out.Claim.ID = uuid.New()
		}
		out.Claim.Principal = request.Principal
		out.Claim.Key = request.Key
		out.Claim.RequestHash = request.RequestHash
		if out.Claim.Version == 0 {
			out.Claim.Version = 1
		}
	}
	return out, nil
}

func (l *terminationHeartbeatLedger) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("finalize")
	l.finalized++
	return l.finalizeErr
}

func (l *terminationHeartbeatLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("release")
	l.released++
	return l.releaseErr
}

func (l *terminationHeartbeatLedger) Heartbeat(ctx context.Context, _ idempotency.ClaimToken) (bool, error) {
	l.mu.Lock()
	l.record("heartbeat")
	l.beats++
	fn := l.heartbeatFn
	l.mu.Unlock()
	if fn != nil {
		return fn(ctx)
	}
	return true, nil
}

func (l *terminationHeartbeatLedger) HeartbeatInterval() time.Duration {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.interval
}

func (l *terminationHeartbeatLedger) snapshot() ([]string, int, int, int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]string(nil), l.events...), l.beats, l.finalized, l.released
}

type heartbeatTerminateStore struct {
	result    session.CompleteResult
	sessionID uuid.UUID
	err       error
	calls     atomic.Int32
	block     <-chan struct{}
}

func (f *heartbeatTerminateStore) GetOrCreate(context.Context, session.GetOrCreateParams) (*session.Session, error) {
	return nil, nil
}

func (f *heartbeatTerminateStore) AppendCheckpoint(context.Context, session.CheckpointParams) (uuid.UUID, error) {
	return uuid.Nil, nil
}

func (f *heartbeatTerminateStore) Complete(context.Context, uuid.UUID, uuid.UUID) (session.CompleteResult, error) {
	return session.CompleteOK, nil
}

func (f *heartbeatTerminateStore) CompleteByExternalID(ctx context.Context, _, _ uuid.UUID, _ string) (session.CompleteResult, uuid.UUID, error) {
	f.calls.Add(1)
	if f.block != nil {
		select {
		case <-f.block:
		case <-ctx.Done():
			return 0, uuid.Nil, ctx.Err()
		}
	}
	return f.result, f.sessionID, f.err
}

func (f *heartbeatTerminateStore) AbandonIdle(context.Context, session.AbandonIdleParams) (session.AbandonIdleResult, error) {
	return session.AbandonIdleResult{}, nil
}

func newHeartbeatTerminateHandler(
	t *testing.T,
	ledger idempotency.Ledger,
	store session.Store,
	metric string,
) sessionTerminateHandler {
	t.Helper()
	return sessionTerminateHandler{
		store: store, log: logger.Discard("t"), metrics: metrics.NewProxy(metric),
		ledger: ledger, enqueueFlight: newTerminateEnqueueFlight(),
	}
}

func heartbeatTerminateOutcome() idempotency.ClaimOutcome {
	return idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{ID: uuid.New(), Version: 1}}
}

func waitForTerminateBeats(t *testing.T, ledger *terminationHeartbeatLedger, want int) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for {
		_, beats, _, _ := ledger.snapshot()
		if beats >= want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for %d heartbeat calls (got %d)", want, beats)
		}
		time.Sleep(time.Millisecond)
	}
}

func terminateEventIndex(events []string, target string) int {
	for i, event := range events {
		if event == target {
			return i
		}
	}
	return -1
}

func assertTerminateEventsBefore(t *testing.T, events []string, first, second string) {
	t.Helper()
	firstIdx := terminateEventIndex(events, first)
	secondIdx := terminateEventIndex(events, second)
	if firstIdx < 0 {
		t.Fatalf("events=%v want %q before %q", events, first, second)
	}
	if secondIdx < 0 {
		t.Fatalf("events=%v want %q before %q", events, first, second)
	}
	if firstIdx > secondIdx {
		t.Fatalf("events=%v want %q before %q", events, first, second)
	}
}

func assertNoTerminateHeartbeatEvent(t *testing.T, events []string) {
	t.Helper()
	if terminateEventIndex(events, "heartbeat") >= 0 {
		t.Fatalf("events=%v unexpectedly include heartbeat", events)
	}
}

func assertTerminateZeroCounts(t *testing.T, beats, finalized, released int) {
	t.Helper()
	if beats != 0 {
		t.Fatalf("beats=%d want 0", beats)
	}
	if finalized != 0 {
		t.Fatalf("finalized=%d want 0", finalized)
	}
	if released != 0 {
		t.Fatalf("released=%d want 0", released)
	}
}

func serveTerminateAsync(h sessionTerminateHandler, req *http.Request) <-chan *httptest.ResponseRecorder {
	done := make(chan *httptest.ResponseRecorder, 1)
	go func() {
		rec := httptest.NewRecorder()
		h.ServeHTTP(rec, req)
		done <- rec
	}()
	return done
}

func awaitTerminateResponse(t *testing.T, done <-chan *httptest.ResponseRecorder) *httptest.ResponseRecorder {
	t.Helper()
	select {
	case rec := <-done:
		return rec
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for terminate response")
		return nil
	}
}

func terminateHeartbeatRequest(t *testing.T, org, agent uuid.UUID, key string) *http.Request {
	t.Helper()
	return terminateAuthedRequest(t, terminateReqParams{
		org: org, agent: agent, externalID: "hb-ext",
		body: `{"status":"completed"}`, idempotencyKey: key,
	})
}

type terminateHeartbeatCase struct {
	name          string
	result        session.CompleteResult
	sessionID     uuid.UUID
	storeErr      error
	finalizeErr   error
	wantCode      int
	wantFinalized int
	wantReleased  int
	finalEvent    string
}

func runTerminateHeartbeatCase(t *testing.T, tc terminateHeartbeatCase) {
	t.Helper()
	org, agent := uuid.New(), uuid.New()
	block := make(chan struct{})
	store := &heartbeatTerminateStore{
		result: tc.result, sessionID: tc.sessionID, err: tc.storeErr, block: block,
	}
	ledger := &terminationHeartbeatLedger{
		outcome:     heartbeatTerminateOutcome(),
		interval:    5 * time.Millisecond,
		finalizeErr: tc.finalizeErr,
	}
	h := newHeartbeatTerminateHandler(t, ledger, store, "hb-"+tc.name)
	done := serveTerminateAsync(h, terminateHeartbeatRequest(t, org, agent, "hb-"+tc.name))

	waitForTerminateBeats(t, ledger, 1)
	close(block)
	rec := awaitTerminateResponse(t, done)
	if rec.Code != tc.wantCode {
		t.Fatalf("status=%d want %d body=%s", rec.Code, tc.wantCode, rec.Body.String())
	}
	events, beats, finalized, released := ledger.snapshot()
	if finalized != tc.wantFinalized {
		t.Fatalf("finalized=%d want %d", finalized, tc.wantFinalized)
	}
	if released != tc.wantReleased {
		t.Fatalf("released=%d want %d", released, tc.wantReleased)
	}
	assertTerminateEventsBefore(t, events, "heartbeat", tc.finalEvent)
	time.Sleep(25 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != beats {
		t.Fatalf("heartbeats=%d after response, was %d", after, beats)
	}
}

func TestSessionTerminateHeartbeatFiresBeforeFinalize(t *testing.T) {
	runTerminateHeartbeatCase(t, terminateHeartbeatCase{
		name:          "finalize",
		result:        session.CompleteOK,
		sessionID:     uuid.New(),
		wantCode:      http.StatusOK,
		wantFinalized: 1,
		finalEvent:    "finalize",
	})
}

func TestSessionTerminateHeartbeatFastPathNoBeat(t *testing.T) {
	org, agent, sid := uuid.New(), uuid.New(), uuid.New()
	store := &heartbeatTerminateStore{result: session.CompleteOK, sessionID: sid}
	ledger := &terminationHeartbeatLedger{outcome: heartbeatTerminateOutcome(), interval: time.Hour}
	h := newHeartbeatTerminateHandler(t, ledger, store, "hb-fast")

	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, terminateHeartbeatRequest(t, org, agent, "hb-fast"))
	// NewTerminateHandler normally sets docsBase; default empty is fine.
	if rec.Code != http.StatusOK {
		t.Fatalf("status=%d body=%s", rec.Code, rec.Body.String())
	}
	events, beats, finalized, released := ledger.snapshot()
	if beats != 0 {
		t.Fatalf("beats=%d want 0", beats)
	}
	if finalized != 1 {
		t.Fatalf("finalized=%d want 1", finalized)
	}
	if released != 0 {
		t.Fatalf("released=%d want 0", released)
	}
	assertNoTerminateHeartbeatEvent(t, events)
	time.Sleep(15 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != 0 {
		t.Fatalf("heartbeats=%d after response want 0", after)
	}
}

func TestSessionTerminateHeartbeatNoBeatForNonOwnedOutcomes(t *testing.T) {
	cases := []struct {
		name      string
		outcome   idempotency.ClaimOutcome
		wantCalls int32
		wantCode  int
	}{
		{
			name:      "replay",
			outcome:   idempotency.ClaimOutcome{Kind: idempotency.ClaimReplay, Status: http.StatusOK, Response: []byte(`{"replayed":true}`)},
			wantCalls: 1, wantCode: http.StatusOK,
		},
		{
			name:     "conflict",
			outcome:  idempotency.ClaimOutcome{Kind: idempotency.ClaimConflict},
			wantCode: http.StatusConflict,
		},
		{
			name:     "in progress",
			outcome:  idempotency.ClaimOutcome{Kind: idempotency.ClaimInProgress, RetryAfter: time.Second},
			wantCode: http.StatusConflict,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			org, agent := uuid.New(), uuid.New()
			store := &heartbeatTerminateStore{result: session.CompleteNotFound}
			ledger := &terminationHeartbeatLedger{outcome: tc.outcome, interval: 5 * time.Millisecond}
			h := newHeartbeatTerminateHandler(t, ledger, store, "hb-"+tc.name)
			rec := httptest.NewRecorder()
			h.ServeHTTP(rec, terminateHeartbeatRequest(t, org, agent, "hb-non-owned"))
			if rec.Code != tc.wantCode {
				t.Fatalf("status=%d want %d body=%s", rec.Code, tc.wantCode, rec.Body.String())
			}
			if got := store.calls.Load(); got != tc.wantCalls {
				t.Fatalf("store calls=%d want %d", got, tc.wantCalls)
			}
			time.Sleep(20 * time.Millisecond)
			_, beats, finalized, released := ledger.snapshot()
			assertTerminateZeroCounts(t, beats, finalized, released)
		})
	}
}

func TestSessionTerminateHeartbeatNotFoundStopsAndReleases(t *testing.T) {
	runTerminateHeartbeatCase(t, terminateHeartbeatCase{
		name:         "notfound",
		result:       session.CompleteNotFound,
		wantCode:     http.StatusNotFound,
		wantReleased: 1,
		finalEvent:   "release",
	})
}

func TestSessionTerminateHeartbeatStoreErrorStopsAndReleases(t *testing.T) {
	runTerminateHeartbeatCase(t, terminateHeartbeatCase{
		name:         "store-error",
		storeErr:     errors.New("session store down"),
		wantCode:     http.StatusServiceUnavailable,
		wantReleased: 1,
		finalEvent:   "release",
	})
}

func TestSessionTerminateHeartbeatFinalizeFailureStops(t *testing.T) {
	runTerminateHeartbeatCase(t, terminateHeartbeatCase{
		name:          "finalize-error",
		result:        session.CompleteOK,
		sessionID:     uuid.New(),
		finalizeErr:   errors.New("finalize down"),
		wantCode:      http.StatusServiceUnavailable,
		wantFinalized: 1,
		finalEvent:    "finalize",
	})
}

func TestSessionTerminateHeartbeatLostClaimStops(t *testing.T) {
	org, agent, sid := uuid.New(), uuid.New(), uuid.New()
	block := make(chan struct{})
	store := &heartbeatTerminateStore{result: session.CompleteOK, sessionID: sid, block: block}
	ledger := &terminationHeartbeatLedger{
		outcome: heartbeatTerminateOutcome(), interval: 5 * time.Millisecond,
		heartbeatFn: func(context.Context) (bool, error) { return false, nil },
		finalizeErr: idempotency.ErrLedgerConflict,
	}
	h := newHeartbeatTerminateHandler(t, ledger, store, "hb-lost")
	done := serveTerminateAsync(h, terminateHeartbeatRequest(t, org, agent, "hb-lost"))

	waitForTerminateBeats(t, ledger, 1)
	time.Sleep(30 * time.Millisecond)
	_, beats, _, _ := ledger.snapshot()
	if beats != 1 {
		t.Fatalf("heartbeats=%d want 1 after lost claim", beats)
	}
	close(block)
	rec := awaitTerminateResponse(t, done)
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("status=%d want 503 body=%s", rec.Code, rec.Body.String())
	}
	events, after, finalized, _ := ledger.snapshot()
	if after != 1 {
		t.Fatalf("heartbeats=%d after response want 1", after)
	}
	if finalized != 1 {
		t.Fatalf("finalized=%d want 1", finalized)
	}
	assertTerminateEventsBefore(t, events, "heartbeat", "finalize")
}
