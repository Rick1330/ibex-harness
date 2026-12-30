package http

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/contextclient"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	httpchat "github.com/Rick1330/ibex-harness/services/proxy/internal/http/chat"
	httpsession "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/google/uuid"
	"github.com/stretchr/testify/require"
)

func TestUnit_ResponseBound_StreamingRejectedBeforeProviderOrEvidence(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{}
	idem := newObservedIdempotencyStore(t)
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}}
	handler := responseBoundRouter(t, responseBoundConfig(500*time.Millisecond), prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
		d.IdempotencyStore = idem
	})

	rec := postChat(t, handler, chatRequestOpts{
		body: responseBoundStreamBody, auth: true, agentID: testChatAgentID,
		idempotencyKey: "stream-key",
	})

	require.Equal(t, http.StatusBadRequest, rec.Code)
	body := rec.Body.String()
	require.Contains(t, body, "VALIDATION_ERROR")
	require.Contains(t, body, `"field":"stream"`)
	require.Contains(t, body, `"code":"UNSUPPORTED"`)
	require.Contains(t, body, "stream=true is not supported when response-bound evidence mode is enabled")
	require.EqualValues(t, 0, prov.calls.Load())
	require.Equal(t, 0, evidence.callCount())
	require.Equal(t, 0, store.getCallCount())
	claims, commits, releases := idem.counts()
	require.Zero(t, claims)
	require.Zero(t, commits)
	require.Zero(t, releases)
}

func TestUnit_ResponseBound_PreflightFailuresFailClosedBeforeProvider(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name            string
		missingEvidence bool
		setupStore      func(*responseBoundSessionStore)
		wantFenceCalls  int
	}{
		{
			name: "no durable session",
			setupStore: func(s *responseBoundSessionStore) {
				s.getErr = errors.New("db down")
			},
			wantFenceCalls: 0,
		},
		{
			name:           "fence lookup error",
			setupStore:     func(s *responseBoundSessionStore) { s.fenceErr = errors.New("db down") },
			wantFenceCalls: 1,
		},
		{
			name:           "invalid fence",
			setupStore:     func(s *responseBoundSessionStore) { s.invalidFence = true },
			wantFenceCalls: 1,
		},
		{
			name:            "missing evidence store",
			missingEvidence: true,
			wantFenceCalls:  0,
		},
	}
	for _, tc := range cases {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			store := newResponseBoundSessionStore()
			if tc.setupStore != nil {
				tc.setupStore(store)
			}
			evidence := &responseBoundEvidenceStore{}
			idem := newObservedIdempotencyStore(t)
			prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}}
			budgetCache, ledger := newResponseBoundBudget(t)
			handler := responseBoundRouter(t, responseBoundConfig(300*time.Millisecond), prov, func(d *RouterDeps) {
				d.SessionStore = store
				if !tc.missingEvidence {
					d.EvidenceStore = evidence
				}
				d.IdempotencyStore = idem
				d.BudgetCache = budgetCache
				d.BudgetLedger = ledger
			})

			rec := postChat(t, handler, responseBoundRequest("preflight-key"))

			require.Equal(t, http.StatusServiceUnavailable, rec.Code)
			require.Contains(t, rec.Body.String(), "EVIDENCE_UNAVAILABLE")
			require.Contains(t, rec.Body.String(), "Evidence is temporarily unavailable")
			require.EqualValues(t, 0, prov.calls.Load())
			require.Equal(t, 0, evidence.callCount())
			require.Equal(t, tc.wantFenceCalls, store.fenceCallCount())
			claims, commits, releases := idem.counts()
			require.Equal(t, 1, claims)
			require.Equal(t, 0, commits)
			require.Equal(t, 1, releases, "pre-provider failure must release the pending claim")
			require.Empty(t, ledger.claims)
			require.Empty(t, ledger.finalized)
			require.Empty(t, ledger.releases)
			require.NotEmpty(t, rec.Header().Get(httpsession.HeaderSessionID))
		})
	}
}

