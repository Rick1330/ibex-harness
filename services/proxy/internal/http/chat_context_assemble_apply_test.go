package http

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/contextclient"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	dto "github.com/prometheus/client_model/go"
	"google.golang.org/protobuf/proto"
)

func TestUnit_ApplyContextOrDirective_DisabledNoAssembleCall(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "should-not-inject"}}
	out := runApplyInjection(t, contextHandler(false, fake), []provider.Message{{Role: "user", Content: "hi"}})
	if fake.calls.Load() != 0 {
		t.Fatalf("Assemble calls=%d want 0", fake.calls.Load())
	}
	assertDirectiveOnly(t, out.Messages)
	if out.Meta.Attempted {
		t.Fatal("Attempted should be false when disabled")
	}
}

func TestUnit_ApplyContextOrDirective_NilClientNoAssembleCall(t *testing.T) {
	t.Parallel()
	out := runApplyInjection(t, contextHandler(true, nil), []provider.Message{{Role: "user", Content: "hi"}})
	if out.Meta.Attempted {
		t.Fatal("Attempted should be false when client nil")
	}
	assertDirectiveOnly(t, out.Messages)
}

func TestUnit_ApplyContextOrDirective_SkipMemoryNoAssembleCall(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled"}}
	h := contextHandler(true, fake)
	ctx := directiveCtx(contextTestAuthCtx(t))
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	req.Header.Set(validation.HeaderSkipMemory, "true")
	assertNoAssembleAttempt(t, noAssembleAttemptCheck{
		h: h, fake: fake, ctx: ctx, req: req, reason: "Skip-Memory",
	})
}

func TestUnit_ApplyContextOrDirective_MissingTenantFallsBackToDirective(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled"}}
	h := contextHandler(true, fake)
	ctx := directiveCtx(context.Background())
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	out := assertNoAssembleAttempt(t, noAssembleAttemptCheck{
		h: h, fake: fake, ctx: ctx, req: req, reason: "tenant IDs missing",
	})
	assertDirectiveOnly(t, out.Messages)
}

func TestUnit_ApplyContextOrDirective_MissingPrincipalSkipsAssemble(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled"}}
	h := contextHandler(true, fake)
	ctx := directiveCtx(contextTestAuthCtxWithoutPrincipal(t))
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	out := assertNoAssembleAttempt(t, noAssembleAttemptCheck{
		h: h, fake: fake, ctx: ctx, req: req, reason: "verified principal missing",
	})
	if out.Meta.Fallback {
		t.Fatalf("skipped RPC must set no fallback metadata, meta=%+v", out.Meta)
	}
	assertDirectiveOnly(t, out.Messages)
	if _, ok := assembleParamsFromRequest(ctx, "gpt-4o", nil); ok {
		t.Fatal("assembleParamsFromRequest must refuse a context without a verified principal")
	}
}

// TestUnit_ApplyContextOrDirective_MissingPrincipalRecordsFallbackReason pins
// finding N4: skipping the RPC without a verified principal is security-relevant,
// so it must be counted with a bounded reason, while the response-header contract
// stays unchanged (Attempted/Fallback remain false).
func TestUnit_ApplyContextOrDirective_MissingPolicySnapshotSkipsAssemble(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled"}}
	reg := metrics.NewProxy("missing-policy-snapshot-fallback-test")
	h := contextHandler(true, fake)
	h.metrics = reg
	h.policySnapshotRequired = true
	ctx := directiveCtx(contextTestAuthCtx(t))
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	out := assertNoAssembleAttempt(t, noAssembleAttemptCheck{
		h: h, fake: fake, ctx: ctx, req: req, reason: "verified policy snapshot missing",
	})
	if out.Meta.Attempted || out.Meta.Fallback {
		t.Fatalf("skipped RPC must not change the header contract, meta=%+v", out.Meta)
	}
	assertDirectiveOnly(t, out.Messages)
	assertOnlyAssembleFallbackReason(t, reg, policySnapshotMissingFallbackReason)
}

