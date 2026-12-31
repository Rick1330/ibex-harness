package http

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/injection"
	"github.com/Rick1330/ibex-harness/packages/provider"
	"github.com/Rick1330/ibex-harness/packages/responsepipeline"
	"github.com/Rick1330/ibex-harness/packages/ssrf"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/credentials"
	httpsession "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
)

const (
	// ResponsePipelineTimeout bounds non-streaming pipeline stage execution on the success path.
	ResponsePipelineTimeout = 50 * time.Millisecond

	errMsgInvalidProviderResponseJSON = "invalid provider response JSON"
	errMsgResponsePipelineStageFailed = "response pipeline stage failed"
	errMsgResponsePipelineSerialize   = "failed to serialize processed response"
)

type chatForwardParams struct {
	w      http.ResponseWriter
	r      *http.Request
	parsed *llm.ChatCompletionRequest
	prov   provider.Provider
}

type providerSuccessParams struct {
	w            http.ResponseWriter
	r            *http.Request
	parsed       *llm.ChatCompletionRequest
	providerName string
	resp         provider.Response
	claim        *idempotencyClaim
	audit        fallbackAudit
}

type providerFailureParams struct {
	w            http.ResponseWriter
	r            *http.Request
	err          error
	requestID    string
	parsed       *llm.ChatCompletionRequest
	providerName string
	claim        *idempotencyClaim
}

type primaryCompleteErrorArgs struct {
	p         chatForwardParams
	claim     *idempotencyClaim
	provReq   provider.Request
	requestID string
	err       error
}

type finishProviderArgs struct {
	p     chatForwardParams
	claim *idempotencyClaim
	prov  provider.Provider
	resp  provider.Response
	audit fallbackAudit
}

func (h chatCompletionHandler) forwardChatCompletion(p chatForwardParams) {
	if h.rejectResponseBoundStream(p) {
		return
	}
	p.r = h.resolveSessionForRequest(p.r, p.parsed, p.prov.Name())
	claim, cont := h.resolveIdempotency(p.w, p.r, p.parsed)
	if !cont {
		return
	}
	if claim != nil && claim.Replay {
		h.replayIdempotency(p.w, p.r, claim.Hit)
		return
	}
	if h.responseBoundEvidenceEnabled(p.parsed) && !h.preflightResponseBoundEvidence(p, claim) {
		return
	}
	h.dispatchProviderCompletion(p, claim)
}

func (h chatCompletionHandler) dispatchProviderCompletion(p chatForwardParams, claim *idempotencyClaim) {
	ctx := p.r.Context()
	if errors.Is(ctx.Err(), context.Canceled) {
		h.abandonIdempotency(claim)
		return
	}
	provReq := llm.ToProviderRequest(p.parsed)
	inj := h.applyContextOrDirectiveInjection(ctx, p.r, provReq.Model, provReq.Messages)
	provReq.Messages = inj.Messages
	p.r = p.r.WithContext(withContextAssembleMeta(ctx, inj.Meta))
	if !h.applyCredentialOverride(p.w, p.r, p.prov, &provReq) {
		h.abandonIdempotency(claim)
		return
	}
	var budgetOK bool
	p.r, budgetOK = h.claimBudgetAdmission(p.w, p.r, budgetAdmissionInput{
		provider: p.prov.Name(), model: provReq.Model,
		messages: provReq.Messages, maxTokens: maxTokensFromParsed(p.parsed),
		tools: p.parsed.Tools,
	})
	if !budgetOK {
		h.abandonIdempotency(claim)
		return
	}
	h.completeAndRespond(p, claim, provReq)
}