func TestUnit_ResponseBound_Durable200AcknowledgesAndReplays(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{}
	idem := newObservedIdempotencyStore(t)
	tw := &recordingTraceWriter{}
	assembler := &fakeContextAssembler{result: contextclient.AssembleResult{
		AssembledContext: "assembled", TokensUsed: 5, MemoriesIncluded: 1,
	}}
	budgetCache, ledger := newResponseBoundBudget(t)
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}, body: responseBoundProviderBody}
	cfg := responseBoundConfig(500 * time.Millisecond)
	cfg.ContextEnabled = true
	handler := responseBoundRouter(t, cfg, prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
		d.IdempotencyStore = idem
		d.TraceWriter = tw
		d.ContextClient = assembler
		d.BudgetCache = budgetCache
		d.BudgetLedger = ledger
	})

	rec := postChat(t, handler, responseBoundRequest("rb-durable-key"))

	require.Equal(t, http.StatusOK, rec.Code)
	require.Contains(t, rec.Body.String(), "durable completion")
	require.Equal(t, "application/json", rec.Header().Get("Content-Type"))
	require.NotEmpty(t, rec.Header().Get(httpsession.HeaderSessionID))
	assertContextHeaders(t, rec.Header(), wantContextHeaders{memories: "1", tokens: "5", fallback: "false"})
	require.EqualValues(t, 1, prov.calls.Load())
	require.Equal(t, 1, evidence.callCount())
	in := evidence.lastInput(t)
	orgID := uuid.MustParse(testChatOrgID)
	agentID := uuid.MustParse(testChatAgentID)
	require.Equal(t, orgID, in.OrgID)
	require.NotNil(t, in.AgentID)
	require.Equal(t, agentID, *in.AgentID)
	require.NotNil(t, in.SessionID)
	require.Equal(t, store.onlySessionID(t), *in.SessionID)
	require.Equal(t, rec.Header().Get("X-Request-ID"), in.RequestID)
	require.Len(t, in.TraceID, 32)
	require.Equal(t, rec.Header().Get("X-Trace-ID"), in.TraceID)
	require.Nil(t, in.CheckpointID, "checkpoint remains post-response and is not required for the ack")
	require.Equal(t, "gpt-4o", in.ModelID)
	require.NotNil(t, in.TokenUsage)
	require.EqualValues(t, 11, in.TokenUsage.InputTokens)
	require.EqualValues(t, 7, in.TokenUsage.OutputTokens)
	claims, commits, releases := idem.counts()
	require.Equal(t, 1, claims)
	require.Equal(t, 1, commits)
	require.Equal(t, 0, releases)
	require.Len(t, ledger.claims, 1)
	require.Len(t, ledger.finalized, 1)
	require.Empty(t, ledger.releases)
	require.EqualValues(t, 1, tw.writes.Load())
	lastTrace, ok := tw.last()
	require.True(t, ok)
	require.EqualValues(t, http.StatusOK, lastTrace.StatusCode)
	require.True(t, lastTrace.IsComplete)
	require.Equal(t, 1, store.appendCount())
	require.Equal(t, 1, evidence.callCount(), "post-response job must not persist evidence a second time")

	replay := postChat(t, handler, responseBoundRequest("rb-durable-key"))
	require.Equal(t, http.StatusOK, replay.Code)
	require.Equal(t, rec.Body.String(), replay.Body.String())
	require.NotContains(t, replay.Body.String(), "IBEX-EVIDENCE-CERTIFIED")
	require.EqualValues(t, 1, prov.calls.Load(), "replay must not call the provider again")
	require.Equal(t, 1, evidence.callCount(), "replay must not persist evidence again")
	claims, commits, releases = idem.counts()
	require.Equal(t, 2, claims)
	require.Equal(t, 1, commits)
	require.Equal(t, 0, releases)
	require.Len(t, ledger.finalized, 1)
	require.Equal(t, 1, store.appendCount())
	require.EqualValues(t, 1, tw.writes.Load())
}

