package chat

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	httpsession "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
)

const (
	idempotencyHeader    = "Idempotency-Key"
	maxIdempotencyKeyLen = 256
	msgInternalError     = "Internal error"
	msgLedgerUnavailable = "Idempotency ledger unavailable"
	// operationChatCompletion is the server-assigned ledger operation scope for
	// durable chat completion claims.
	operationChatCompletion = "chat.completion"
)

var marshalFingerprintJSON = json.Marshal

// Claim holds ownership or replay state for an Idempotency-Key.
// Replay=true means the caller must short-circuit and return Hit; otherwise
// the caller owns the key until Finish/FinishCapture commits or releases it.
type Claim struct {
	OrgID     uuid.UUID
	Key       string
	FP        idempotency.Fingerprint
	RequestID string
	Hit       idempotency.Record
	Replay    bool
	Ledger    *idempotency.ClaimToken
	// Heartbeat renews the durable claim lease while the owner is in flight.
	// Every terminal ledger write stops it first.
	Heartbeat *idempotency.LeaseHeartbeat
}

func (c *Claim) stopHeartbeat() {
	if c == nil || c.Heartbeat == nil {
		return
	}
	c.Heartbeat.Stop()
	c.Heartbeat = nil
}

// Idempotency wires Redis claim/commit/release for chat completions.
// Redis errors fail open (request proceeds without a claim) so availability
// is preferred over strict dedupe when the store is unreachable.
type Idempotency struct {
	Store         idempotency.Store
	Ledger        idempotency.Ledger
	Metrics       *metrics.ProxyRegistry
	Log           *logger.Logger
	DocsBase      string
	Timeout       time.Duration
	CommitTimeout time.Duration
	// HeartbeatInterval is the fallback claim-lease renewal interval when the
	// ledger does not expose one; zero uses the ledger/default lease interval.
	HeartbeatInterval time.Duration
}

// ParseKey validates the Idempotency-Key header.
func ParseKey(h http.Header) (key string, present bool, fieldErr *apierror.FieldError) {
	raw := strings.TrimSpace(h.Get(idempotencyHeader))
	if raw == "" {
		return "", false, nil
	}
	if utf8.RuneCountInString(raw) > maxIdempotencyKeyLen {
		return "", true, &apierror.FieldError{
			Field: "header.Idempotency-Key", Code: "TOO_LONG",
			Message: "Idempotency-Key must be at most 256 characters",
		}
	}
	return raw, true, nil
}

// FingerprintRequest hashes the chat fields that must match on replay.
func FingerprintRequest(parsed *llm.ChatCompletionRequest) (idempotency.Fingerprint, error) {
	return fingerprintRequest(parsed, "", false)
}

// fingerprintMessage is the message projection the fingerprint binds. Raw
// forwarded JSON is replaced by its digest (see rawJSONDigest).
type fingerprintMessage struct {
	Role       string `json:"role"`
	Content    string `json:"content"`
	ToolCalls  string `json:"tool_calls,omitempty"`
	ToolCallID string `json:"tool_call_id,omitempty"`
	Name       string `json:"name,omitempty"`
}

// rawJSONDigest binds a raw forwarded JSON document by its compacted bytes.
//
// The document must not be fed to the JCS canonicalizer: Tools, ToolChoice,
// and message ToolCalls are client-controlled up to the 1 MiB body cap, and the
// canonicalizer sorts object keys with an insertion sort, so a single object
// with tens of thousands of keys is quadratic CPU on the request path.
// json.Marshal on a RawMessage compacts insignificant whitespace in linear
// time (the normalization the pre-JCS code got for free), then SHA-256 binds
// the result. Invalid raw bytes fall back to the exact bytes: deterministic,
// never a panic.
func rawJSONDigest(raw json.RawMessage) string {
	if len(raw) == 0 {
		return ""
	}
	compact, err := json.Marshal(raw)
	if err != nil {
		compact = raw
	}
	sum := sha256.Sum256(compact)
	return "sha256:" + hex.EncodeToString(sum[:])
}