func (h chatCompletionHandler) completeAndRespond(
	p chatForwardParams,
	claim *idempotencyClaim,
	provReq provider.Request,
) {
	requestID := requestIDFromContext(p.r.Context())
	start := time.Now()
	resp, err := p.prov.Complete(p.r.Context(), provReq)
	providerElapsed := time.Since(start)
	h.metrics.ObserveProviderDurationSeconds(p.prov.Name(), providerElapsed.Seconds())
	p.r = p.r.WithContext(withProviderDurationMs(p.r.Context(), providerElapsed.Milliseconds()))
	if err != nil {
		h.handlePrimaryCompleteError(primaryCompleteErrorArgs{
			p: p, claim: claim, provReq: provReq, requestID: requestID, err: err,
		})
		return
	}
	h.finishProviderResponse(finishProviderArgs{p: p, claim: claim, prov: p.prov, resp: resp})
}

func (h chatCompletionHandler) handlePrimaryCompleteError(args primaryCompleteErrorArgs) {
	p, claim, provReq, err := args.p, args.claim, args.provReq, args.err
	if h.exitPrimaryCompleteError(args, err) {
		return
	}
	elig := provider.FallbackEligible(err, provReq)
	if !elig.Eligible {
		h.writePrimaryProviderFailure(args, err)
		return
	}
	fb, ok := h.tryFallbackComplete(p, provReq, elig.Reason)
	if !ok {
		if errors.Is(p.r.Context().Err(), context.Canceled) {
			h.releaseBudget(p.r.Context(), "canceled")
			h.abandonIdempotency(claim)
			return
		}
		h.writePrimaryProviderFailure(args, err)
		return
	}
	if fb.r != nil {
		// Carry the re-priced fallback hold (context) into settlement.
		p.r = fb.r
	}
	h.finishProviderResponse(finishProviderArgs{
		p: p, claim: claim, prov: fb.prov, resp: fb.resp,
		audit: fallbackAudit{
			OriginalModel: fallbackOriginalModel(provReq.Model, p.parsed),
			FallbackModel: fb.model,
			Reason:        fb.reason,
		},
	})
}

// exitPrimaryCompleteError handles canceled and already-finished requests,
// reporting whether the caller must stop. It runs before any fallback logic so
// a dead client never triggers provider work.
func (h chatCompletionHandler) exitPrimaryCompleteError(args primaryCompleteErrorArgs, err error) bool {
	p := args.p
	if errors.Is(err, context.Canceled) || errors.Is(p.r.Context().Err(), context.Canceled) {
		h.releaseBudget(p.r.Context(), "canceled")
		h.abandonIdempotency(args.claim)
		return true
	}
	// Request already done (deadline/other) — surface primary failure, never fallback.
	if p.r.Context().Err() != nil {
		h.writePrimaryProviderFailure(args, err)
		return true
	}
	return false
}

func (h chatCompletionHandler) writePrimaryProviderFailure(args primaryCompleteErrorArgs, err error) {
	h.writeProviderFailure(providerFailureParams{
		w: args.p.w, r: args.p.r, err: err, requestID: args.requestID,
		parsed: args.p.parsed, providerName: args.p.prov.Name(), claim: args.claim,
	})
}

func (h chatCompletionHandler) finishProviderResponse(args finishProviderArgs) {
	p, claim, prov, resp, audit := args.p, args.claim, args.prov, args.resp, args.audit
	defer func() {
		//nolint:errcheck // upstream body close after successful read; copy errors handled separately
		_ = resp.Body.Close()
	}()
	// Streaming may begin only after a successful Complete. Never call fallback
	// after forwardSSEStream (double-billing / duplicate SSE risk).
	if p.parsed.Stream {
		forwardSSEStream(streamForwardParams{
			w: p.w, r: p.r, resp: resp, provider: prov.Name(),
			metrics: h.metrics, log: h.log, docsBase: h.docsBase,
			audit:      audit,
			onComplete: h.streamCheckpointHook(p.r, p.parsed, prov.Name(), audit),
		})
		return
	}
	h.writeProviderSuccess(providerSuccessParams{
		w: p.w, r: p.r, parsed: p.parsed, providerName: prov.Name(), resp: resp,
		claim: claim, audit: audit,
	})
}

