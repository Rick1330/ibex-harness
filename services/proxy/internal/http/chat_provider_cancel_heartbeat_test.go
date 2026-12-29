package http

import (
	"context"
	"net/http"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/google/uuid"
)

type cancelBodyHeartbeatLedger struct {
	interval  time.Duration
	beats     atomic.Int32
	releases  atomic.Int32
	finalized atomic.Int32
	firstBeat chan struct{}
	once      sync.Once
}

func (l *cancelBodyHeartbeatLedger) Claim(ctx context.Context, p idempotency.Principal, key, hash string) (idempotency.ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, idempotency.ClaimRequest{Principal: p, Key: key, RequestHash: hash})
}

func (l *cancelBodyHeartbeatLedger) ClaimWithOperation(_ context.Context, request idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{Kind: idempotency.ClaimOwned, Claim: idempotency.ClaimToken{
		ID: uuid.New(), Principal: request.Principal, Key: request.Key, RequestHash: request.RequestHash, Version: 1,
	}}, nil
}

func (l *cancelBodyHeartbeatLedger) Finalize(context.Context, idempotency.ClaimToken, int, []byte) error {
	l.finalized.Add(1)
	return nil
}

func (l *cancelBodyHeartbeatLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.releases.Add(1)
	return nil
}

func (l *cancelBodyHeartbeatLedger) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	l.beats.Add(1)
	l.once.Do(func() { close(l.firstBeat) })
	return true, nil
}

func (l *cancelBodyHeartbeatLedger) HeartbeatInterval() time.Duration { return l.interval }

type canceledBodyReadCloser struct {
	firstBeat <-chan struct{}
}

func (b *canceledBodyReadCloser) Read([]byte) (int, error) {
	select {
	case <-b.firstBeat:
	case <-time.After(2 * time.Second):
	}
	return 0, context.Canceled
}

func (b *canceledBodyReadCloser) Close() error { return nil }

type canceledBodyProvider struct {
	name      string
	models    []string
	firstBeat <-chan struct{}
}

func (p *canceledBodyProvider) Complete(context.Context, provider.Request) (provider.Response, error) {
	return provider.Response{
		StatusCode: http.StatusOK,
		Body:       &canceledBodyReadCloser{firstBeat: p.firstBeat},
	}, nil
}

func (p *canceledBodyProvider) Name() string              { return p.name }
func (p *canceledBodyProvider) SupportedModels() []string { return p.models }

// TestUnit_ChatProviderFailure_CanceledBodyReadStopsHeartbeat covers the
// suppressed-failure path after the provider returned headers: the body read
// fails with context.Canceled, writeProviderFailure writes nothing, and the
// owned claim's heartbeat must still stop and release.
func TestUnit_ChatProviderFailure_CanceledBodyReadStopsHeartbeat(t *testing.T) {
	ledger := &cancelBodyHeartbeatLedger{
		interval:  5 * time.Millisecond,
		firstBeat: make(chan struct{}),
	}
	prov := &canceledBodyProvider{
		name: "openai", models: []string{"gpt-4o"}, firstBeat: ledger.firstBeat,
	}
	handler := durableLedgerRouter(t, ledger, prov)

	rec := postChat(t, handler, chatRequestOpts{
		body: chatBodyA, auth: true, agentID: testChatAgentID, idempotencyKey: "canceled-body-key",
	})
	if rec.Body.Len() != 0 {
		t.Fatalf("suppressed failure wrote body %q", rec.Body.String())
	}
	beatsAfter := ledger.beats.Load()
	if beatsAfter < 1 {
		t.Fatalf("heartbeats=%d want >=1 before cancellation", beatsAfter)
	}
	if releases := ledger.releases.Load(); releases != 1 {
		t.Fatalf("releases=%d want 1 on suppressed failure", releases)
	}
	time.Sleep(30 * time.Millisecond)
	if got := ledger.beats.Load(); got != beatsAfter {
		t.Fatalf("heartbeats=%d after response, was %d", got, beatsAfter)
	}
}