func TestUnit_ApplyContextOrDirective_PolicySnapshotForwarded(t *testing.T) {
	t.Parallel()
	env := &authv1.PolicySnapshotEnvelope{
		Algorithm: "RS256", KeyId: "policy-key-v1",
		Payload: []byte("canonical-claims"), Signature: []byte("rs256-signature"),
	}
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled blob"}}
	h := contextHandler(true, fake)
	h.policySnapshotRequired = true
	ctx := WithPolicySnapshotEnvelope(directiveCtx(contextTestAuthCtx(t)), env)
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	out := h.applyContextOrDirectiveInjection(ctx, req, "gpt-4o", []provider.Message{{Role: "user", Content: "hi"}})
	if !out.Meta.Attempted {
		t.Fatalf("Attempted=false, meta=%+v", out.Meta)
	}
	assertAssembleCallOnce(t, fake)
	if !proto.Equal(fake.lastReq.PolicySnapshot, env) {
		t.Fatalf("forwarded policy_snapshot=%v want %v", fake.lastReq.PolicySnapshot, env)
	}
}

func TestUnit_ApplyContextOrDirective_NotRequiredWithoutEnvelopeStillAssembles(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled blob"}}
	out := runApplyInjection(t, contextHandler(true, fake), []provider.Message{{Role: "user", Content: "hi"}})
	if !out.Meta.Attempted {
		t.Fatalf("Attempted=false, meta=%+v", out.Meta)
	}
	assertAssembleCallOnce(t, fake)
	if fake.lastReq.PolicySnapshot != nil {
		t.Fatalf("policy_snapshot=%v want nil without envelope", fake.lastReq.PolicySnapshot)
	}
}

func TestUnit_ApplyContextOrDirective_MissingPrincipalRecordsFallbackReason(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{AssembledContext: "assembled"}}
	reg := metrics.NewProxy("missing-principal-fallback-test")
	h := contextHandler(true, fake)
	h.metrics = reg
	ctx := directiveCtx(contextTestAuthCtxWithoutPrincipal(t))
	req := httptest.NewRequest(http.MethodPost, "/v1/chat/completions", nil).WithContext(ctx)
	out := assertNoAssembleAttempt(t, noAssembleAttemptCheck{
		h: h, fake: fake, ctx: ctx, req: req, reason: "verified principal missing",
	})
	if out.Meta.Attempted || out.Meta.Fallback {
		t.Fatalf("skipped RPC must not change the header contract, meta=%+v", out.Meta)
	}
	assertDirectiveOnly(t, out.Messages)
	assertOnlyAssembleFallbackReason(t, reg, principalMissingFallbackReason)
}

// assertOnlyAssembleFallbackReason proves the recorder saw exactly one fallback,
// labelled with reason.
func assertOnlyAssembleFallbackReason(t *testing.T, reg *metrics.ProxyRegistry, reason string) {
	t.Helper()
	reasons := assembleFallbackReasons(t, reg)
	if len(reasons) != 1 {
		t.Fatalf("recorded fallback reasons=%v want exactly %q", reasons, reason)
	}
	if reasons[reason] != 1 {
		t.Fatalf("recorded fallback reasons=%v want %q=1", reasons, reason)
	}
}

func assembleFallbackReasons(t *testing.T, reg *metrics.ProxyRegistry) map[string]float64 {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}
	out := make(map[string]float64)
	for _, mf := range mfs {
		if mf.GetName() != "ibex_proxy_context_assemble_fallback_total" {
			continue
		}
		recordAssembleFallbackReasons(out, mf.GetMetric())
	}
	return out
}

// recordAssembleFallbackReasons copies each labelled counter sample into out.
func recordAssembleFallbackReasons(out map[string]float64, samples []*dto.Metric) {
	for _, m := range samples {
		if label, ok := metricLabelValue(m, "reason"); ok {
			out[label] = m.GetCounter().GetValue()
		}
	}
}

func metricLabelValue(m *dto.Metric, name string) (string, bool) {
	for _, lp := range m.GetLabel() {
		if lp.GetName() == name {
			return lp.GetValue(), true
		}
	}
	return "", false
}

// noAssembleAttemptCheck groups inputs for Skip-Memory / missing-tenant gates.
type noAssembleAttemptCheck struct {
	h      chatCompletionHandler
	fake   *fakeContextAssembler
	ctx    context.Context
	req    *http.Request
	reason string
}

// assertNoAssembleAttempt checks gates that skip Assemble: no RPC, Attempted=false.
func assertNoAssembleAttempt(t *testing.T, in noAssembleAttemptCheck) messageInjectionOutcome {
	t.Helper()
	out := in.h.applyContextOrDirectiveInjection(in.ctx, in.req, "gpt-4o", []provider.Message{{Role: "user", Content: "hi"}})
	if in.fake.calls.Load() != 0 {
		t.Fatalf("Assemble calls=%d want 0 (%s)", in.fake.calls.Load(), in.reason)
	}
	if out.Meta.Attempted {
		t.Fatalf("Attempted should be false when %s", in.reason)
	}
	return out
}