func fingerprintMessages(messages []llm.Message) []fingerprintMessage {
	projected := make([]fingerprintMessage, len(messages))
	for i, message := range messages {
		projected[i] = fingerprintMessage{
			Role:       message.Role,
			Content:    message.Content,
			ToolCalls:  rawJSONDigest(message.ToolCalls),
			ToolCallID: message.ToolCallID,
			Name:       message.Name,
		}
	}
	return projected
}

func fingerprintRequest(parsed *llm.ChatCompletionRequest, operation string, skipMemory bool) (idempotency.Fingerprint, error) {
	payload := struct {
		Operation   string               `json:"operation,omitempty"`
		Model       string               `json:"model"`
		Messages    []fingerprintMessage `json:"messages"`
		Stream      bool                 `json:"stream"`
		Temperature *float64             `json:"temperature"`
		MaxTokens   *int                 `json:"max_tokens"`
		SkipMemory  bool                 `json:"skip_memory,omitempty"`
		// Tools and ToolChoice change the upstream request, so they must change the
		// fingerprint: a reused Idempotency-Key with a different tool set would otherwise
		// replay a response that calls a tool the client no longer offers. They are
		// bound by digest, not canonicalized (rawJSONDigest).
		Tools      string `json:"tools,omitempty"`
		ToolChoice string `json:"tool_choice,omitempty"`
	}{
		Operation: operation,
		Model:     parsed.Model, Messages: fingerprintMessages(parsed.Messages), Stream: parsed.Stream,
		Temperature: parsed.Temperature, MaxTokens: parsed.MaxTokens, SkipMemory: skipMemory,
		Tools: rawJSONDigest(parsed.Tools), ToolChoice: rawJSONDigest(parsed.ToolChoice),
	}
	raw, err := marshalFingerprintJSON(payload)
	if err != nil {
		return "", err
	}
	return idempotency.FingerprintRequest(http.MethodPost, "/v1/chat/completions", raw)
}

// Resolve claims or replays an idempotency key. cont=false means a response was written.
func (id Idempotency) Resolve(
	w http.ResponseWriter,
	r *http.Request,
	parsed *llm.ChatCompletionRequest,
) (*Claim, bool) {
	key, present, fieldErr := ParseKey(r.Header)
	if !present {
		return id.resolveMissingKey(w, r, parsed)
	}
	if fieldErr != nil {
		writeValidation(validationWrite{w: w, r: r, docsBase: id.DocsBase, fields: []apierror.FieldError{*fieldErr}})
		return nil, false
	}
	if parsed.Stream {
		writeValidation(validationWrite{w: w, r: r, docsBase: id.DocsBase,
			fields: []apierror.FieldError{{Field: "stream", Code: "UNSUPPORTED_WITH_IDEMPOTENCY", Message: "Idempotency-Key requires stream=false"}},
			detail: "Idempotency-Key is not supported for streaming requests"})
		return nil, false
	}
	if id.Ledger != nil {
		return id.claimLedger(w, r, parsed, key)
	}
	if id.Store == nil {
		id.Metrics.IncIdempotency(metrics.IdempotencySkipped)
		return nil, true
	}
	return id.claim(w, r, parsed, key)
}

func (id Idempotency) resolveMissingKey(w http.ResponseWriter, r *http.Request, parsed *llm.ChatCompletionRequest) (*Claim, bool) {
	if id.Ledger == nil || parsed.Stream {
		id.Metrics.IncIdempotency(metrics.IdempotencySkipped)
		return nil, true
	}
	writeValidation(validationWrite{w: w, r: r, docsBase: id.DocsBase,
		fields: []apierror.FieldError{{Field: "header.Idempotency-Key", Code: "REQUIRED", Message: "Idempotency-Key is required for chat completions"}},
		detail: "Idempotency-Key is required when the durable idempotency profile is enabled"})
	return nil, false
}

type validationWrite struct {
	w        http.ResponseWriter
	r        *http.Request
	docsBase string
	fields   []apierror.FieldError
	detail   string
}

