package chat

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
)

type chatLedgerEvent string

const (
	chatEventClaim     chatLedgerEvent = "claim"
	chatEventFinalize  chatLedgerEvent = "finalize"
	chatEventRelease   chatLedgerEvent = "release"
	chatEventHeartbeat chatLedgerEvent = "heartbeat"
)

type chatLedgerSnapshot struct {
	events    []chatLedgerEvent
	beats     int
	finalized int
	released  int
}

type heartbeatChatLedger struct {
	mu          sync.Mutex
	outcome     idempotency.ClaimOutcome
	events      []chatLedgerEvent
	beats       int
	finalized   int
	released    int
	interval    time.Duration
	heartbeatFn func(context.Context) (bool, error)
	finalizeErr error
	releaseErr  error
	claimErr    error
	operation   string
}

func (l *heartbeatChatLedger) record(event chatLedgerEvent) {
	l.events = append(l.events, event)
}

func (l *heartbeatChatLedger) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (l *heartbeatChatLedger) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record(chatEventClaim)
	l.operation = request.Operation
	if l.claimErr != nil {
		return idempotency.ClaimOutcome{}, l.claimErr
	}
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

func (l *heartbeatChatLedger) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record(chatEventFinalize)
	l.finalized++
	return l.finalizeErr
}

func (l *heartbeatChatLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record(chatEventRelease)
	l.released++
	return l.releaseErr
}

func (l *heartbeatChatLedger) Heartbeat(ctx context.Context, _ idempotency.ClaimToken) (bool, error) {
	l.mu.Lock()
	l.record(chatEventHeartbeat)
	l.beats++
	fn := l.heartbeatFn
	l.mu.Unlock()
	if fn != nil {
		return fn(ctx)
	}
	return true, nil
}

func (l *heartbeatChatLedger) HeartbeatInterval() time.Duration {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.interval
}

func (l *heartbeatChatLedger) snapshot() chatLedgerSnapshot {
	l.mu.Lock()
	defer l.mu.Unlock()
	return chatLedgerSnapshot{
		events:    append([]chatLedgerEvent(nil), l.events...),
		beats:     l.beats,
		finalized: l.finalized,
		released:  l.released,
	}
}

func heartbeatOwnedOutcome() idempotency.ClaimOutcome {
	return idempotency.ClaimOutcome{
		Kind: idempotency.ClaimOwned,
		Claim: idempotency.ClaimToken{
			ID: uuid.New(), Version: 1,
			Principal:   idempotency.Principal{OrgID: uuid.New(), AgentID: uuid.New()},
			Key:         "chat-key",
			RequestHash: idempotency.HashRequest([]byte("chat")),
		},
	}
}

func waitForChatBeats(t *testing.T, ledger *heartbeatChatLedger, want int) {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for {
		beats := ledger.snapshot().beats
		if beats >= want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for %d heartbeat calls (got %d)", want, beats)
		}
		time.Sleep(time.Millisecond)
	}
}

func resolveOwnedChatClaim(t *testing.T, id Idempotency, ledger *heartbeatChatLedger) (*Claim, *http.Request) {
	t.Helper()
	org, agent := uuid.New(), uuid.New()
	req, parsed := durableChatRequest(org, agent, "chat-key")
	claim, cont := id.Resolve(httptest.NewRecorder(), req, parsed)
	if !cont || claim == nil {
		t.Fatalf("Resolve claim=%#v cont=%v", claim, cont)
	}
	return claim, req
}

type eventOrder struct {
	first, second chatLedgerEvent
}

func eventIndex(events []chatLedgerEvent, target chatLedgerEvent) int {
	for i, event := range events {
		if event == target {
			return i
		}
	}
	return -1
}

func assertEventsBefore(t *testing.T, events []chatLedgerEvent, order eventOrder) {
	t.Helper()
	firstIdx := eventIndex(events, order.first)
	secondIdx := eventIndex(events, order.second)
	if firstIdx < 0 {
		t.Fatalf("events=%v want %q before %q", events, order.first, order.second)
	}
	if secondIdx < 0 {
		t.Fatalf("events=%v want %q before %q", events, order.first, order.second)
	}
	if firstIdx > secondIdx {
		t.Fatalf("events=%v want %q before %q", events, order.first, order.second)
	}
}

func isReplayClaim(claim *Claim) bool {
	if claim == nil {
		return false
	}
	return claim.Replay
}

func assertNoLedgerActivity(t *testing.T, snapshot chatLedgerSnapshot) {
	t.Helper()
	counts := map[string]int{
		"beats": snapshot.beats, "finalized": snapshot.finalized, "released": snapshot.released,
	}
	for name, got := range counts {
		if got != 0 {
			t.Fatalf("%s=%d want 0", name, got)
		}
	}
}

func TestHeartbeat_ChatFinalizeStopsAndOrdersBeforeFinalize(t *testing.T) {
	ledger := &heartbeatChatLedger{outcome: heartbeatOwnedOutcome()}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = 5 * time.Millisecond
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	if claim.Heartbeat == nil {
		t.Fatal("owned claim has no heartbeat handle")
	}
	waitForChatBeats(t, ledger, 1)
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))

	snap := ledger.snapshot()
	if snap.finalized != 1 {
		t.Fatalf("finalized=%d want finalize only", snap.finalized)
	}
	if snap.released != 0 {
		t.Fatalf("released=%d want finalize only", snap.released)
	}
	assertEventsBefore(t, snap.events, eventOrder{first: chatEventHeartbeat, second: chatEventFinalize})
	if claim.Heartbeat != nil {
		t.Fatal("heartbeat handle must be cleared after Finish")
	}
	time.Sleep(25 * time.Millisecond)
	if after := ledger.snapshot().beats; after != snap.beats {
		t.Fatalf("heartbeats=%d after Finish, was %d", after, snap.beats)
	}
}

