package http

import (
	"context"
	"net/http"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	httpsession "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/google/uuid"
)

const (
	defaultResponseBoundEvidenceTimeout     = 2 * time.Second
	responseBoundStreamUnsupportedMessage   = "stream=true is not supported when response-bound evidence mode is enabled"
	responseBoundEvidenceUnavailableMessage = "Evidence is temporarily unavailable"
	responseBoundEvidenceWarningMessage     = "response-bound evidence unavailable"
)

// responseBoundEvidenceEnabled reports whether the non-streaming chat response
// must be certified by a synchronous durable evidence write before it is sent.
func (h chatCompletionHandler) responseBoundEvidenceEnabled(parsed *llm.ChatCompletionRequest) bool {
	return h.evidenceMode == config.EvidenceModeResponseBound && parsed != nil && !parsed.Stream
}

func (h chatCompletionHandler) responseBoundEvidenceTimeout() time.Duration {
	if h.evidenceTimeout <= 0 {
		return defaultResponseBoundEvidenceTimeout
	}
	return h.evidenceTimeout
}

// rejectResponseBoundStream refuses streaming before session, idempotency, or
// provider work: this slice has no streaming response-bound path.
func (h chatCompletionHandler) rejectResponseBoundStream(p chatForwardParams) bool {
	if !responseBoundStreamRequested(h.evidenceMode, p.parsed) {
		return false
	}
	apierror.WriteStatus(p.w, http.StatusBadRequest, apierror.CodeValidationError,
		"Request validation failed", requestIDFromContext(p.r.Context()),
		apierror.WriteOpts{
			DocsBase: h.docsBase,
			FieldErrors: []apierror.FieldError{{
				Field:   "stream",
				Code:    "UNSUPPORTED",
				Message: responseBoundStreamUnsupportedMessage,
			}},
			Detail: responseBoundStreamUnsupportedMessage,
		})
	return true
}

func responseBoundStreamRequested(mode string, parsed *llm.ChatCompletionRequest) bool {
	if mode != config.EvidenceModeResponseBound {
		return false
	}
	if parsed == nil {
		return false
	}
	return parsed.Stream
}

// preflightResponseBoundEvidence verifies the evidence prerequisites before
// budget admission or the provider call. Failures fail closed and release any
// pending idempotency claim because nothing was billed or answered by a provider.
func (h chatCompletionHandler) preflightResponseBoundEvidence(
	p chatForwardParams,
	claim *idempotencyClaim,
) bool {
	ctx, cancel := context.WithTimeout(p.r.Context(), h.responseBoundEvidenceTimeout())
	defer cancel()
	orgID, _, ok := tenantIDsFromContext(p.r.Context())
	if !ok {
		orgID = uuid.Nil
	}
	sessionID, ok := durableSessionID(p.r.Context())
	if !ok {
		sessionID = uuid.Nil
	}
	if err := httpsession.PreflightResponseBoundEvidence(ctx, httpsession.PreflightInput{
		Persister: h.evidenceStore, FenceStore: h.sessionStore,
		OrgID: orgID, SessionID: sessionID,
	}); err != nil {
		h.abandonIdempotency(claim)
		setSessionResponseHeader(p.w, p.r.Context())
		apierror.WriteStatus(p.w, http.StatusServiceUnavailable, apierror.CodeEvidenceUnavailable,
			responseBoundEvidenceUnavailableMessage, requestIDFromContext(p.r.Context()),
			apierror.WriteOpts{DocsBase: h.docsBase})
		return false
	}
	return true
}

// writeResponseBoundSuccess acknowledges a non-streaming success only after the
// evidence write is certified durable. The deferred job is prepared before the
// persist so both paths share the exact same snapshot.
func (h chatCompletionHandler) writeResponseBoundSuccess(p providerSuccessParams, out []byte) {
	usage := p.resp.Usage
	if usage == nil {
		usage = httpsession.UsageFromJSON(out)
	}
	job := h.preparePostResponse(p.r.Context(), checkpointInput{
		Messages: p.parsed.Messages, CompletionText: httpsession.CompletionTextFromJSON(out),
		Model: checkpointModel(p.parsed, p.audit), Provider: p.providerName, Usage: usage,
		Latency: p.resp.Latency, ProviderReqID: p.resp.ProviderRequestID,
		IsStreaming: false, IsComplete: true,
		OriginalModel: p.audit.OriginalModel, FallbackModel: p.audit.FallbackModel, FallbackReason: p.audit.Reason,
	}, requestOutcome{
		StatusCode: uint16(p.resp.StatusCode),
		IsComplete: true,
	})

	outcome := h.persistResponseBoundEvidence(p, job)
	status, _ := httpsession.EvidenceAckHTTP(outcome)
	if status == http.StatusOK {
		h.writeResponseBoundDurable(p, out, job)
		return
	}
	h.writeResponseBoundUnavailable(p, outcome, job)
}