func writeValidation(p validationWrite) {
	apierror.WriteStatus(p.w, http.StatusBadRequest, apierror.CodeValidationError,
		"Request validation failed", reqID(p.r.Context()),
		apierror.WriteOpts{DocsBase: p.docsBase, FieldErrors: p.fields, Detail: p.detail})
}

func (id Idempotency) claimLedger(w http.ResponseWriter, r *http.Request, parsed *llm.ChatCompletionRequest, key string) (*Claim, bool) {
	principal, ok := ledgerPrincipal(r)
	if !ok {
		id.writeLedgerUnavailable(w, r)
		return nil, false
	}
	fp, err := fingerprintRequest(parsed, "chat", validation.SkipMemoryRequested(r.Header))
	if err != nil {
		id.writeFingerprintInvalid(w, r)
		return nil, false
	}
	ctx, cancel := context.WithTimeout(r.Context(), id.Timeout)
	defer cancel()
	out, err := id.Ledger.ClaimWithOperation(ctx, idempotency.ClaimRequest{
		Principal: principal, Key: key, RequestHash: string(fp), Operation: operationChatCompletion,
	})
	if err != nil {
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
		id.writeLedgerUnavailable(w, r)
		return nil, false
	}
	return id.applyLedgerOutcome(w, r, principal, key, fp, out)
}

func ledgerPrincipal(r *http.Request) (idempotency.Principal, bool) {
	orgID, ok := orgIDFromAuth(r)
	if !ok {
		return idempotency.Principal{}, false
	}
	result, ok := auth.FromContext(r.Context())
	if !ok || result.AgentID == uuid.Nil {
		return idempotency.Principal{}, false
	}
	return idempotency.Principal{OrgID: orgID, AgentID: result.AgentID}, true
}

// writeFingerprintInvalid classifies a canonicalization failure as a request
// error: only client input can put the parsed request outside the canonical
// domain, so a 500 would invite retries that can never succeed.
func (id Idempotency) writeFingerprintInvalid(w http.ResponseWriter, r *http.Request) {
	writeValidation(validationWrite{w: w, r: r, docsBase: id.DocsBase,
		fields: []apierror.FieldError{{Field: "body", Code: "NOT_CANONICALIZABLE",
			Message: "Request body is outside the canonical JSON domain"}},
		detail: "Request body cannot be canonicalized"})
}

func (id Idempotency) writeLedgerUnavailable(w http.ResponseWriter, r *http.Request) {
	apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded, msgLedgerUnavailable, reqID(r.Context()), apierror.WriteOpts{DocsBase: id.DocsBase})
}

func (id Idempotency) applyLedgerOutcome(w http.ResponseWriter, r *http.Request, principal idempotency.Principal, key string, fp idempotency.Fingerprint, out idempotency.ClaimOutcome) (*Claim, bool) {
	base := &Claim{OrgID: principal.OrgID, Key: key, FP: fp, RequestID: reqID(r.Context())}
	switch out.Kind {
	case idempotency.ClaimOwned:
		id.Metrics.IncIdempotency(metrics.IdempotencyMiss)
		base.Ledger = &out.Claim
		base.Heartbeat = id.startLedgerHeartbeat(r.Context(), principal.OrgID, key, out.Claim)
		return base, true
	case idempotency.ClaimReplay:
		id.Metrics.IncIdempotency(metrics.IdempotencyHit)
		base.Replay = true
		base.Hit = idempotency.Record{Status: out.Status, Body: out.Response}
		return base, true
	case idempotency.ClaimConflict:
		id.Metrics.IncIdempotency(metrics.IdempotencyConflict)
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyKeyReuse, "Idempotency-Key was already used with a different request", reqID(r.Context()), apierror.WriteOpts{DocsBase: id.DocsBase})
	case idempotency.ClaimInProgress:
		id.Metrics.IncIdempotency(metrics.IdempotencyInProgress)
		if out.RetryAfter > 0 {
			w.Header().Set("Retry-After", fmt.Sprintf("%d", int(out.RetryAfter.Seconds())+1))
		}
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyInProgress, "A request with this Idempotency-Key is still in progress", reqID(r.Context()), apierror.WriteOpts{DocsBase: id.DocsBase})
	case idempotency.ClaimTerminalFailed:
		id.Metrics.IncIdempotency(metrics.IdempotencyTerminalFailure)
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyTerminalFailure, "A previous request with this Idempotency-Key reached a terminal failure", reqID(r.Context()), apierror.WriteOpts{DocsBase: id.DocsBase})
	default:
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
		id.writeLedgerUnavailable(w, r)
	}
	return nil, false
}
func (id Idempotency) claim(
	w http.ResponseWriter,
	r *http.Request,
	parsed *llm.ChatCompletionRequest,
	key string,
) (*Claim, bool) {
	orgID, ok := orgIDFromAuth(r)
	if !ok {
		id.Metrics.IncIdempotency(metrics.IdempotencySkipped)
		return nil, true
	}
	fp, err := FingerprintRequest(parsed)
	if err != nil {
		id.writeFingerprintInvalid(w, r)
		return nil, false
	}
	out, err := id.claimWithTimeout(r.Context(), orgID, key, fp)
	if err != nil {
		id.Log.WarnCtx(r.Context(), "idempotency claim failed; fail-open",
			"org_id", orgID.String(), "key_len", len(key), "error", err.Error())
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
		return nil, true
	}
	return id.handleOutcome(claimOutcomeParams{
		w: w, r: r, orgID: orgID, key: key, fp: fp, out: out,
	})
}

