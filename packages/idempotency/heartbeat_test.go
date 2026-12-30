package idempotency

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/google/uuid"
)

type heartbeatLedger struct {
	calls atomic.Int32
	fn    func(context.Context, ClaimToken) (bool, error)
}

func (l *heartbeatLedger) Claim(ctx context.Context, p Principal, key, requestHash string) (ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, ClaimRequest{Principal: p, Key: key, RequestHash: requestHash})
}

func (l *heartbeatLedger) ClaimWithOperation(context.Context, ClaimRequest) (ClaimOutcome, error) {
	return ClaimOutcome{}, nil
}

func (l *heartbeatLedger) Finalize(context.Context, ClaimToken, int, []byte) error { return nil }

func (l *heartbeatLedger) Release(context.Context, ClaimToken) error { return nil }

func (l *heartbeatLedger) Heartbeat(ctx context.Context, claim ClaimToken) (bool, error) {
	l.calls.Add(1)
	if l.fn != nil {
		return l.fn(ctx, claim)
	}
	return true, nil
}

type intervalHeartbeatLedger struct {
	heartbeatLedger
	interval time.Duration
}

func (l *intervalHeartbeatLedger) HeartbeatInterval() time.Duration { return l.interval }

func testHeartbeatClaim() ClaimToken {
	return ClaimToken{
		ID:          uuid.New(),
		Principal:   Principal{OrgID: uuid.New(), AgentID: uuid.New()},
		Key:         "heartbeat-key",
		RequestHash: HashRequest([]byte("heartbeat-body")),
		Version:     1,
	}
}

func TestHeartbeat_NormalizeOptions(t *testing.T) {
	provider := &intervalHeartbeatLedger{interval: 90 * time.Second}
	opts := normalizeHeartbeatOptions(HeartbeatOptions{Ledger: provider})
	if opts.Interval != 90*time.Second || opts.Timeout != 2*time.Second {
		t.Fatalf("provider defaults interval=%v timeout=%v", opts.Interval, opts.Timeout)
	}

	zeroProvider := &intervalHeartbeatLedger{}
	opts = normalizeHeartbeatOptions(HeartbeatOptions{Ledger: zeroProvider})
	wantDefault := HeartbeatIntervalForLease(defaultLedgerLease)
	if opts.Interval != wantDefault {
		t.Fatalf("zero provider interval=%v want %v", opts.Interval, wantDefault)
	}

	opts = normalizeHeartbeatOptions(HeartbeatOptions{Ledger: &heartbeatLedger{}})
	if opts.Interval != wantDefault {
		t.Fatalf("non-provider interval=%v want %v", opts.Interval, wantDefault)
	}

	opts = normalizeHeartbeatOptions(HeartbeatOptions{Interval: 500 * time.Millisecond})
	if opts.Timeout != 500*time.Millisecond {
		t.Fatalf("short interval timeout=%v want 500ms", opts.Timeout)
	}
}

func TestHeartbeat_NilParentAndStoppedHandle(t *testing.T) {
	var nilCtx context.Context
	h := StartHeartbeat(nilCtx, HeartbeatOptions{
		Ledger: &heartbeatLedger{}, Claim: testHeartbeatClaim(), Interval: time.Hour,
	})
	h.Stop()

	stopped := &LeaseHeartbeat{stopped: true}
	stopped.beat(context.Background())
}

func TestHeartbeat_RecordOutcomeCallsOnLostOnce(t *testing.T) {
	called := 0
	h := &LeaseHeartbeat{opts: HeartbeatOptions{OnLost: func() { called++ }}}
	_, _, onLost := h.recordOutcome(false, nil)
	if onLost == nil {
		t.Fatal("first lost outcome should return OnLost")
	}
	onLost()
	_, _, second := h.recordOutcome(false, nil)
	if second != nil || called != 1 {
		t.Fatalf("second lost outcome callbackNonNil=%t calls=%d", second != nil, called)
	}
}