func TestUnit_ResponseBound_Durable200KeepsFallbackHeaders(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{}
	primary, fallback, modelRouter := openAIFallbackFixture(
		[]string{fallbackModelClaudeSonnet}, pe5xx("openai", http.StatusServiceUnavailable),
	)
	reg, err := provider.NewRegistry(provider.BuiltInCapabilityCatalog(), primary, fallback)
	require.NoError(t, err)
	cfg := responseBoundConfig(500 * time.Millisecond)
	cfg.MaxFallbackDepth = 1
	handler := mustNewRouter(t, mergeRouterDeps(defaultChatRouterDeps(t), func(d *RouterDeps) {
		d.Config = cfg
		d.Validator = &chatMockValidator{res: &auth.ValidateResult{
			OrgID: uuid.MustParse(testChatOrgID), Permissions: permissions.ProxyChatCompletion,
		}}
		d.ProviderRegistry = reg
		d.ModelRouter = modelRouter
		d.SessionStore = store
		d.EvidenceStore = evidence
	}))

	rec := postChat(t, handler, chatRequestOpts{
		body: responseBoundChatBody, auth: true, agentID: testChatAgentID,
	})

	require.Equal(t, http.StatusOK, rec.Code)
	require.Equal(t, "true", rec.Header().Get(headerIBEXProviderFallback))
	require.Equal(t, fallbackModelClaudeSonnet, rec.Header().Get(headerIBEXProviderUsed))
	require.NotEmpty(t, rec.Header().Get(httpsession.HeaderSessionID))
	require.Equal(t, 1, evidence.callCount())
	in := evidence.lastInput(t)
	require.Equal(t, fallbackModelClaudeSonnet, in.ModelID)
}

func TestUnit_ResponseBound_PersistFailureReturnsDeterministic503(t *testing.T) {
	t.Parallel()
	const secretCompletion = "provider completion secret"
	providerBody := `{"id":"test","object":"chat.completion","choices":[{"index":0,"message":{"role":"assistant","content":"` +
		secretCompletion + `"},"finish_reason":"stop"}],"usage":{"prompt_tokens":11,"completion_tokens":7,"total_tokens":18}}`
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{err: errors.New("db down")}
	idem := newObservedIdempotencyStore(t)
	tw := &recordingTraceWriter{}
	assembler := &fakeContextAssembler{result: contextclient.AssembleResult{
		AssembledContext: "assembled", TokensUsed: 5, MemoriesIncluded: 1,
	}}
	budgetCache, ledger := newResponseBoundBudget(t)
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}, body: providerBody}
	cfg := responseBoundConfig(500 * time.Millisecond)
	cfg.ContextEnabled = true
	handler := responseBoundRouter(t, cfg, prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
		d.IdempotencyStore = idem
		d.TraceWriter = tw
		d.ContextClient = assembler
		d.BudgetCache = budgetCache
		d.BudgetLedger = ledger
	})

	rec := postChat(t, handler, responseBoundRequest("rb-fail-key"))

	require.Equal(t, http.StatusServiceUnavailable, rec.Code)
	body := rec.Body.String()
	require.Contains(t, body, "EVIDENCE_UNAVAILABLE")
	require.Contains(t, body, "Evidence is temporarily unavailable")
	require.NotContains(t, body, secretCompletion)
	require.NotContains(t, body, "db down")
	require.Equal(t, "application/json", rec.Header().Get("Content-Type"))
	require.NotEmpty(t, rec.Header().Get(httpsession.HeaderSessionID))
	assertContextHeaders(t, rec.Header(), wantContextHeaders{memories: "1", tokens: "5", fallback: "false"})
	require.EqualValues(t, 1, prov.calls.Load())
	require.Equal(t, 1, evidence.callCount())
	claims, commits, releases := idem.counts()
	require.Equal(t, 1, claims)
	require.Equal(t, 1, commits, "deterministic 503 must be committed under the key")
	require.Equal(t, 0, releases)
	require.Len(t, ledger.claims, 1)
	require.Len(t, ledger.finalized, 1, "provider cost must still be settled")
	require.Empty(t, ledger.releases, "provider cost must never be released after serving")
	require.Equal(t, 2, store.fenceCallCount(), "preflight + persist certification")
	require.Zero(t, store.appendCount())
	require.EqualValues(t, 1, tw.writes.Load())
	lastTrace, ok := tw.last()
	require.True(t, ok)
	require.EqualValues(t, http.StatusServiceUnavailable, lastTrace.StatusCode)
	require.False(t, lastTrace.IsComplete)
	require.Equal(t, "EVIDENCE_UNAVAILABLE", lastTrace.ErrorCode)
	require.Equal(t, "gpt-4o", lastTrace.Model)
	require.Equal(t, "openai", lastTrace.Provider)
	require.EqualValues(t, 11, lastTrace.InputTokens)
	require.EqualValues(t, 7, lastTrace.OutputTokens)

	replay := postChat(t, handler, responseBoundRequest("rb-fail-key"))
	require.Equal(t, http.StatusServiceUnavailable, replay.Code)
	require.Equal(t, rec.Body.String(), replay.Body.String())
	require.NotContains(t, replay.Body.String(), "IBEX-EVIDENCE-CERTIFIED")
	require.EqualValues(t, 1, prov.calls.Load(), "replay must not call the provider again")
	require.Equal(t, 1, evidence.callCount(), "replay must not persist evidence again")
	claims, commits, releases = idem.counts()
	require.Equal(t, 2, claims)
	require.Equal(t, 1, commits)
	require.Equal(t, 0, releases)
	require.Len(t, ledger.finalized, 1)
	require.Equal(t, 2, store.fenceCallCount(), "replay must not run preflight or persist again")
	require.EqualValues(t, 1, tw.writes.Load())
}

