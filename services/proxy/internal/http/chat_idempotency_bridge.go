package http

import (
	"bytes"
	"context"
	"net/http"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/http/chat"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
)

type idempotencyClaim = chat.Claim
type capturingWriter = chat.CapturingWriter

// evidenceCertifiedReplayPrefix tags an idempotency record body written by the
// response-bound evidence path. Replay requires the marker in response_bound
// mode so a legacy post_response record can never bypass evidence certification.
var evidenceCertifiedReplayPrefix = []byte("\x00IBEX-EVIDENCE-CERTIFIED-V1\n")

func markEvidenceCertified(body []byte) []byte {
	marked := make([]byte, 0, len(evidenceCertifiedReplayPrefix)+len(body))
	marked = append(marked, evidenceCertifiedReplayPrefix...)
	return append(marked, body...)
}

func stripEvidenceCertified(body []byte) ([]byte, bool) {
	if !bytes.HasPrefix(body, evidenceCertifiedReplayPrefix) {
		return body, false
	}
	return body[len(evidenceCertifiedReplayPrefix):], true
}

func (h chatCompletionHandler) idemp() chat.Idempotency {
	return chat.Idempotency{
		Store:             h.idempotencyStore,
		Ledger:            h.terminationLedger,
		Metrics:           h.metrics,
		Log:               h.log,
		DocsBase:          h.docsBase,
		Timeout:           h.idempotencyTimeout,
		CommitTimeout:     h.idempotencyCommitTimeout,
		HeartbeatInterval: h.idempotencyHeartbeat,
	}
}

func (h chatCompletionHandler) resolveIdempotency(
	w http.ResponseWriter,
	r *http.Request,
	parsed *llm.ChatCompletionRequest,
) (*idempotencyClaim, bool) {
	return h.idemp().Resolve(w, r, parsed)
}

// replayIdempotency serves a cached idempotency record. In response_bound mode
// a 2xx record must carry the evidence-certified marker; a legacy record
// without it fails closed without calling the provider or replaying its body.
func (h chatCompletionHandler) replayIdempotency(
	w http.ResponseWriter,
	r *http.Request,
	rec idempotency.Record,
) {
	body, certified := stripEvidenceCertified(rec.Body)
	if h.replayNeedsCertifiedEvidence(rec, certified) {
		h.writeUncertifiedReplayUnavailable(w, r)
		return
	}
	rec.Body = body
	chat.Replay(w, rec)
}

func (h chatCompletionHandler) replayNeedsCertifiedEvidence(rec idempotency.Record, certified bool) bool {
	if h.evidenceMode != config.EvidenceModeResponseBound {
		return false
	}
	if !isSuccessfulStatus(rec.Status) {
		return false
	}
	return !certified
}

func isSuccessfulStatus(status int) bool {
	if status < http.StatusOK {
		return false
	}
	return status < http.StatusMultipleChoices
}

func (h chatCompletionHandler) writeUncertifiedReplayUnavailable(w http.ResponseWriter, r *http.Request) {
	setSessionResponseHeader(w, r.Context())
	setContextAssembleResponseHeaders(w, r.Context())
	apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeEvidenceUnavailable,
		responseBoundEvidenceUnavailableMessage, requestIDFromContext(r.Context()),
		apierror.WriteOpts{DocsBase: h.docsBase})
}

func idempotencyCASHTimeout(claimBudget time.Duration) time.Duration {
	return chat.CASTimeout(claimBudget)
}

func (h chatCompletionHandler) finishIdempotency(claim *idempotencyClaim, status int, body []byte) {
	h.idemp().Finish(claim, status, body)
}

// finishIdempotencyCertified stores a durable 2xx response with the
// evidence-certified marker so response_bound replay can distinguish it from a
// legacy post_response record.
func (h chatCompletionHandler) finishIdempotencyCertified(claim *idempotencyClaim, status int, body []byte) {
	h.finishIdempotency(claim, status, markEvidenceCertified(body))
}

// finishIdempotencyCertifiedCommitted commits a response-bound fail-closed
// terminal response under the claim with the certified marker.
func (h chatCompletionHandler) finishIdempotencyCertifiedCommitted(claim *idempotencyClaim, status int, body []byte) {
	h.finishIdempotencyCommitted(claim, status, markEvidenceCertified(body))
}

func (h chatCompletionHandler) finishIdempotencyCapture(claim *idempotencyClaim, cw *capturingWriter) {
	h.idemp().FinishCapture(claim, cw)
}