func waitFor(t *testing.T, ch <-chan struct{}, desc string) {
	t.Helper()
	select {
	case <-ch:
	case <-time.After(2 * time.Second):
		t.Fatalf("timed out waiting for %s", desc)
	}
}

type heartbeatStopCase struct {
	interval time.Duration
	preStop  time.Duration
	postStop time.Duration
	stops    int
	want     string
}

func runHeartbeatStopSuppressesCalls(t *testing.T, tc heartbeatStopCase) {
	t.Helper()
	ledger := &heartbeatLedger{}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: tc.interval,
	})
	time.Sleep(tc.preStop)
	for i := 0; i < tc.stops; i++ {
		h.Stop()
	}
	time.Sleep(tc.postStop)
	if got := ledger.calls.Load(); got != 0 {
		t.Fatalf("heartbeat calls=%d want 0 %s", got, tc.want)
	}
}

func TestHeartbeat_NoBeatBeforeInterval(t *testing.T) {
	runHeartbeatStopSuppressesCalls(t, heartbeatStopCase{
		interval: 100 * time.Millisecond, preStop: 15 * time.Millisecond, stops: 1, want: "before interval",
	})
}

func TestHeartbeat_BeatsAfterInterval(t *testing.T) {
	called := make(chan struct{}, 1)
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		select {
		case called <- struct{}{}:
		default:
		}
		return true, nil
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
	})
	defer h.Stop()
	waitFor(t, called, "first heartbeat")
}

func TestHeartbeat_StopDrainsInFlightAndSuppressesCallbacks(t *testing.T) {
	started := make(chan struct{})
	release := make(chan struct{})
	ctxCanceled := make(chan struct{})
	var returned atomic.Bool
	var onErrorCalls, onLostCalls atomic.Int32
	ledger := &heartbeatLedger{fn: func(ctx context.Context, _ ClaimToken) (bool, error) {
		close(started)
		go func() {
			<-ctx.Done()
			close(ctxCanceled)
		}()
		<-release
		returned.Store(true)
		return false, errors.New("canceled during stop")
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
		OnError: func(error) { onErrorCalls.Add(1) },
		OnLost:  func() { onLostCalls.Add(1) },
	})
	waitFor(t, started, "in-flight heartbeat")
	stopped := make(chan struct{})
	go func() {
		h.Stop()
		close(stopped)
	}()
	waitFor(t, ctxCanceled, "in-flight context cancellation")
	select {
	case <-stopped:
		t.Fatal("Stop returned before the in-flight beat finished")
	case <-time.After(20 * time.Millisecond):
	}
	close(release)
	waitFor(t, stopped, "Stop draining")
	if !returned.Load() {
		t.Fatal("in-flight beat did not finish before Stop returned")
	}
	time.Sleep(25 * time.Millisecond)
	if got := ledger.calls.Load(); got != 1 {
		t.Fatalf("heartbeat calls=%d want 1 after Stop", got)
	}
	if onErrorCalls.Load() != 0 || onLostCalls.Load() != 0 {
		t.Fatalf("callbacks after Stop: onError=%d onLost=%d", onErrorCalls.Load(), onLostCalls.Load())
	}
}

func TestHeartbeat_StopBeforeFirstTimerAndIdempotent(t *testing.T) {
	runHeartbeatStopSuppressesCalls(t, heartbeatStopCase{
		interval: 5 * time.Millisecond, postStop: 20 * time.Millisecond, stops: 2, want: "after early Stop",
	})
}