// applyCredentialOverride sets APIKeyOverride for org BYO keys.
// Returns false when a fail-closed error response was already written.
func (h chatCompletionHandler) applyCredentialOverride(
	w http.ResponseWriter,
	r *http.Request,
	prov provider.Provider,
	provReq *provider.Request,
) bool {
	if h.credentialResolver == nil || strings.EqualFold(prov.Name(), "mock") {
		return true
	}
	orgID, bearer, ok := h.credentialResolveInputs(w, r)
	if !ok {
		return false
	}
	result, err := h.credentialResolver.Resolve(r.Context(), credentials.ResolveInput{
		OrgID: orgID, ProviderName: prov.Name(), AccessToken: bearer,
	})
	if err != nil {
		h.writeCredentialResolveFailure(w, r, prov.Name(), orgID)
		return false
	}
	if !result.PlatformDefault {
		provReq.APIKeyOverride = result.APIKey
		if strings.TrimSpace(result.BaseURL) != "" {
			pin, err := ssrf.ValidateAndPinHTTPURL(r.Context(), result.BaseURL)
			if err != nil {
				h.writeCredentialResolveFailure(w, r, prov.Name(), orgID)
				return false
			}
			provReq.BaseURLOverride = pin.PinnedURL
			provReq.TLSServerName = pin.ServerName
		}
	}
	return true
}

func (h chatCompletionHandler) credentialResolveInputs(
	w http.ResponseWriter,
	r *http.Request,
) (orgID, bearer string, ok bool) {
	requestID := requestIDFromContext(r.Context())
	authRes, authed := auth.FromContext(r.Context())
	if !authed || authRes.OrgID.String() == "" {
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeAuthUnavailable,
			"Auth service unavailable", requestID,
			apierror.WriteOpts{Detail: "missing org context for key resolve", DocsBase: h.docsBase})
		return "", "", false
	}
	token, err := auth.ParseAuthorizationHeader(r.Header.Get("Authorization"))
	if err != nil || strings.TrimSpace(token) == "" {
		apierror.WriteStatus(w, http.StatusUnauthorized, apierror.CodeInvalidToken,
			"Invalid Authorization header", requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return "", "", false
	}
	return authRes.OrgID.String(), token, true
}

func (h chatCompletionHandler) writeCredentialResolveFailure(
	w http.ResponseWriter,
	r *http.Request,
	providerName, orgID string,
) {
	if h.log != nil {
		h.log.WarnCtx(r.Context(), "provider key resolve failed",
			"provider", providerName, "org_id", orgID)
	}
	apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeAuthUnavailable,
		"Auth service unavailable", requestIDFromContext(r.Context()),
		apierror.WriteOpts{Detail: "provider key resolve failed", DocsBase: h.docsBase})
}

// applyDirectiveInjection splices the resolved agent directive into messages.
// Missing context or empty content leaves messages unchanged (fail-open).
func applyDirectiveInjection(ctx context.Context, messages []provider.Message) []provider.Message {
	resolved, ok := ResolvedDirectiveFromContext(ctx)
	if !ok || !resolved.HasContent() {
		return messages
	}
	mode := injection.ParseMode(resolved.InjectionMode)
	return injection.Inject(messages, resolved.Content, mode)
}

func (h chatCompletionHandler) writeProviderSuccess(p providerSuccessParams) {
	body, err := httpsession.ReadAllBody(p.resp.Body)
	if err != nil {
		if errors.Is(err, httpsession.ErrProviderResponseTooLarge) {
			err = &provider.ProviderError{
				ProviderName:   p.providerName,
				StatusCode:     http.StatusBadGateway,
				ProviderErrMsg: "provider response exceeds size limit",
			}
		}
		h.writeProviderFailure(providerFailureParams{
			w: p.w, r: p.r, err: err, requestID: requestIDFromContext(p.r.Context()),
			parsed: p.parsed, providerName: p.providerName, claim: p.claim,
		})
		return
	}
	pipelineCtx, cancel := context.WithTimeout(p.r.Context(), ResponsePipelineTimeout)
	defer cancel()
	out, err := h.processResponseBody(pipelineCtx, p.providerName, body)
	if err != nil {
		h.handleResponsePipelineError(p, body, err)
		return
	}
	h.writeJSONSuccess(p, out)
}

