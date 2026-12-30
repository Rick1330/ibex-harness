package http

import (
	"context"
	"net/http"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/billing"
	"github.com/Rick1330/ibex-harness/packages/budgetledger"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/provider"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	"github.com/google/uuid"
	"github.com/stretchr/testify/require"
)

const (
	responseBoundChatBody     = `{"model":"gpt-4o","messages":[{"role":"user","content":"hi"}]}`
	responseBoundStreamBody   = `{"model":"gpt-4o","messages":[{"role":"user","content":"hi"}],"stream":true}`
	responseBoundProviderBody = `{"id":"test","object":"chat.completion","choices":[{"index":0,"message":{"role":"assistant","content":"durable completion"},"finish_reason":"stop"}],"usage":{"prompt_tokens":11,"completion_tokens":7,"total_tokens":18}}`
)

// responseBoundSessionStore wraps the in-memory session store with the
// authoritative fence lookup the response-bound flow requires.
type responseBoundSessionStore struct {
	*memSessionStore
	fenceMu      sync.Mutex
	fenceCalls   int
	fenceErr     error
	invalidFence bool
	lastOrg      uuid.UUID
	lastSession  uuid.UUID
}

func newResponseBoundSessionStore() *responseBoundSessionStore {
	return &responseBoundSessionStore{memSessionStore: newMemSessionStore()}
}

func (s *responseBoundSessionStore) LookupEvidenceFence(
	_ context.Context,
	orgID, sessionID uuid.UUID,
) (pkgsession.EvidenceFence, error) {
	s.fenceMu.Lock()
	s.fenceCalls++
	s.lastOrg = orgID
	s.lastSession = sessionID
	err := s.fenceErr
	invalid := s.invalidFence
	s.fenceMu.Unlock()
	if err != nil {
		return pkgsession.EvidenceFence{}, err
	}
	if invalid {
		return pkgsession.EvidenceFence{
			ResourceType: "memory", ResourceID: sessionID, ResourceVersion: 1,
		}, nil
	}
	return pkgsession.EvidenceFence{
		ResourceType: "session", ResourceID: sessionID, ResourceVersion: 1,
	}, nil
}

func (s *responseBoundSessionStore) fenceCallCount() int {
	s.fenceMu.Lock()
	defer s.fenceMu.Unlock()
	return s.fenceCalls
}

func (s *responseBoundSessionStore) getCallCount() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.getCalls
}

func (s *responseBoundSessionStore) onlySessionID(t *testing.T) uuid.UUID {
	t.Helper()
	s.mu.Lock()
	defer s.mu.Unlock()
	require.Len(t, s.sessions, 1)
	for _, sess := range s.sessions {
		return sess.ID
	}
	return uuid.Nil
}

// responseBoundEvidenceStore is a test double for PersistRun with optional
// failure and context-blocking behavior.
type responseBoundEvidenceStore struct {
	mu             sync.Mutex
	calls          int
	last           evidenceoutbox.RunInput
	err            error
	blockOnContext bool
	started        chan struct{}
	startOnce      sync.Once
}

func (s *responseBoundEvidenceStore) PersistRun(
	ctx context.Context,
	in evidenceoutbox.RunInput,
) (evidenceoutbox.PersistResult, error) {
	s.mu.Lock()
	s.calls++
	s.last = in
	err := s.err
	block := s.blockOnContext
	started := s.started
	s.mu.Unlock()
	if started != nil {
		s.startOnce.Do(func() { close(started) })
	}
	if block {
		<-ctx.Done()
		return evidenceoutbox.PersistResult{}, ctx.Err()
	}
	if err != nil {
		return evidenceoutbox.PersistResult{}, err
	}
	return evidenceoutbox.PersistResult{
		RunID: uuid.New(), OutboxIDs: []uuid.UUID{uuid.New()}, AggregateID: in.TraceID,
	}, nil
}

func (s *responseBoundEvidenceStore) callCount() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.calls
}

func (s *responseBoundEvidenceStore) lastInput(t *testing.T) evidenceoutbox.RunInput {
	t.Helper()
	s.mu.Lock()
	defer s.mu.Unlock()
	require.Positive(t, s.calls, "expected at least one evidence persist")
	return s.last
}

