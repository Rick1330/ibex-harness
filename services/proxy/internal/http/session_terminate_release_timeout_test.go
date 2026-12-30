package http

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/session"
	"github.com/google/uuid"
)

type blockingReleaseLedger struct {
	interval   time.Duration
	releases   atomic.Int32
	releaseErr atomic.Value // error
}

func (l *blockingReleaseLedger) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (l *blockingReleaseLedger) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{
		ID: uuid.New(), Principal: request.Principal, Key: request.Key, RequestHash: request.RequestHash, Version: 1,
	}}, nil
}

func (l *blockingReleaseLedger) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	return nil
}

func (l *blockingReleaseLedger) Release(ctx context.Context, _ idempotency.ClaimToken) error {
	l.releases.Add(1)
	select {
	case <-ctx.Done():
		err := ctx.Err()
		l.releaseErr.Store(err)
		return err
	case <-time.After(2 * time.Second):
		err := errors.New("release blocked without deadline")
		l.releaseErr.Store(err)
		return err
	}
}

func (l *blockingReleaseLedger) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	return true, nil
}

func (l *blockingReleaseLedger) HeartbeatInterval() time.Duration { return l.interval }

// TestSessionTerminateReleaseTimeoutPreservesResponse pins that a hung ledger
// release cannot hang the terminate handler: the detached release is bounded,
// the original HTTP failure response survives, and the release receives a
// deadline on its context.
func TestSessionTerminateReleaseTimeoutPreservesResponse(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	store := &heartbeatTerminateStore{result: session.CompleteNotFound}
	ledger := &blockingReleaseLedger{interval: time.Hour}
	h := newHeartbeatTerminateHandler(t, ledger, store, "release-timeout")
	h.releaseTimeout = 25 * time.Millisecond

	start := time.Now()
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, terminateHeartbeatRequest(t, org, agent, "release-timeout-key"))
	elapsed := time.Since(start)

	if rec.Code != http.StatusNotFound {
		t.Fatalf("status=%d want 404 body=%s", rec.Code, rec.Body.String())
	}
	if elapsed > time.Second {
		t.Fatalf("handler took %s; release timeout was not enforced", elapsed)
	}
	if releases := ledger.releases.Load(); releases != 1 {
		t.Fatalf("releases=%d want 1", releases)
	}
	raw := ledger.releaseErr.Load()
	if raw == nil {
		t.Fatal("release did not run to completion")
	}
	if err, ok := raw.(error); !ok || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("release error=%v want context.DeadlineExceeded", raw)
	}
}