func TestUnit_ResponseBound_PersistFailureRetainsFallbackAudit(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{err: errors.New("db down")}
	tw := &recordingTraceWriter{}
	usageWriter, usageInserter := newResponsesWriter(t, 100)
	budgetCache, ledger := newResponseBoundBudget(t)
	primary, fallback, modelRouter := openAIFallbackFixture(
		[]string{fallbackModelClaudeSonnet}, pe5xx("openai", http.StatusServiceUnavailable),
	)
	fallback.body = responseBoundProviderBody
	reg, err := provider.NewRegistry(provider.BuiltInCapabilityCatalog(), primary, fallback)
	require.NoError(t, err)
	cfg := responseBoundConfig(500 * time.Millisecond)
	cfg.MaxFallbackDepth = 1
	handler := mustNewRouter(t, mergeRouterDeps(defaultChatRouterDeps(t), func(d *RouterDeps) {
		d.Config = cfg
		d.Validator = &chatMockValidator{res: &auth.ValidateResult{
			OrgID: uuid.MustParse(testChatOrgID), Permissions: permissions.ProxyChatCompletion,
		}}
		d.ProviderRegistry = reg
		d.ModelRouter = modelRouter
		d.SessionStore = store
		d.EvidenceStore = evidence
		d.TraceWriter = tw
		d.UsageFactWriter = usageWriter
		d.BudgetCache = budgetCache
		d.BudgetLedger = ledger
	}))

	rec := postChat(t, handler, chatRequestOpts{
		body: responseBoundChatBody, auth: true, agentID: testChatAgentID,
	})

	require.Equal(t, http.StatusServiceUnavailable, rec.Code)
	require.Contains(t, rec.Body.String(), "EVIDENCE_UNAVAILABLE")
	require.Equal(t, "true", rec.Header().Get(headerIBEXProviderFallback))
	require.Equal(t, fallbackModelClaudeSonnet, rec.Header().Get(headerIBEXProviderUsed))
	require.EqualValues(t, 1, tw.writes.Load())
	lastTrace, ok := tw.last()
	require.True(t, ok)
	require.EqualValues(t, http.StatusServiceUnavailable, lastTrace.StatusCode)
	require.Equal(t, "anthropic", lastTrace.Provider)
	assertTraceFallbackAudit(t, lastTrace, wantTraceFallback{
		original: "gpt-4o", fallback: fallbackModelClaudeSonnet,
		reason: provider.FallbackReason5xx,
	})
	require.NoError(t, usageWriter.Flush(context.Background()))
	fact := singleUsageFact(t, usageInserter)
	require.Equal(t, "anthropic", fact.Provider)
	require.Equal(t, fallbackModelClaudeSonnet, fact.Model)
	require.NotNil(t, fact.OriginalModel)
	require.Equal(t, "gpt-4o", *fact.OriginalModel)
	require.NotNil(t, fact.FallbackModel)
	require.Equal(t, fallbackModelClaudeSonnet, *fact.FallbackModel)
	require.Equal(t, provider.FallbackReason5xx, fact.FallbackReason)
	require.Equal(t, "partial", fact.Completeness)
}

func TestUnit_ResponseBound_PersistTimeoutIsBounded(t *testing.T) {
	t.Parallel()
	started := make(chan struct{})
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{blockOnContext: true, started: started}
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}, body: responseBoundProviderBody}
	handler := responseBoundRouter(t, responseBoundConfig(100*time.Millisecond), prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
	})

	start := time.Now()
	rec := postChat(t, handler, chatRequestOpts{
		body: responseBoundChatBody, auth: true, agentID: testChatAgentID,
	})
	elapsed := time.Since(start)

	require.Equal(t, http.StatusServiceUnavailable, rec.Code)
	require.Contains(t, rec.Body.String(), "EVIDENCE_UNAVAILABLE")
	require.Equal(t, 1, evidence.callCount())
	require.Less(t, elapsed, time.Second, "response must be bounded by the evidence timeout")
	select {
	case <-started:
	default:
		t.Fatal("expected evidence persist to start before returning")
	}
}