func orgIDFromAuth(r *http.Request) (uuid.UUID, bool) {
	res, ok := auth.FromContext(r.Context())
	if !ok {
		return uuid.Nil, false
	}
	if res.OrgID == uuid.Nil {
		return uuid.Nil, false
	}
	return res.OrgID, true
}

func (id Idempotency) claimWithTimeout(
	parent context.Context,
	orgID uuid.UUID,
	key string,
	fp idempotency.Fingerprint,
) (idempotency.Outcome, error) {
	ctx, cancel := context.WithTimeout(parent, id.Timeout)
	defer cancel()
	start := time.Now()
	out, err := id.Store.Claim(ctx, idempotency.Token{OrgID: orgID, Key: key}, fp)
	id.Metrics.ObserveIdempotencyDurationSeconds(time.Since(start).Seconds())
	return out, err
}

type claimOutcomeParams struct {
	w     http.ResponseWriter
	r     *http.Request
	orgID uuid.UUID
	key   string
	fp    idempotency.Fingerprint
	out   idempotency.Outcome
}

func (id Idempotency) handleOutcome(p claimOutcomeParams) (*Claim, bool) {
	base := &Claim{
		OrgID: p.orgID, Key: p.key, FP: p.fp,
		RequestID: reqID(p.r.Context()),
	}
	switch p.out.Kind {
	case idempotency.KindMiss:
		id.Metrics.IncIdempotency(metrics.IdempotencyMiss)
		return base, true
	case idempotency.KindHit:
		id.Metrics.IncIdempotency(metrics.IdempotencyHit)
		base.Hit = p.out.Record
		base.Replay = true
		return base, true
	case idempotency.KindConflict:
		id.Metrics.IncIdempotency(metrics.IdempotencyConflict)
		apierror.WriteStatus(p.w, http.StatusConflict, apierror.CodeIdempotencyKeyReuse,
			"Idempotency-Key was already used with a different request", reqID(p.r.Context()),
			apierror.WriteOpts{DocsBase: id.DocsBase})
		return nil, false
	case idempotency.KindInProgress:
		id.Metrics.IncIdempotency(metrics.IdempotencyInProgress)
		apierror.WriteStatus(p.w, http.StatusConflict, apierror.CodeIdempotencyInProgress,
			"A request with this Idempotency-Key is still in progress", reqID(p.r.Context()),
			apierror.WriteOpts{DocsBase: id.DocsBase, Detail: "retry after a short backoff"})
		return nil, false
	default:
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
		return nil, true
	}
}

// Replay writes a cached idempotent response body.
func Replay(w http.ResponseWriter, rec idempotency.Record) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(rec.Status)
	httpsession.WriteJSONBody(w, rec.Body)
}

