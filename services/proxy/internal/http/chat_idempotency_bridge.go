package http

import (
	"context"
	"net/http"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/http/chat"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
)

type idempotencyClaim = chat.Claim
type capturingWriter = chat.CapturingWriter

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

func replayIdempotency(w http.ResponseWriter, rec idempotency.Record) {
	chat.Replay(w, rec)
}

func idempotencyCASHTimeout(claimBudget time.Duration) time.Duration {
	return chat.CASTimeout(claimBudget)
}

func (h chatCompletionHandler) finishIdempotency(claim *idempotencyClaim, status int, body []byte) {
	h.idemp().Finish(claim, status, body)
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
// is replayed instead of allowing the same key to re-run the provider. On a
// commit failure the claim is deliberately left pending rather than released:
// re-billing an already-answered request is worse than a stuck pending key.
func (h chatCompletionHandler) finishIdempotencyCommitted(claim *idempotencyClaim, status int, body []byte) {
	if claim == nil {
		return
	}
	stopClaimHeartbeat(claim)
	in := committedIdempotencyInput{id: h.idemp(), claim: claim, status: status, body: body}
	if int64(len(body)) > validation.MaxProviderResponseBytes {
		h.logCommittedIdempotencyWarning(claim, "idempotency commit skipped: response body exceeds limit")
		return
	}
	if h.finalizeCommittedLedger(in) {
		return
	}
	h.commitIdempotencyRecord(in)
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
	if in.id.Ledger == nil {
		return false
	}
	if in.claim.Ledger == nil {
		return false
	}
	ctx, cancel := committedIdempotencyContext(in.claim, in.id.CommitTimeout, in.id.Timeout)
	defer cancel()
	err := in.id.Ledger.Finalize(ctx, *in.claim.Ledger, in.status, in.body)
	if err != nil {
		h.logCommittedIdempotencyFailure(committedFailureLog{
			ctx: ctx, claim: in.claim, registry: in.id.Metrics,
			message: "idempotency ledger finalize failed", err: err,
		})
	}
	return true
}

func (h chatCompletionHandler) commitIdempotencyRecord(in committedIdempotencyInput) {
	if in.id.Store == nil {
		return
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
	}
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