func TestHeartbeat_DetachedContextSurvivesParentCancel(t *testing.T) {
	type key struct{}
	parent, cancel := context.WithCancel(context.WithValue(context.Background(), key{}, "value"))
	cancel()
	called := make(chan struct{}, 1)
	var mu sync.Mutex
	var gotValue any
	var gotErr error
	recorded := false
	ledger := &heartbeatLedger{fn: func(ctx context.Context, _ ClaimToken) (bool, error) {
		mu.Lock()
		if !recorded {
			recorded = true
			gotValue = ctx.Value(key{})
			gotErr = ctx.Err()
		}
		mu.Unlock()
		select {
		case called <- struct{}{}:
		default:
		}
		return true, nil
	}}
	h := StartHeartbeat(parent, HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
	})
	defer h.Stop()
	waitFor(t, called, "detached heartbeat")
	mu.Lock()
	v, err := gotValue, gotErr
	mu.Unlock()
	if v != "value" {
		t.Fatalf("heartbeat ctx value=%v want value", v)
	}
	if err != nil {
		t.Fatalf("heartbeat ctx canceled with parent: %v", err)
	}
}

func TestHeartbeat_ErrorContinuesAndCallsOnError(t *testing.T) {
	var calls atomic.Int32
	twoCalls := make(chan struct{})
	var onErrorCalls, onLostCalls atomic.Int32
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		if calls.Add(1) >= 2 {
			select {
			case <-twoCalls:
			default:
				close(twoCalls)
			}
		}
		return false, errors.New("temporary failure")
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
		OnError: func(error) { onErrorCalls.Add(1) },
		OnLost:  func() { onLostCalls.Add(1) },
	})
	defer h.Stop()
	waitFor(t, twoCalls, "second heartbeat after error")
	if onErrorCalls.Load() < 1 {
		t.Fatalf("onError calls=%d want >=1", onErrorCalls.Load())
	}
	if onLostCalls.Load() != 0 {
		t.Fatalf("onLost calls=%d want 0 on error", onLostCalls.Load())
	}
}

func TestHeartbeat_LostCallsOnLostOnceAndStops(t *testing.T) {
	lostCh := make(chan struct{})
	var onLostCalls atomic.Int32
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		return false, nil
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
		OnLost: func() {
			onLostCalls.Add(1)
			select {
			case <-lostCh:
			default:
				close(lostCh)
			}
		},
	})
	waitFor(t, lostCh, "onLost")
	time.Sleep(30 * time.Millisecond)
	h.Stop()
	if got := onLostCalls.Load(); got != 1 {
		t.Fatalf("onLost calls=%d want 1", got)
	}
	if got := ledger.calls.Load(); got != 1 {
		t.Fatalf("heartbeat calls=%d want 1 after lost", got)
	}
}

func TestHeartbeat_NilLedgerOrClaimIsNoop(t *testing.T) {
	var calls atomic.Int32
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		calls.Add(1)
		return false, nil
	}}
	noops := []*LeaseHeartbeat{
		StartHeartbeat(context.Background(), HeartbeatOptions{Ledger: nil, Claim: testHeartbeatClaim(), Interval: time.Millisecond}),
		StartHeartbeat(context.Background(), HeartbeatOptions{Ledger: ledger, Claim: ClaimToken{}, Interval: time.Millisecond}),
	}
	time.Sleep(20 * time.Millisecond)
	for _, h := range noops {
		h.Stop()
		h.Stop()
	}
	if calls.Load() != 0 {
		t.Fatalf("no-op heartbeat calls=%d want 0", calls.Load())
	}
	var nilHandle *LeaseHeartbeat
	nilHandle.Stop()
}

func TestHeartbeat_NilCallbacksDoNotPanic(t *testing.T) {
	// Error path with nil OnError.
	first := make(chan struct{})
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		select {
		case <-first:
		default:
			close(first)
		}
		return false, errors.New("boom")
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
	})
	waitFor(t, first, "error without callback")
	h.Stop()

	// False path with nil OnLost.
	second := make(chan struct{})
	ledger2 := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		select {
		case <-second:
		default:
			close(second)
		}
		return false, nil
	}}
	h2 := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger2, Claim: testHeartbeatClaim(), Interval: 5 * time.Millisecond,
	})
	waitFor(t, second, "lost without callback")
	h2.Stop()
}