// handleResponsePipelineError separates a policy refusal from a provider failure.
func (h chatCompletionHandler) handleResponsePipelineError(p providerSuccessParams, body []byte, err error) {
	if errors.Is(err, responsepipeline.ErrToolEgressBlocked) {
		h.writeToolEgressRefusal(p, body)
		return
	}
	h.writeProviderFailure(providerFailureParams{
		w: p.w, r: p.r, err: err, requestID: requestIDFromContext(p.r.Context()),
		parsed: p.parsed, providerName: p.providerName, claim: p.claim,
	})
}

// writeToolEgressRefusal answers 403 when the response pipeline refused a tool call the
// operator did not declare (ADR-0099).
//
// The provider call succeeded and was billed, so the reservation is settled with the
// provider's status and usage rather than released. Releasing it would let an organisation
// consume provider spend outside its hard cap by repeating a request that is always refused.
// The status is written through apierror, not through MapError, because MapError deliberately
// never leaks an upstream 403 and would turn this policy decision into a retryable 503.
func (h chatCompletionHandler) writeToolEgressRefusal(p providerSuccessParams, body []byte) {
	usage := p.resp.Usage
	if usage == nil {
		usage = httpsession.UsageFromJSON(body)
	}
	h.settleBudgetOutcome(p.r.Context(), budgetSettlement{
		status: p.resp.StatusCode, provider: p.providerName,
		model: checkpointModel(p.parsed, p.audit), usage: usage,
	})
	// Assembly may have run before the refusal, so the client keeps the same X-IBEX-* headers
	// the failure path emits.
	setContextAssembleResponseHeaders(p.w, p.r.Context())
	cw := &capturingWriter{ResponseWriter: p.w}
	apierror.WriteStatus(cw, http.StatusForbidden, apierror.CodeToolNotAllowed,
		"tool call refused by the proxy tool allowlist",
		requestIDFromContext(p.r.Context()),
		apierror.WriteOpts{DocsBase: h.docsBase})
	flushIfSupported(cw)
	// Finish the claim with the refusal so a retry replays it instead of paying the provider
	// again for a request that is refused deterministically.
	h.finishIdempotencyCapture(p.claim, cw)

	// The provider served and billed this call. Without a record it disappears from traces and
	// usage facts even though the budget hold was settled.
	h.enqueuePostResponse(p.r.Context(), checkpointInput{
		Model: checkpointModel(p.parsed, p.audit), Provider: p.providerName,
		IsStreaming: false, IsComplete: false,
	}, requestOutcome{
		StatusCode:      http.StatusForbidden,
		IsComplete:      false,
		ErrorCode:       string(apierror.CodeToolNotAllowed),
		StreamRequested: p.parsed != nil && p.parsed.Stream,
	})
}