func TestUnit_ApplyContextOrDirective_FallbackKeepsDirective(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{
		Fallback: true, FallbackReason: "DeadlineExceeded",
	}}
	out := runApplyInjection(t, contextHandler(true, fake), []provider.Message{{Role: "user", Content: "hi"}})
	if fake.calls.Load() != 1 {
		t.Fatalf("Assemble calls=%d want 1", fake.calls.Load())
	}
	if !out.Meta.Attempted {
		t.Fatalf("meta=%+v", out.Meta)
	}
	if !out.Meta.Fallback {
		t.Fatalf("meta=%+v", out.Meta)
	}
	assertDirectiveOnly(t, out.Messages)
}

func TestUnit_ApplyContextOrDirective_SuccessInjectsAdditive(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{
		AssembledContext: "assembled blob", TokensUsed: 42, MemoriesIncluded: 3,
	}}
	msgs := []provider.Message{
		{Role: "system", Content: "client system"},
		{Role: "user", Content: "hello"},
	}
	out := runApplyInjection(t, contextHandler(true, fake), msgs)
	assertAssembleCallOnce(t, fake)
	assertAssembleParams(t, fake.lastReq)
	assertAssembledMessages(t, out.Messages)
	assertAssembleMeta(t, out.Meta)
}

func assertAssembleCallOnce(t *testing.T, fake *fakeContextAssembler) {
	t.Helper()
	if fake.calls.Load() != 1 {
		t.Fatalf("Assemble calls=%d", fake.calls.Load())
	}
}

func assertAssembleParams(t *testing.T, got contextclient.AssembleParams) {
	t.Helper()
	if got.Query != "hello" {
		t.Fatalf("query=%q", got.Query)
	}
	if got.OrgID != testChatOrgID {
		t.Fatalf("org=%q", got.OrgID)
	}
	if got.PrincipalContext == nil {
		t.Fatal("PrincipalContext must be forwarded; the context server rejects a request without one")
	}
	if got.PrincipalContext.GetOrgId() != testChatOrgID {
		t.Fatalf("principal org=%q want %q", got.PrincipalContext.GetOrgId(), testChatOrgID)
	}
}

func assertAssembledMessages(t *testing.T, msgs []provider.Message) {
	t.Helper()
	if len(msgs) != 3 {
		t.Fatalf("messages=%+v", msgs)
	}
	if msgs[0].Content != "assembled blob" {
		t.Fatalf("first=%+v", msgs[0])
	}
	if msgs[1].Content != "client system" {
		t.Fatalf("system=%+v", msgs[1])
	}
	if msgs[2].Content != "hello" {
		t.Fatalf("user=%+v", msgs[2])
	}
}

func assertAssembleMeta(t *testing.T, meta contextAssembleMeta) {
	t.Helper()
	if meta.MemoriesInjected != 3 {
		t.Fatalf("memories=%d", meta.MemoriesInjected)
	}
	if meta.ContextTokens != 42 {
		t.Fatalf("tokens=%d", meta.ContextTokens)
	}
	if meta.Fallback {
		t.Fatal("unexpected Fallback")
	}
}

func TestUnit_SetContextAssembleResponseHeaders_OmitWhenNotAttempted(t *testing.T) {
	t.Parallel()
	rec := httptest.NewRecorder()
	setContextAssembleResponseHeaders(rec, context.Background())
	assertNoContextHeaders(t, rec.Header())
	ctx := withContextAssembleMeta(context.Background(), contextAssembleMeta{})
	setContextAssembleResponseHeaders(rec, ctx)
	assertNoContextHeaders(t, rec.Header())
}

func TestUnit_SetContextAssembleResponseHeaders_FallbackReason(t *testing.T) {
	t.Parallel()
	rec := httptest.NewRecorder()
	ctx := withContextAssembleMeta(context.Background(), contextAssembleMeta{
		Attempted:      true,
		Fallback:       true,
		FallbackReason: "DeadlineExceeded",
	})
	setContextAssembleResponseHeaders(rec, ctx)
	if got := rec.Header().Get(headerContextFallback); got != "true" {
		t.Fatalf("%s=%q want true", headerContextFallback, got)
	}
	if got := rec.Header().Get(headerContextFallbackReason); got != "DeadlineExceeded" {
		t.Fatalf("%s=%q want DeadlineExceeded", headerContextFallbackReason, got)
	}
}