// ShouldCommit reports whether status is terminal for caching.
// Transient 429 and 5xx are not cached so clients can retry the same key.
func ShouldCommit(status int) bool {
	if status == http.StatusTooManyRequests || status >= 500 {
		return false
	}
	return status >= 200 && status < 500
}

// Finish commits or releases after the provider response.
// Transient 429/5xx and oversize bodies release so clients can retry the same key.
func (id Idempotency) Finish(claim *Claim, status int, body []byte) {
	if id.Ledger != nil {
		id.finishLedger(claim, status, body)
		return
	}
	if claim == nil || id.Store == nil {
		return
	}
	if !ShouldCommit(status) {
		id.release(claim)
		return
	}
	if int64(len(body)) > validation.MaxProviderResponseBytes {
		id.release(claim)
		return
	}
	id.commit(claim, status, body)
}

func (id Idempotency) heartbeatInterval() time.Duration {
	if p, ok := id.Ledger.(interface{ HeartbeatInterval() time.Duration }); ok {
		if d := p.HeartbeatInterval(); d > 0 {
			return d
		}
	}
	return id.HeartbeatInterval
}

func (id Idempotency) startLedgerHeartbeat(
	parent context.Context,
	orgID uuid.UUID,
	key string,
	claim idempotency.ClaimToken,
) *idempotency.LeaseHeartbeat {
	if id.Ledger == nil {
		return nil
	}
	log := id.Log
	logCtx := context.WithoutCancel(parent)
	return idempotency.StartHeartbeat(parent, idempotency.HeartbeatOptions{
		Ledger:   id.Ledger,
		Claim:    claim,
		Interval: id.heartbeatInterval(),
		OnError: func(err error) {
			if log != nil {
				log.WarnCtx(logCtx, "idempotency claim heartbeat failed",
					"org_id", orgID.String(), "key_len", len(key), "error", err.Error())
			}
		},
		OnLost: func() {
			if log != nil {
				log.WarnCtx(logCtx, "idempotency claim lease lost",
					"org_id", orgID.String(), "key_len", len(key))
			}
		},
	})
}

func (id Idempotency) finishLedger(claim *Claim, status int, body []byte) {
	if claim == nil || claim.Ledger == nil {
		return
	}
	claim.stopHeartbeat()
	if !ShouldCommit(status) || int64(len(body)) > validation.MaxProviderResponseBytes {
		id.releaseLedger(claim)
		return
	}
	ctx, cancel := id.redisOpContext(claim)
	defer cancel()
	if err := id.Ledger.Finalize(ctx, *claim.Ledger, status, body); err != nil {
		if id.Log != nil {
			id.Log.WarnCtx(ctx, "idempotency ledger finalize failed", "org_id", claim.OrgID.String(), "key_len", len(claim.Key), "error", err.Error())
		}
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
	}
}

func (id Idempotency) releaseLedger(claim *Claim) {
	claim.stopHeartbeat()
	ctx, cancel := id.redisOpContext(claim)
	defer cancel()
	if err := id.Ledger.Release(ctx, *claim.Ledger); err != nil {
		if id.Log != nil {
			id.Log.WarnCtx(ctx, "idempotency ledger release failed", "org_id", claim.OrgID.String(), "key_len", len(claim.Key), "error", err.Error())
		}
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
	}
}

// Abandon releases a pending claim without committing a response. Used on
// fail-closed exits before the provider call (credentials, budget admission):
// a retry with the same Idempotency-Key must not see IDEMPOTENCY_IN_PROGRESS.
func (id Idempotency) Abandon(claim *Claim) {
	if claim == nil {
		return
	}
	if id.Ledger != nil && claim.Ledger != nil {
		id.releaseLedger(claim)
		return
	}
	if id.Store != nil {
		id.release(claim)
	}
}

// FinishCapture commits a captured response, or releases when the capture was
// capped (nil body is not treated as an empty successful body).
func (id Idempotency) FinishCapture(claim *Claim, cw *CapturingWriter) {
	if cw == nil {
		return
	}
	if cw.ExceededLimit() {
		if claim != nil && id.Ledger != nil && claim.Ledger != nil {
			id.releaseLedger(claim)
		} else if claim != nil && id.Store != nil {
			id.release(claim)
		}
		return
	}
	id.Finish(claim, cw.Status, cw.CapturedBody())
}