func TestHeartbeat_ChatFastPathIssuesNoBeat(t *testing.T) {
	ledger := &heartbeatChatLedger{outcome: heartbeatOwnedOutcome()}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = time.Hour
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))

	snap := ledger.snapshot()
	if snap.beats != 0 {
		t.Fatalf("heartbeats=%d want 0 on fast path", snap.beats)
	}
	if snap.finalized != 1 {
		t.Fatalf("finalized=%d want 1", snap.finalized)
	}
	for _, event := range snap.events {
		if event == chatEventHeartbeat {
			t.Fatalf("events=%v unexpectedly include heartbeat", snap.events)
		}
	}
	time.Sleep(15 * time.Millisecond)
	if after := ledger.snapshot().beats; after != 0 {
		t.Fatalf("heartbeats=%d after finish want 0", after)
	}
}

func TestHeartbeat_ChatNoBeatForReplayConflictInProgress(t *testing.T) {
	cases := []struct {
		name    string
		outcome idempotency.ClaimOutcome
	}{
		{name: "replay", outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimReplay, Status: 200, Response: []byte(`{}`)}},
		{name: "conflict", outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimConflict}},
		{name: "in progress", outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimInProgress, RetryAfter: time.Second}},
		{name: "terminal failed", outcome: idempotency.ClaimOutcome{Kind: idempotency.ClaimTerminalFailed}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ledger := &heartbeatChatLedger{outcome: tc.outcome}
			id := durableChatID(t, ledger)
			id.HeartbeatInterval = 5 * time.Millisecond
			org, agent := uuid.New(), uuid.New()
			req, parsed := durableChatRequest(org, agent, "chat-key")
			claim, _ := id.Resolve(httptest.NewRecorder(), req, parsed)
			if isReplayClaim(claim) {
				id.Finish(claim, http.StatusOK, []byte(`{}`))
			}
			time.Sleep(20 * time.Millisecond)
			assertNoLedgerActivity(t, ledger.snapshot())
		})
	}
}

func TestHeartbeat_ChatAbandonStopsAndReleases(t *testing.T) {
	ledger := &heartbeatChatLedger{outcome: heartbeatOwnedOutcome()}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = 5 * time.Millisecond
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	waitForChatBeats(t, ledger, 1)
	id.Abandon(claim)

	snap := ledger.snapshot()
	if snap.released != 1 {
		t.Fatalf("released=%d want release only", snap.released)
	}
	if snap.finalized != 0 {
		t.Fatalf("finalized=%d want release only", snap.finalized)
	}
	assertEventsBefore(t, snap.events, eventOrder{first: chatEventHeartbeat, second: chatEventRelease})
	time.Sleep(25 * time.Millisecond)
	if after := ledger.snapshot().beats; after != snap.beats {
		t.Fatalf("heartbeats=%d after Abandon, was %d", after, snap.beats)
	}
}

func TestHeartbeat_ChatCaptureReleaseStops(t *testing.T) {
	ledger := &heartbeatChatLedger{outcome: heartbeatOwnedOutcome()}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = 5 * time.Millisecond
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	waitForChatBeats(t, ledger, 1)
	cw := &CapturingWriter{ResponseWriter: httptest.NewRecorder()}
	_, _ = cw.Write([]byte(strings.Repeat("x", int(validation.MaxProviderResponseBytes)+1)))
	id.FinishCapture(claim, cw)

	snap := ledger.snapshot()
	if snap.released != 1 {
		t.Fatalf("released=%d want 1", snap.released)
	}
	assertEventsBefore(t, snap.events, eventOrder{first: chatEventHeartbeat, second: chatEventRelease})
	time.Sleep(25 * time.Millisecond)
	if after := ledger.snapshot().beats; after != snap.beats {
		t.Fatalf("heartbeats=%d after capped release, was %d", after, snap.beats)
	}
}

func TestHeartbeat_ChatLostClaimStopsAndFinalizeStillRuns(t *testing.T) {
	ledger := &heartbeatChatLedger{
		outcome: heartbeatOwnedOutcome(),
		heartbeatFn: func(context.Context) (bool, error) {
			return false, nil
		},
		finalizeErr: idempotency.ErrLedgerConflict,
	}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = 5 * time.Millisecond
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	waitForChatBeats(t, ledger, 1)
	time.Sleep(30 * time.Millisecond)
	if beats := ledger.snapshot().beats; beats != 1 {
		t.Fatalf("heartbeats=%d want 1 after lost claim", beats)
	}
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))
	snap := ledger.snapshot()
	if snap.beats != 1 {
		t.Fatalf("heartbeats=%d after Finish want 1", snap.beats)
	}
	if snap.finalized != 1 {
		t.Fatalf("finalized=%d want 1", snap.finalized)
	}
	assertEventsBefore(t, snap.events, eventOrder{first: chatEventHeartbeat, second: chatEventFinalize})
}

func TestHeartbeat_ChatErrorContinuesUntilStop(t *testing.T) {
	ledger := &heartbeatChatLedger{
		outcome: heartbeatOwnedOutcome(),
		heartbeatFn: func(context.Context) (bool, error) {
			return false, errors.New("temporary database error")
		},
	}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = 5 * time.Millisecond
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	waitForChatBeats(t, ledger, 3)
	id.Abandon(claim)
	snap := ledger.snapshot()
	if snap.released != 1 {
		t.Fatalf("released=%d want 1", snap.released)
	}
	time.Sleep(25 * time.Millisecond)
	if after := ledger.snapshot().beats; after != snap.beats {
		t.Fatalf("heartbeats=%d after Abandon, was %d", after, snap.beats)
	}
}