func TestUnit_SetContextAssembleResponseHeaders_NoReasonWhenAssembled(t *testing.T) {
	t.Parallel()
	rec := httptest.NewRecorder()
	ctx := withContextAssembleMeta(context.Background(), contextAssembleMeta{Attempted: true})
	setContextAssembleResponseHeaders(rec, ctx)
	if got := rec.Header().Get(headerContextFallbackReason); got != "" {
		t.Fatalf("%s=%q want omitted", headerContextFallbackReason, got)
	}
}

func TestUnit_ApplyContextOrDirective_EmptyAssembledReason(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{
		AssembledContext: "   ", TokensUsed: 1,
	}}
	h := contextHandler(true, fake)
	out := runApplyInjection(t, h, []provider.Message{{Role: "user", Content: "hi"}})
	if !out.Meta.Fallback {
		t.Fatalf("empty AssembledContext must set Fallback=true, meta=%+v", out.Meta)
	}
	if out.Meta.FallbackReason != emptyAssembleFallbackReason {
		t.Fatalf("FallbackReason=%q want %q", out.Meta.FallbackReason, emptyAssembleFallbackReason)
	}
}

func TestUnit_ApplyContextOrDirective_FallbackReasonPropagates(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{
		Fallback: true, FallbackReason: "Unavailable", TokensUsed: 1,
	}}
	h := contextHandler(true, fake)
	out := runApplyInjection(t, h, []provider.Message{{Role: "user", Content: "hi"}})
	if out.Meta.FallbackReason != "Unavailable" {
		t.Fatalf("FallbackReason=%q want Unavailable", out.Meta.FallbackReason)
	}
}

func TestUnit_AssembleParamsFromRequest_MissingTenant(t *testing.T) {
	t.Parallel()
	_, ok := assembleParamsFromRequest(context.Background(), "gpt-4o", nil)
	if ok {
		t.Fatal("expected ok=false without tenant context")
	}
}

func TestUnit_LastUserQuery_EmptyWhenNoUser(t *testing.T) {
	t.Parallel()
	if got := lastUserQuery([]provider.Message{{Role: "system", Content: "sys"}}); got != "" {
		t.Fatalf("got %q want empty", got)
	}
}

func TestUnit_ApplyContextOrDirective_EmptyAssembledUsesDirective(t *testing.T) {
	t.Parallel()
	fake := &fakeContextAssembler{result: contextclient.AssembleResult{
		AssembledContext: "   ", TokensUsed: 1,
	}}
	reg := metrics.NewProxy("empty-assemble-test")
	h := contextHandler(true, fake)
	h.metrics = reg
	out := runApplyInjection(t, h, []provider.Message{{Role: "user", Content: "hi"}})
	if !out.Meta.Attempted {
		t.Fatalf("meta=%+v", out.Meta)
	}
	if !out.Meta.Fallback {
		t.Fatalf("empty AssembledContext must set Fallback=true, meta=%+v", out.Meta)
	}
	assertDirectiveOnly(t, out.Messages)
	assertAssembleFallbackMetric(t, reg, emptyAssembleFallbackReason, 1)
}

func assertAssembleFallbackMetric(t *testing.T, reg *metrics.ProxyRegistry, reason string, want float64) {
	t.Helper()
	got := assembleFallbackCounterValue(t, reg, reason)
	if got != want {
		t.Fatalf("fallback metric reason=%q got=%v want=%v", reason, got, want)
	}
}

func assembleFallbackCounterValue(t *testing.T, reg *metrics.ProxyRegistry, reason string) float64 {
	t.Helper()
	mfs, err := reg.Gatherer().Gather()
	if err != nil {
		t.Fatalf("gather: %v", err)
	}
	return counterValueForReasonLabel(mfs, "ibex_proxy_context_assemble_fallback_total", reason)
}

func counterValueForReasonLabel(mfs []*dto.MetricFamily, name, reason string) float64 {
	for _, mf := range mfs {
		if mf.GetName() != name {
			continue
		}
		if v, ok := counterWithReason(mf.GetMetric(), reason); ok {
			return v
		}
	}
	return 0
}

func counterWithReason(samples []*dto.Metric, reason string) (float64, bool) {
	for _, m := range samples {
		if metricHasLabelValue(m, "reason", reason) {
			return m.GetCounter().GetValue(), true
		}
	}
	return 0, false
}

func metricHasLabelValue(m *dto.Metric, name, value string) bool {
	for _, lp := range m.GetLabel() {
		if lp.GetName() == name && lp.GetValue() == value {
			return true
		}
	}
	return false
}