func TestHeartbeat_ConcurrentStopRaceSafe(t *testing.T) {
	var callbacks atomic.Int32
	ledger := &heartbeatLedger{fn: func(context.Context, ClaimToken) (bool, error) {
		return true, nil
	}}
	h := StartHeartbeat(context.Background(), HeartbeatOptions{
		Ledger: ledger, Claim: testHeartbeatClaim(), Interval: time.Millisecond,
		OnError: func(error) { callbacks.Add(1) },
		OnLost:  func() { callbacks.Add(1) },
	})
	time.Sleep(10 * time.Millisecond)
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			h.Stop()
		}()
	}
	wg.Wait()
	afterStop := ledger.calls.Load()
	time.Sleep(20 * time.Millisecond)
	if got := ledger.calls.Load(); got != afterStop {
		t.Fatalf("heartbeat calls=%d after Stop, was %d", got, afterStop)
	}
}

// BenchmarkHeartbeatFastPath measures the common case: an owned request that
// finishes before the first renewal timer fires. StartHeartbeat schedules a
// timer and Stop cancels it; no goroutine or ledger heartbeat call is issued.
func BenchmarkHeartbeatFastPath(b *testing.B) {
	ledger := &heartbeatLedger{}
	claim := testHeartbeatClaim()
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		h := StartHeartbeat(context.Background(), HeartbeatOptions{
			Ledger: ledger, Claim: claim, Interval: time.Hour,
		})
		h.Stop()
	}
	b.StopTimer()
	if got := ledger.calls.Load(); got != 0 {
		b.Fatalf("heartbeat calls=%d want 0 on fast path", got)
	}
}

func TestHeartbeatIntervalForLeaseDefaults(t *testing.T) {
	cases := []struct {
		name  string
		lease time.Duration
		want  time.Duration
	}{
		{name: "zero lease uses default", lease: 0, want: 40 * time.Second},
		{name: "negative lease uses default", lease: -time.Second, want: 40 * time.Second},
		{name: "short lease floors at one second", lease: 150 * time.Millisecond, want: time.Second},
		{name: "nine seconds", lease: 9 * time.Second, want: 3 * time.Second},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := HeartbeatIntervalForLease(tc.lease); got != tc.want {
				t.Fatalf("HeartbeatIntervalForLease(%s)=%s want %s", tc.lease, got, tc.want)
			}
		})
	}
}

func TestPostgresLedger_LeaseAndHeartbeatInterval(t *testing.T) {
	cases := []struct {
		name         string
		lease        time.Duration
		wantLease    time.Duration
		wantInterval time.Duration
	}{
		{name: "default two minutes", lease: 0, wantLease: 2 * time.Minute, wantInterval: 40 * time.Second},
		{name: "two minutes", lease: 2 * time.Minute, wantLease: 2 * time.Minute, wantInterval: 40 * time.Second},
		{name: "minimum one second", lease: 150 * time.Millisecond, wantLease: 150 * time.Millisecond, wantInterval: time.Second},
		{name: "nine seconds", lease: 9 * time.Second, wantLease: 9 * time.Second, wantInterval: 3 * time.Second},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			l := &PostgresLedger{lease: tc.lease}
			if got := l.LeaseDuration(); got != tc.wantLease {
				t.Fatalf("LeaseDuration=%s want %s", got, tc.wantLease)
			}
			if got := l.HeartbeatInterval(); got != tc.wantInterval {
				t.Fatalf("HeartbeatInterval=%s want %s", got, tc.wantInterval)
			}
		})
	}
	var zero *PostgresLedger
	if got := zero.LeaseDuration(); got != 2*time.Minute {
		t.Fatalf("nil LeaseDuration=%s", got)
	}
	if got := zero.HeartbeatInterval(); got != 40*time.Second {
		t.Fatalf("nil HeartbeatInterval=%s", got)
	}
}
