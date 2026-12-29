package http

import (
	"net/http"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/http/chat"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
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