// abandonIdempotency releases a pending claim on pre-provider fail-closed exits.
func (h chatCompletionHandler) abandonIdempotency(claim *idempotencyClaim) {
	h.idemp().Abandon(claim)
}

// finishIdempotencyCommitted commits a terminal response regardless of
// ShouldCommit, so a deterministic fail-closed 503 under the idempotency claim
// is replayed instead of allowing the same key to re-run the provider. On any
// failure the claim is deliberately left pending and its heartbeat keeps
// renewing: a blocked pending key prevents the same key from re-billing the
// provider. The tradeoff is that a process crash during this window falls back
// to lease/TTL expiry rather than an immediate release.
func (h chatCompletionHandler) finishIdempotencyCommitted(claim *idempotencyClaim, status int, body []byte) {
	if claim == nil {
		return
	}
	in := committedIdempotencyInput{id: h.idemp(), claim: claim, status: status, body: body}
	if int64(len(body)) > validation.MaxProviderResponseBytes {
		h.logCommittedIdempotencyWarning(claim, "idempotency commit skipped: response body exceeds limit")
		return
	}
	if in.id.Ledger != nil && in.claim.Ledger != nil {
		if h.finalizeCommittedLedger(in) {
			stopClaimHeartbeat(claim)
		}
		return
	}
	if h.commitIdempotencyRecord(in) {
		stopClaimHeartbeat(claim)
	}
}

type committedIdempotencyInput struct {
	id     chat.Idempotency
	claim  *idempotencyClaim
	status int
	body   []byte
}

func stopClaimHeartbeat(claim *idempotencyClaim) {
	if claim.Heartbeat == nil {
		return
	}
	claim.Heartbeat.Stop()
	claim.Heartbeat = nil
}

func (h chatCompletionHandler) finalizeCommittedLedger(in committedIdempotencyInput) bool {
	if in.id.Ledger == nil || in.claim.Ledger == nil {
		return false
	}
	ctx, cancel := committedIdempotencyContext(in.claim, in.id.CommitTimeout, in.id.Timeout)
	defer cancel()
	if err := in.id.Ledger.Finalize(ctx, *in.claim.Ledger, in.status, in.body); err != nil {
		h.logCommittedIdempotencyFailure(committedFailureLog{
			ctx: ctx, claim: in.claim, registry: in.id.Metrics,
			message: "idempotency ledger finalize failed", err: err,
		})
		return false
	}
	return true
}

func (h chatCompletionHandler) commitIdempotencyRecord(in committedIdempotencyInput) bool {
	if in.id.Store == nil {
		return false
	}
	ctx, cancel := committedIdempotencyContext(in.claim, in.id.CommitTimeout, in.id.Timeout)
	defer cancel()
	err := in.id.Store.Commit(ctx, idempotency.Token{OrgID: in.claim.OrgID, Key: in.claim.Key}, idempotency.Record{
		Fingerprint: in.claim.FP, Status: in.status, Body: in.body,
	})
	if err != nil {
		h.logCommittedIdempotencyFailure(committedFailureLog{
			ctx: ctx, claim: in.claim, registry: in.id.Metrics,
			message: "idempotency commit failed", err: err,
		})
		return false
	}
	return true
}

func committedIdempotencyContext(
	claim *idempotencyClaim,
	commitTimeout, timeout time.Duration,
) (context.Context, context.CancelFunc) {
	base := context.Background()
	if claim.RequestID != "" {
		base = reqid.WithRequestID(base, claim.RequestID)
	}
	if commitTimeout <= 0 {
		commitTimeout = idempotencyCASHTimeout(timeout)
	}
	return context.WithTimeout(base, commitTimeout)
}

func (h chatCompletionHandler) logCommittedIdempotencyWarning(claim *idempotencyClaim, message string) {
	if h.log == nil {
		return
	}
	ctx := context.Background()
	if claim.RequestID != "" {
		ctx = reqid.WithRequestID(ctx, claim.RequestID)
	}
	h.log.WarnCtx(ctx, message, "org_id", claim.OrgID.String(), "key_len", len(claim.Key))
}

type committedFailureLog struct {
	ctx      context.Context
	claim    *idempotencyClaim
	registry *metrics.ProxyRegistry
	message  string
	err      error
}

func (h chatCompletionHandler) logCommittedIdempotencyFailure(entry committedFailureLog) {
	if h.log != nil {
		h.log.WarnCtx(entry.ctx, entry.message,
			"org_id", entry.claim.OrgID.String(), "key_len", len(entry.claim.Key), "error", entry.err.Error())
	}
	if entry.registry != nil {
		entry.registry.IncIdempotency(metrics.IdempotencyRedisError)
	}
}