// observedIdempotencyStore records claim/commit/release transitions around the
// real Redis store so tests can assert the idempotency contract.
type observedIdempotencyStore struct {
	inner    idempotency.Store
	mu       sync.Mutex
	claims   int
	commits  int
	releases int
}

func (s *observedIdempotencyStore) record(counter *int) {
	s.mu.Lock()
	(*counter)++
	s.mu.Unlock()
}

func (s *observedIdempotencyStore) Claim(
	ctx context.Context,
	tok idempotency.Token,
	fp idempotency.Fingerprint,
) (idempotency.Outcome, error) {
	s.record(&s.claims)
	return s.inner.Claim(ctx, tok, fp)
}

func (s *observedIdempotencyStore) Commit(
	ctx context.Context,
	tok idempotency.Token,
	rec idempotency.Record,
) error {
	s.record(&s.commits)
	return s.inner.Commit(ctx, tok, rec)
}

func (s *observedIdempotencyStore) Release(
	ctx context.Context,
	tok idempotency.Token,
	fp idempotency.Fingerprint,
) error {
	s.record(&s.releases)
	return s.inner.Release(ctx, tok, fp)
}

func (s *observedIdempotencyStore) counts() (claims, commits, releases int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.claims, s.commits, s.releases
}

func newObservedIdempotencyStore(t *testing.T) *observedIdempotencyStore {
	t.Helper()
	inner, _ := testRedisIdempotencyStore(t)
	return &observedIdempotencyStore{inner: inner}
}

func responseBoundConfig(timeout time.Duration) config.Config {
	cfg := chatTestConfig()
	cfg.EvidenceMode = config.EvidenceModeResponseBound
	cfg.EvidenceTimeout = timeout
	cfg.IdempotencyTTL = time.Hour
	cfg.IdempotencyRedisTimeout = time.Second
	return cfg
}

func responseBoundCard() billing.CardVersion {
	return billing.CardVersion{
		Version: "1",
		Prices: []billing.PriceRow{
			{Provider: "openai", ModelPattern: "gpt-4o*", InputCentsPer1k: 100, OutputCentsPer1k: 200},
			{Provider: "anthropic", ModelPattern: "claude-*", InputCentsPer1k: 100, OutputCentsPer1k: 200},
		},
	}
}

func responseBoundBudgetSnapshot() billing.BudgetSnapshot {
	return billing.BudgetSnapshot{
		HasHardCap: true, CapCents: 10_000, SpentCents: 100,
		EnforcementMode: billing.EnforcementHardCap, PublishedCard: responseBoundCard(),
	}
}

func newResponseBoundBudget(t *testing.T) (*billing.Cache, *fakeBudgetLedger) {
	t.Helper()
	ledger := &fakeBudgetLedger{claimOut: budgetledger.ClaimOutcome{
		Kind:        budgetledger.ClaimOwned,
		Reservation: budgetledger.Reservation{ID: uuid.New(), Key: "chat:req", Version: 1},
	}}
	cache := newBudgetCache(t, stubBudgetLoader{snap: responseBoundBudgetSnapshot()})
	return cache, ledger
}

func responseBoundRouter(
	t *testing.T,
	cfg config.Config,
	prov provider.Provider,
	configure func(*RouterDeps),
) http.Handler {
	t.Helper()
	var registry *provider.Registry
	if prov != nil {
		reg, err := provider.NewRegistry(provider.BuiltInCapabilityCatalog(), prov)
		require.NoError(t, err)
		registry = reg
	}
	return mustNewRouter(t, mergeRouterDeps(defaultChatRouterDeps(t), func(d *RouterDeps) {
		d.Config = cfg
		if registry != nil {
			d.ProviderRegistry = registry
		}
		if configure != nil {
			configure(d)
		}
	}))
}

func responseBoundRequest(key string) chatRequestOpts {
	return chatRequestOpts{
		body: responseBoundChatBody, auth: true, agentID: testChatAgentID,
		idempotencyKey: key,
	}
}