// redisOpContext builds a detached context for post-response Redis commit/release.
// context.Background is intentional: the request context is already cancelled at
// this point, but the Redis CAS operation must complete to avoid stuck pending keys.
// request_id is propagated for log correlation.
func (id Idempotency) redisOpContext(claim *Claim) (context.Context, context.CancelFunc) {
	base := context.Background()
	if claim.RequestID != "" {
		base = reqid.WithRequestID(base, claim.RequestID)
	}
	timeout := id.CommitTimeout
	if timeout <= 0 {
		timeout = CASTimeout(id.Timeout)
	}
	return context.WithTimeout(base, timeout)
}

// CASTimeout budgets WATCH+GET+MULTI retries for commit/release (off hot path).
func CASTimeout(claimBudget time.Duration) time.Duration {
	const (
		casMaxTries  = 3
		rttsPerTry   = 3
		minCASBudget = 500 * time.Millisecond
	)
	budget := claimBudget * casMaxTries * rttsPerTry
	if budget < minCASBudget {
		return minCASBudget
	}
	return budget
}

func (id Idempotency) commit(claim *Claim, status int, body []byte) {
	cctx, cancel := id.redisOpContext(claim)
	defer cancel()
	start := time.Now()
	err := id.Store.Commit(cctx, idempotency.Token{OrgID: claim.OrgID, Key: claim.Key}, idempotency.Record{
		Fingerprint: claim.FP, Status: status, Body: body,
	})
	id.Metrics.ObserveIdempotencyDurationSeconds(time.Since(start).Seconds())
	if err != nil {
		id.Log.WarnCtx(cctx, "idempotency commit failed",
			"org_id", claim.OrgID.String(), "key_len", len(claim.Key), "error", err.Error())
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
	}
}

func (id Idempotency) release(claim *Claim) {
	cctx, cancel := id.redisOpContext(claim)
	defer cancel()
	err := id.Store.Release(cctx, idempotency.Token{OrgID: claim.OrgID, Key: claim.Key}, claim.FP)
	if err != nil {
		id.Log.WarnCtx(cctx, "idempotency release failed",
			"org_id", claim.OrgID.String(), "key_len", len(claim.Key), "error", err.Error())
		id.Metrics.IncIdempotency(metrics.IdempotencyRedisError)
	}
}

func reqID(ctx context.Context) string {
	id, _ := reqid.FromContext(ctx)
	return id
}

// CapturingWriter records status and body while forwarding to the client.
type CapturingWriter struct {
	http.ResponseWriter
	Status int
	body   bytes.Buffer
	capped bool
}

// WriteHeader records and forwards only the first status code, matching
// net/http semantics so a replay cannot advertise a status the client did not
// receive.
func (c *CapturingWriter) WriteHeader(status int) {
	if c.Status != 0 {
		return
	}
	c.Status = status
	c.ResponseWriter.WriteHeader(status)
}

// Write buffers (capped) and forwards bytes to the client.
func (c *CapturingWriter) Write(p []byte) (int, error) {
	if c.Status == 0 {
		c.Status = http.StatusOK
	}
	if !c.capped && int64(c.body.Len()+len(p)) <= validation.MaxProviderResponseBytes {
		_, _ = c.body.Write(p)
	} else {
		c.capped = true
		c.body.Reset()
	}
	return c.ResponseWriter.Write(p)
}

// Flush implements http.Flusher when the underlying writer supports it.
func (c *CapturingWriter) Flush() {
	if f, ok := c.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

// ExceededLimit reports whether the capture was discarded for size.
func (c *CapturingWriter) ExceededLimit() bool {
	return c.capped
}

// CapturedBody returns the buffered body, or nil when capped.
func (c *CapturingWriter) CapturedBody() []byte {
	if c.capped {
		return nil
	}
	return c.body.Bytes()
}