func (h chatCompletionHandler) persistResponseBoundEvidence(
	p providerSuccessParams,
	job httpsession.PostResponseJob,
) httpsession.EvidencePersistOutcome {
	ctx, cancel := context.WithTimeout(
		context.WithoutCancel(p.r.Context()), h.responseBoundEvidenceTimeout(),
	)
	defer cancel()
	return httpsession.PersistResponseBoundEvidence(ctx, httpsession.PersistResponseBoundInput{
		Persister: job.Deps.Evidence, FenceStore: job.Deps.Store,
		Snap: job.Snap, Meta: job.Meta, Extras: job.EvidenceExtras,
		Profile: httpsession.EvidenceAckProfile{Required: true, AllowUncertified: false},
	})
}

func (h chatCompletionHandler) writeResponseBoundDurable(
	p providerSuccessParams,
	out []byte,
	job httpsession.PostResponseJob,
) {
	setSessionResponseHeader(p.w, p.r.Context())
	setContextAssembleResponseHeaders(p.w, p.r.Context())
	p.w.Header().Set("Content-Type", "application/json")
	h.acceptFallbackSubstitution(p.w, p.audit)
	p.w.WriteHeader(p.resp.StatusCode)
	httpsession.WriteJSONBody(p.w, out)
	flushIfSupported(p.w)
	h.finishIdempotencyCertified(p.claim, p.resp.StatusCode, out)
	h.settleBudgetOutcome(p.r.Context(), budgetSettlement{
		status: p.resp.StatusCode, provider: p.providerName,
		model: job.In.Model, usage: job.In.Usage,
	})
	job.DoEvidence = false
	h.enqueuePreparedPostResponse(job)
}

func (h chatCompletionHandler) writeResponseBoundUnavailable(
	p providerSuccessParams,
	outcome httpsession.EvidencePersistOutcome,
	job httpsession.PostResponseJob,
) {
	requestID := requestIDFromContext(p.r.Context())
	setSessionResponseHeader(p.w, p.r.Context())
	setContextAssembleResponseHeaders(p.w, p.r.Context())
	h.acceptFallbackSubstitution(p.w, p.audit)
	cw := &capturingWriter{ResponseWriter: p.w}
	apierror.WriteStatus(cw, http.StatusServiceUnavailable, apierror.CodeEvidenceUnavailable,
		responseBoundEvidenceUnavailableMessage, requestID,
		apierror.WriteOpts{DocsBase: h.docsBase})
	flushIfSupported(cw)
	// Commit the deterministic 503 under Idempotency-Key so the same key replays
	// this fail-closed answer instead of re-billing the provider.
	h.finishIdempotencyCertifiedCommitted(p.claim, http.StatusServiceUnavailable, cw.CapturedBody())
	// The provider already served and billed this call; settle (never release)
	// the hold using the provider's own status.
	h.settleBudgetOutcome(p.r.Context(), budgetSettlement{
		status: p.resp.StatusCode, provider: p.providerName,
		model: job.In.Model, usage: job.In.Usage,
	})
	h.logResponseBoundEvidenceUnavailable(job, outcome)
	h.enqueueResponseBoundFailure(p.r.Context(), job.In)
}

func (h chatCompletionHandler) logResponseBoundEvidenceUnavailable(
	job httpsession.PostResponseJob,
	outcome httpsession.EvidencePersistOutcome,
) {
	if h.log == nil {
		return
	}
	ctx := context.Background()
	if job.Snap.RequestID != "" {
		ctx = reqid.WithRequestID(ctx, job.Snap.RequestID)
	}
	h.log.WarnCtx(ctx, responseBoundEvidenceWarningMessage,
		"outcome", string(outcome.Status),
		"request_id", job.Snap.RequestID,
		"org_id", job.Snap.OrgID.String())
}

func (h chatCompletionHandler) enqueueResponseBoundFailure(ctx context.Context, in checkpointInput) {
	job := h.preparePostResponse(ctx, checkpointInput{
		Model: in.Model, Provider: in.Provider, Usage: in.Usage, Latency: in.Latency,
		ProviderReqID: in.ProviderReqID,
		OriginalModel: in.OriginalModel, FallbackModel: in.FallbackModel,
		FallbackReason: in.FallbackReason,
		IsStreaming:    false, IsComplete: false,
	}, requestOutcome{
		StatusCode: uint16(http.StatusServiceUnavailable),
		IsComplete: false,
		ErrorCode:  string(apierror.CodeEvidenceUnavailable),
	})
	job.DoEvidence = false
	h.enqueuePreparedPostResponse(job)
}
