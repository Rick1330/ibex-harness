package idempotency

import (
	"context"
	"sync"
	"time"

	"github.com/google/uuid"
)

// HeartbeatOptions configures a claim-lease heartbeat. Interval is the delay
// between beats; zero derives it from the ledger (or the default lease).
// Timeout bounds one heartbeat attempt; zero uses min(interval, 2s).
type HeartbeatOptions struct {
	Ledger   Ledger
	Claim    ClaimToken
	Interval time.Duration
	Timeout  time.Duration
	OnError  func(error)
	OnLost   func()
}

type heartbeatIntervalProvider interface {
	HeartbeatInterval() time.Duration
}

func normalizeHeartbeatOptions(opts HeartbeatOptions) HeartbeatOptions {
	if opts.Interval <= 0 {
		opts.Interval = ledgerHeartbeatInterval(opts.Ledger)
	}
	if opts.Timeout <= 0 {
		opts.Timeout = minHeartbeatTimeout(opts.Interval)
	}
	return opts
}

func ledgerHeartbeatInterval(ledger Ledger) time.Duration {
	p, ok := ledger.(heartbeatIntervalProvider)
	if !ok {
		return HeartbeatIntervalForLease(defaultLedgerLease)
	}
	if interval := p.HeartbeatInterval(); interval > 0 {
		return interval
	}
	return HeartbeatIntervalForLease(defaultLedgerLease)
}

func minHeartbeatTimeout(interval time.Duration) time.Duration {
	if interval > 2*time.Second {
		return 2 * time.Second
	}
	return interval
}

// LeaseHeartbeat renews an owned ledger claim's lease until Stop. It is timer
// driven: a request that finishes before Interval issues no heartbeat query and
// starts no goroutine.
type LeaseHeartbeat struct {
	mu        sync.Mutex
	stopped   bool
	lost      bool
	timer     *time.Timer
	runCancel context.CancelFunc
	wg        sync.WaitGroup
	opts      HeartbeatOptions
	beatFn    func()
}

// StartHeartbeat schedules lease renewal for opts.Claim. A nil ledger or empty
// claim returns a stopped no-op handle. The parent is detached for each beat so
// a cancelled request still lets an in-flight renewal finish or be cancelled by
// Stop; its values (request id, trace context) are preserved.
func StartHeartbeat(parent context.Context, opts HeartbeatOptions) *LeaseHeartbeat {
	if opts.Ledger == nil || opts.Claim.ID == uuid.Nil {
		return &LeaseHeartbeat{stopped: true}
	}
	if parent == nil {
		parent = context.Background()
	}
	opts = normalizeHeartbeatOptions(opts)
	runCtx, runCancel := context.WithCancel(context.WithoutCancel(parent))
	h := &LeaseHeartbeat{runCancel: runCancel, opts: opts}
	h.beatFn = func() { h.beat(runCtx) }
	h.mu.Lock()
	h.timer = time.AfterFunc(opts.Interval, h.beatFn)
	h.mu.Unlock()
	return h
}

func (h *LeaseHeartbeat) beat(ctx context.Context) {
	if !h.beginBeat() {
		return
	}
	defer h.wg.Done()

	ok, err := h.sendHeartbeat(ctx)
	stopped, onError, onLost := h.recordOutcome(ok, err)
	runHeartbeatCallbacks(err, onError, onLost)
	if shouldStopBeat(stopped, ok, err) {
		return
	}
	h.reschedule()
}

func (h *LeaseHeartbeat) beginBeat() bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.stopped {
		return false
	}
	h.wg.Add(1)
	return true
}

func (h *LeaseHeartbeat) sendHeartbeat(ctx context.Context) (bool, error) {
	attemptCtx, cancel := context.WithTimeout(ctx, h.opts.Timeout)
	defer cancel()
	return h.opts.Ledger.Heartbeat(attemptCtx, h.opts.Claim)
}

func (h *LeaseHeartbeat) recordOutcome(ok bool, err error) (bool, func(error), func()) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.stopped {
		return true, nil, nil
	}
	if err != nil {
		return false, h.opts.OnError, nil
	}
	if ok {
		return false, nil, nil
	}
	if h.lost {
		return false, nil, nil
	}
	h.lost = true
	return false, nil, h.opts.OnLost
}

func runHeartbeatCallbacks(err error, onError func(error), onLost func()) {
	if onError != nil {
		onError(err)
	}
	if onLost != nil {
		onLost()
	}
}

func shouldStopBeat(stopped, ok bool, err error) bool {
	if stopped {
		return true
	}
	if err != nil {
		return false
	}
	return !ok
}

func (h *LeaseHeartbeat) reschedule() {
	h.mu.Lock()
	defer h.mu.Unlock()
	if !h.stopped {
		h.timer = time.AfterFunc(h.opts.Interval, h.beatFn)
	}
}

// Stop cancels any in-flight heartbeat, prevents rescheduling, and waits until
// no beat can write or invoke a callback. It is idempotent and safe to call at
// any time, including before the first timer fires or concurrently with a beat.
func (h *LeaseHeartbeat) Stop() {
	if h == nil {
		return
	}
	h.mu.Lock()
	if !h.stopped {
		h.stopped = true
		if h.timer != nil {
			h.timer.Stop()
			h.timer = nil
		}
		if h.runCancel != nil {
			h.runCancel()
		}
	}
	h.mu.Unlock()
	h.wg.Wait()
}