func (h chatCompletionHandler) writeJSONSuccess(p providerSuccessParams, out []byte) {
	if h.responseBoundEvidenceEnabled(p.parsed) {
		h.writeResponseBoundSuccess(p, out)
		return
	}
	setSessionResponseHeader(p.w, p.r.Context())
	setContextAssembleResponseHeaders(p.w, p.r.Context())
	p.w.Header().Set("Content-Type", "application/json")
	h.acceptFallbackSubstitution(p.w, p.audit)
	p.w.WriteHeader(p.resp.StatusCode)
	//nolint:errcheck // best-effort forward of upstream JSON body; client disconnect is acceptable
	httpsession.WriteJSONBody(p.w, out)
	// Flush before Submit may block on a full non-dropping checkpoint queue.
	flushIfSupported(p.w)
	h.finishIdempotency(p.claim, p.resp.StatusCode, out)
	usage := p.resp.Usage
	if usage == nil {
		// openaicompatible leaves Response.Usage nil; recover from forwarded JSON.
		usage = httpsession.UsageFromJSON(out)
	}
	h.settleBudgetOutcome(p.r.Context(), budgetSettlement{
		status: p.resp.StatusCode, provider: p.providerName,
		model: checkpointModel(p.parsed, p.audit), usage: usage,
	})
	h.enqueuePostResponse(p.r.Context(), checkpointInput{
		Messages: p.parsed.Messages, CompletionText: httpsession.CompletionTextFromJSON(out),
		Model: checkpointModel(p.parsed, p.audit), Provider: p.providerName, Usage: usage,
		Latency: p.resp.Latency, ProviderReqID: p.resp.ProviderRequestID,
		IsStreaming: false, IsComplete: true,
		OriginalModel: p.audit.OriginalModel, FallbackModel: p.audit.FallbackModel, FallbackReason: p.audit.Reason,
	}, requestOutcome{
		StatusCode: uint16(p.resp.StatusCode),
		IsComplete: true,
	})
}

func (h chatCompletionHandler) processResponseBody(ctx context.Context, providerName string, body []byte) ([]byte, error) {
	chat, err := responsepipeline.Decode(body)
	if err != nil {
		return nil, providerErr502(providerName, errMsgInvalidProviderResponseJSON)
	}
	if h.responsePipeline == nil {
		return body, nil
	}
	ctx = attachIbexMetadataForPipeline(ctx)
	return h.encodePipelineResult(ctx, providerName, chat)
}

func (h chatCompletionHandler) encodePipelineResult(ctx context.Context, providerName string, chat *responsepipeline.ChatResponse) ([]byte, error) {
	processed, err := h.responsePipeline.Run(ctx, chat)
	if err != nil {
		// The tool-egress refusal is a policy decision, not a provider failure. It must reach
		// the caller unchanged: replacing it with a 502 both loses the status and releases the
		// budget hold for a call the provider already served.
		if errors.Is(err, responsepipeline.ErrToolEgressBlocked) {
			return nil, err
		}
		h.warnPipelineIssue(ctx, providerName, "response pipeline stage failed; fail-closed", err)
		return nil, providerErr502(providerName, errMsgResponsePipelineStageFailed)
	}
	out, err := processed.Bytes()
	if err != nil {
		h.warnPipelineIssue(ctx, providerName, "response pipeline serialization failed", err)
		return nil, providerErr502(providerName, errMsgResponsePipelineSerialize)
	}
	// Observe after Run and Bytes so the SLO sample covers stage work and body
	// serialization, not only the pre-pipeline prefix. Runs once per completed
	// non-streaming response, which is the histogram's population.
	finishProxyOverheadObservation(ctx)
	return out, nil
}

func (h chatCompletionHandler) warnPipelineIssue(ctx context.Context, providerName, msg string, err error) {
	if h.log != nil {
		h.log.WarnCtx(ctx, msg, "provider", providerName, "error", err)
	}
}

func providerErr502(providerName, msg string) *provider.ProviderError {
	return &provider.ProviderError{
		ProviderName:   providerName,
		StatusCode:     http.StatusBadGateway,
		ProviderErrMsg: msg,
	}
}

