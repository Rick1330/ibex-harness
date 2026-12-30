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
	if claim.Heartbeat != nil {
		claim.Heartbeat.Stop()
		claim.Heartbeat = nil
	}
	id := h.idemp()
	if int64(len(body)) > validation.MaxProviderResponseBytes {
		h.logCommittedIdempotencyWarning(claim, "idempotency commit skipped: response body exceeds limit")
		return
	}
	if id.Ledger != nil && claim.Ledger != nil {
		ctx, cancel := committedIdempotencyContext(claim, id.CommitTimeout, id.Timeout)
		defer cancel()
		if err := id.Ledger.Finalize(ctx, *claim.Ledger, status, body); err != nil {
			h.logCommittedIdempotencyFailure(ctx, claim, id.Metrics, "idempotency ledger finalize failed", err)
		}
		return
	}
	if id.Store != nil {
		ctx, cancel := committedIdempotencyContext(claim, id.CommitTimeout, id.Timeout)
		defer cancel()
		err := id.Store.Commit(ctx, idempotency.Token{OrgID: claim.OrgID, Key: claim.Key}, idempotency.Record{
			Fingerprint: claim.FP, Status: status, Body: body,
		})
		if err != nil {
			h.logCommittedIdempotencyFailure(ctx, claim, id.Metrics, "idempotency commit failed", err)
		}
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

func (h chatCompletionHandler) logCommittedIdempotencyFailure(
	ctx context.Context,
	claim *idempotencyClaim,
	registry *metrics.ProxyRegistry,
	message string,
	err error,
) {
	if h.log != nil {
		h.log.WarnCtx(ctx, message, "org_id", claim.OrgID.String(), "key_len", len(claim.Key), "error", err.Error())
	}
	if registry != nil {
		registry.IncIdempotency(metrics.IdempotencyRedisError)
	}
}
