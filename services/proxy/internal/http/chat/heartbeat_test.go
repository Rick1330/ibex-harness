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

type heartbeatChatLedger struct {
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
	claimErr    error
}

func (l *heartbeatChatLedger) record(event string) {
	l.events = append(l.events, event)
}

func (l *heartbeatChatLedger) Claim(_ context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("claim")
	if l.claimErr != nil {
		return idempotency.ClaimOutcome{}, l.claimErr
	}
	out := l.outcome
	if out.Kind == idempotency.ClaimOwned {
		if out.Claim.ID == uuid.Nil {
			out.Claim.ID = uuid.New()
		}
		out.Claim.Principal = p
		out.Claim.Key = key
		out.Claim.RequestHash = hash
		if out.Claim.Version == 0 {
			out.Claim.Version = 1
		}
	}
	return out, nil
}

func (l *heartbeatChatLedger) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("finalize")
	l.finalized++
	return l.finalizeErr
}

func (l *heartbeatChatLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.record("release")
	l.released++
	return l.releaseErr
}

func (l *heartbeatChatLedger) Heartbeat(ctx context.Context, _ idempotency.ClaimToken) (bool, error) {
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

func (l *heartbeatChatLedger) HeartbeatInterval() time.Duration {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.interval
}

func (l *heartbeatChatLedger) snapshot() ([]string, int, int, int) {
	l.mu.Lock()
	defer l.mu.Unlock()
	return append([]string(nil), l.events...), l.beats, l.finalized, l.released
}

func heartbeatOwnedOutcome() idempotency.ClaimOutcome {
	return idempotency.ClaimOutcome{
		Kind: idempotency.ClaimOwned,
		Claim: idempotency.ClaimToken{
			ID: uuid.New(), Version: 1,
			Principal:   idempotency.Principal{OrgID: uuid.New(), AgentID: uuid.New()},
			Key:         "chat-key",
			RequestHash: HashRequestForTest("chat"),
		},
	}
}

func HashRequestForTest(s string) string { return idempotency.HashRequest([]byte(s)) }

func waitForChatBeats(t *testing.T, ledger *heartbeatChatLedger, want int) {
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

func eventIndex(events []string, target string) int {
	for i, event := range events {
		if event == target {
			return i
		}
	}
	return -1
}

func assertEventsBefore(t *testing.T, events []string, first, second string) {
	t.Helper()
	firstIdx := eventIndex(events, first)
	secondIdx := eventIndex(events, second)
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

func isReplayClaim(claim *Claim) bool {
	if claim == nil {
		return false
	}
	return claim.Replay
}

func assertNoLedgerActivity(t *testing.T, beats, finalized, released int) {
	t.Helper()
	counts := map[string]int{"beats": beats, "finalized": finalized, "released": released}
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

	events, beats, finalized, released := ledger.snapshot()
	if finalized != 1 || released != 0 {
		t.Fatalf("finalized=%d released=%d want finalize only", finalized, released)
	}
	assertEventsBefore(t, events, "heartbeat", "finalize")
	if claim.Heartbeat != nil {
		t.Fatal("heartbeat handle must be cleared after Finish")
	}
	time.Sleep(25 * time.Millisecond)
	_, after, _, _ := ledger.snapshot()
	if after != beats {
		t.Fatalf("heartbeats=%d after Finish, was %d", after, beats)
	}
}

func TestHeartbeat_ChatFastPathIssuesNoBeat(t *testing.T) {
	ledger := &heartbeatChatLedger{outcome: heartbeatOwnedOutcome()}
	id := durableChatID(t, ledger)
	id.HeartbeatInterval = time.Hour
	claim, _ := resolveOwnedChatClaim(t, id, ledger)
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))

	events, beats, finalized, _ := ledger.snapshot()
	if beats != 0 {
		t.Fatalf("heartbeats=%d want 0 on fast path", beats)
	}
	if finalized != 1 {
		t.Fatalf("finalized=%d want 1", finalized)
	}
	for _, event := range events {
		if event == "heartbeat" {
			t.Fatalf("events=%v unexpectedly include heartbeat", events)
		}
	}
	time.Sleep(15 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != 0 {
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
			_, beats, finalized, released := ledger.snapshot()
			assertNoLedgerActivity(t, beats, finalized, released)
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

	events, beats, finalized, released := ledger.snapshot()
	if released != 1 || finalized != 0 {
		t.Fatalf("released=%d finalized=%d want release only", released, finalized)
	}
	assertEventsBefore(t, events, "heartbeat", "release")
	time.Sleep(25 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != beats {
		t.Fatalf("heartbeats=%d after Abandon, was %d", after, beats)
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

	events, beats, _, released := ledger.snapshot()
	if released != 1 {
		t.Fatalf("released=%d want 1", released)
	}
	assertEventsBefore(t, events, "heartbeat", "release")
	time.Sleep(25 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != beats {
		t.Fatalf("heartbeats=%d after capped release, was %d", after, beats)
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
	_, beats, _, _ := ledger.snapshot()
	if beats != 1 {
		t.Fatalf("heartbeats=%d want 1 after lost claim", beats)
	}
	id.Finish(claim, http.StatusOK, []byte(`{"ok":true}`))
	events, afterFinish, finalized, _ := ledger.snapshot()
	if afterFinish != 1 {
		t.Fatalf("heartbeats=%d after Finish want 1", afterFinish)
	}
	if finalized != 1 {
		t.Fatalf("finalized=%d want 1", finalized)
	}
	assertEventsBefore(t, events, "heartbeat", "finalize")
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
	_, beats, _, released := ledger.snapshot()
	if released != 1 {
		t.Fatalf("released=%d want 1", released)
	}
	time.Sleep(25 * time.Millisecond)
	if _, after, _, _ := ledger.snapshot(); after != beats {
		t.Fatalf("heartbeats=%d after Abandon, was %d", after, beats)
	}
}