func (h chatCompletionHandler) streamCheckpointHook(
	r *http.Request,
	parsed *llm.ChatCompletionRequest,
	providerName string,
	audit fallbackAudit,
) func(context.Context, streamCheckpointResult) {
	return func(ctx context.Context, res streamCheckpointResult) {
		status := uint16(http.StatusOK)
		errCode := ""
		if !res.complete {
			errCode = "STREAM_INCOMPLETE"
		}
		h.enqueuePostResponse(ctx, checkpointInput{
			Messages: parsed.Messages, CompletionText: res.content,
			Model: checkpointModel(parsed, audit), Provider: providerName, Usage: res.usage,
			Latency: res.latency, IsStreaming: true, IsComplete: res.complete,
			OriginalModel: audit.OriginalModel, FallbackModel: audit.FallbackModel, FallbackReason: audit.Reason,
		}, requestOutcome{
			StatusCode: status,
			IsComplete: res.complete,
			ErrorCode:  errCode,
		})
		// An incomplete stream still consumed provider capacity: settle the
		// measured usage (or the stored estimate) instead of dropping the hold
		// as unspent. The STREAM_INCOMPLETE checkpoint marker is unchanged.
		h.settleBudgetOutcome(ctx, budgetSettlement{
			status: http.StatusOK, provider: providerName,
			model: checkpointModel(parsed, audit), usage: res.usage,
		})
	}
}

func (h chatCompletionHandler) writeProviderFailure(p providerFailureParams) {
	h.releaseBudget(p.r.Context(), "provider_failure")
	mapped, write := provider.MapError(p.err)
	if !write || mapped == nil {
		// Suppressed failures (notably context.Canceled from a cancelled
		// provider body read) write no response, but an owned claim must still
		// stop its heartbeat and release so a retry is not stranded behind a
		// lease that no longer renews.
		h.abandonIdempotency(p.claim)
		return
	}
	logMappedProviderError(h, p.r, p.err, mapped)
	// Emit assembly headers when Assemble ran (including Fallback); omit otherwise
	// so Phase 2 failure responses stay header-identical to pre-D.2.
	setContextAssembleResponseHeaders(p.w, p.r.Context())
	// Leave Status unset so apierror.WriteHTTP owns the first WriteHeader call;
	// pre-seeding it would make CapturingWriter treat the real error header as a
	// duplicate and the underlying net/http writer would default to 200.
	cw := &capturingWriter{ResponseWriter: p.w}
	apierror.WriteHTTP(cw, p.requestID, apierror.WriteOpts{DocsBase: h.docsBase}, mapped)
	// Flush before Submit may block on a full non-dropping checkpoint queue.
	flushIfSupported(cw)
	h.finishIdempotencyCapture(p.claim, cw)

	model, providerName := failureTraceIdentity(p)
	h.enqueuePostResponse(p.r.Context(), checkpointInput{
		Model: model, Provider: providerName,
		// Keep false so wantSessionCheckpoint skips empty failure checkpoints.
		IsStreaming: false, IsComplete: false,
	}, requestOutcome{
		StatusCode:      uint16(mapped.HTTPStatus),
		IsComplete:      false,
		ErrorCode:       string(mapped.Code),
		StreamRequested: failureStreamRequested(p),
	})
}

func failureStreamRequested(p providerFailureParams) bool {
	return p.parsed != nil && p.parsed.Stream
}

func failureTraceIdentity(p providerFailureParams) (model, providerName string) {
	if p.parsed != nil {
		model = p.parsed.Model
	}
	if p.providerName != "" {
		return model, p.providerName
	}
	var pe *provider.ProviderError
	if !errors.As(p.err, &pe) {
		return model, ""
	}
	if pe == nil {
		return model, ""
	}
	return model, pe.ProviderName
}

func logMappedProviderError(h chatCompletionHandler, r *http.Request, err error, mapped *apierror.Error) {
	if h.log == nil || mapped == nil {
		return
	}
	providerName := ""
	providerStatus := 0
	var pe *provider.ProviderError
	if errors.As(err, &pe) && pe != nil {
		providerName = pe.ProviderName
		providerStatus = pe.StatusCode
	}
	h.log.WarnCtx(r.Context(), "provider request failed",
		"provider", providerName,
		"provider_status", providerStatus,
		"ibex_code", string(mapped.Code),
	)
}