func TestUnit_ResponseBound_DefaultPostResponseModeUnchanged(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{err: errors.New("db down")}
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}, body: responseBoundProviderBody}
	handler := responseBoundRouter(t, chatTestConfig(), prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
	})

	rec := postChat(t, handler, chatRequestOpts{
		body: responseBoundChatBody, auth: true, agentID: testChatAgentID,
	})

	require.Equal(t, http.StatusOK, rec.Code)
	require.Contains(t, rec.Body.String(), "durable completion")
	require.EqualValues(t, 1, prov.calls.Load())
	require.Equal(t, 1, evidence.callCount(), "post-response evidence still runs and fails open")
	require.Equal(t, 1, store.appendCount())
}

func TestUnit_ResponseBound_LegacySuccessReplayFailsClosed(t *testing.T) {
	t.Parallel()
	store := newResponseBoundSessionStore()
	evidence := &responseBoundEvidenceStore{}
	idem := newObservedIdempotencyStore(t)
	prov := &countingLLMProvider{name: "openai", models: []string{"gpt-4o"}, body: responseBoundProviderBody}
	handler := responseBoundRouter(t, responseBoundConfig(500*time.Millisecond), prov, func(d *RouterDeps) {
		d.SessionStore = store
		d.EvidenceStore = evidence
		d.IdempotencyStore = idem
	})

	parsed := &llm.ChatCompletionRequest{
		Model: "gpt-4o", Messages: []llm.Message{{Role: "user", Content: "hi"}},
	}
	fp, err := httpchat.FingerprintRequest(parsed)
	require.NoError(t, err)
	token := idempotency.Token{OrgID: uuid.MustParse(testChatOrgID), Key: "legacy-success-key"}
	_, err = idem.inner.Claim(context.Background(), token, fp)
	require.NoError(t, err)
	err = idem.inner.Commit(context.Background(), token, idempotency.Record{
		Fingerprint: fp, Status: http.StatusOK, Body: []byte("legacy provider body"),
	})
	require.NoError(t, err)

	rec := postChat(t, handler, responseBoundRequest("legacy-success-key"))
	require.Equal(t, http.StatusServiceUnavailable, rec.Code)
	require.Contains(t, rec.Body.String(), "EVIDENCE_UNAVAILABLE")
	require.Contains(t, rec.Body.String(), "Evidence is temporarily unavailable")
	require.NotContains(t, rec.Body.String(), "legacy provider body")
	require.EqualValues(t, 0, prov.calls.Load())
	require.Equal(t, 0, evidence.callCount())
	require.NotEmpty(t, rec.Header().Get(httpsession.HeaderSessionID))
}

func TestUnit_ResponseBound_EvidenceTimeoutDefaults(t *testing.T) {
	t.Parallel()
	h := chatCompletionHandler{}
	require.Equal(t, defaultResponseBoundEvidenceTimeout, h.responseBoundEvidenceTimeout())
}

func TestUnit_ResponseBound_StreamRequestedNilParsed(t *testing.T) {
	t.Parallel()
	require.False(t, responseBoundStreamRequested(config.EvidenceModeResponseBound, nil))
}

func TestUnit_ResponseBound_PreflightMissingTenantIDsFailsClosed(t *testing.T) {
	t.Parallel()
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil)
	rec := httptest.NewRecorder()
	h := chatCompletionHandler{}
	ok := h.preflightResponseBoundEvidence(chatForwardParams{w: rec, r: req}, nil)
	require.False(t, ok)
	require.Equal(t, http.StatusServiceUnavailable, rec.Code)
	require.Contains(t, rec.Body.String(), "EVIDENCE_UNAVAILABLE")
}

func TestUnit_ResponseBound_LogUnavailableNilLogIsNoOp(t *testing.T) {
	t.Parallel()
	h := chatCompletionHandler{}
	h.logResponseBoundEvidenceUnavailable(httpsession.PostResponseJob{}, httpsession.EvidencePersistOutcome{})
}
