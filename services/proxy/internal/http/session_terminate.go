package http

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/packages/session"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionbuffer"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionenqueue"
	"github.com/google/uuid"
)

type terminateRequestBody struct {
	Reason string `json:"reason"`
	Status string `json:"status"`
}

type terminateResponseData struct {
	SessionID    string `json:"session_id"`
	FinalStatus  string `json:"final_status"`
	TerminatedAt string `json:"terminated_at"`
}

type sessionTerminateHandler struct {
	store             session.Store
	buffer            *extractionbuffer.Buffer
	enqueue           *extractionenqueue.Client
	log               *logger.Logger
	metrics           *metrics.ProxyRegistry
	docsBase          string
	ledger            idempotency.Ledger
	heartbeatInterval time.Duration
	enqueueFlight     *terminateEnqueueFlight // optional; defaults to process-wide gate
	enqueueDone       func()                  // test hook: every afterTerminateEnqueue exit
	releaseTimeout    time.Duration           // optional; zero uses sessionTerminateReleaseTimeout
}

// terminateEnqueueFlight coalesces in-flight terminate→enqueue work per session so
// concurrent CompleteOK/CompleteNoop paths cannot dispatch duplicate Celery tasks.
// After the owner finishes (success or failure), waiters re-claim so transient
// failures remain retryable and a successful Ack leaves followers with an empty peek.
type terminateEnqueueFlight struct {
	mu sync.Mutex
	m  map[string]*sync.WaitGroup
}

const sessionTerminateValidationMessage = "Request validation failed"

// operationSessionTerminate is the server-assigned ledger operation scope for
// durable session termination claims.
const operationSessionTerminate = "session.terminate"

// sessionTerminateReleaseTimeout bounds the detached ledger release on the
// failed-termination path. The request context may already be cancelled, but a
// saturated database pool must not hang the handler or leave cleanup unbounded.
const sessionTerminateReleaseTimeout = 2 * time.Second

func newTerminateEnqueueFlight() *terminateEnqueueFlight {
	return &terminateEnqueueFlight{m: make(map[string]*sync.WaitGroup)}
}

var defaultTerminateEnqueueFlight = newTerminateEnqueueFlight()

func (f *terminateEnqueueFlight) Do(key string, fn func()) {
	for {
		f.mu.Lock()
		if wg, ok := f.m[key]; ok {
			f.mu.Unlock()
			wg.Wait()
			continue
		}
		wg := &sync.WaitGroup{}
		wg.Add(1)
		f.m[key] = wg
		f.mu.Unlock()
		func() {
			defer func() {
				wg.Done()
				f.mu.Lock()
				delete(f.m, key)
				f.mu.Unlock()
			}()
			fn()
		}()
		return
	}
}

type terminateIdentity struct {
	orgID      uuid.UUID
	agentID    uuid.UUID
	externalID string
	requestID  string
}

func (h sessionTerminateHandler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if !requireMethod(w, r, http.MethodPost, h.docsBase) {
		return
	}
	id, ok := h.resolveTerminateIdentity(w, r)
	if !ok {
		return
	}
	body, ok := h.validateTerminateBody(w, r, id.requestID)
	if !ok {
		return
	}
	claim, handled := h.admitTermination(w, r, id, body)
	if handled {
		return
	}
	if h.writeClaimOutcome(w, r, id, claim) {
		return
	}
	heartbeat := h.startTerminationHeartbeat(r.Context(), id, claim)
	result, sessionID, ok := h.completeSession(w, r, id)
	if !ok {
		h.releaseOwnedTermination(r.Context(), claim, heartbeat)
		return
	}
	response := terminateOKBody(id.externalID)
	stopLeaseHeartbeat(heartbeat)
	if !h.finalizeTermination(w, r, id, claim, response) {
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, bytes.NewReader(response)) // nosemgrep: go.lang.security.audit.xss.no-direct-write-to-responsewriter.no-direct-write-to-responsewriter
	// OK: first completion. Noop: recover retained turns after a prior failed enqueue.
	if result == session.CompleteOK || result == session.CompleteNoop {
		bg := context.WithoutCancel(r.Context())
		go h.afterTerminateEnqueue(bg, terminateEnqueueJob{
			orgID: id.orgID, agentID: id.agentID, sessionID: sessionID,
			externalID: id.externalID, requestID: id.requestID,
		})
	}
}

func stopLeaseHeartbeat(heartbeat *idempotency.LeaseHeartbeat) {
	if heartbeat != nil {
		heartbeat.Stop()
	}
}

func (h sessionTerminateHandler) heartbeatIntervalForLedger() time.Duration {
	if p, ok := h.ledger.(interface{ HeartbeatInterval() time.Duration }); ok {
		if d := p.HeartbeatInterval(); d > 0 {
			return d
		}
	}
	return h.heartbeatInterval
}

func (h sessionTerminateHandler) startTerminationHeartbeat(
	parent context.Context,
	id terminateIdentity,
	claim idempotency.ClaimOutcome,
) *idempotency.LeaseHeartbeat {
	if h.ledger == nil || claim.Kind != idempotency.ClaimOwned {
		return nil
	}
	log := h.log
	logCtx := context.WithoutCancel(parent)
	return idempotency.StartHeartbeat(parent, idempotency.HeartbeatOptions{
		Ledger:   h.ledger,
		Claim:    claim.Claim,
		Interval: h.heartbeatIntervalForLedger(),
		OnError: func(err error) {
			if log != nil {
				log.WarnCtx(logCtx, "idempotency claim heartbeat failed",
					"org_id", id.orgID.String(), "error", err.Error())
			}
		},
		OnLost: func() {
			if log != nil {
				log.WarnCtx(logCtx, "idempotency claim lease lost",
					"org_id", id.orgID.String())
			}
		},
	})
}

func (h sessionTerminateHandler) terminationReleaseTimeout() time.Duration {
	if h.releaseTimeout > 0 {
		return h.releaseTimeout
	}
	return sessionTerminateReleaseTimeout
}

// releaseOwnedTermination stops the heartbeat and releases an owned claim when
// the terminate cannot proceed, so a retry is not blocked behind the lease. The
// release is detached from request cancellation but bounded by a short timeout
// so database pool exhaustion cannot hang the HTTP response.
func (h sessionTerminateHandler) releaseOwnedTermination(
	parent context.Context,
	claim idempotency.ClaimOutcome,
	heartbeat *idempotency.LeaseHeartbeat,
) {
	stopLeaseHeartbeat(heartbeat)
	if h.ledger == nil || claim.Kind != idempotency.ClaimOwned {
		return
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(parent), h.terminationReleaseTimeout())
	defer cancel()
	if err := h.ledger.Release(ctx, claim.Claim); err != nil && h.log != nil {
		h.log.WarnCtx(ctx, "idempotency ledger release failed",
			"org_id", claim.Claim.Principal.OrgID.String(),
			"error_class", sanitizedReleaseErrorClass(err))
	}
}

func sanitizedReleaseErrorClass(err error) string {
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		return "timeout"
	case errors.Is(err, context.Canceled):
		return "canceled"
	default:
		return "release_failed"
	}
}

func (h sessionTerminateHandler) finalizeTermination(w http.ResponseWriter, r *http.Request, id terminateIdentity, claim idempotency.ClaimOutcome, response []byte) bool {
	if h.ledger == nil {
		return true
	}
	if err := h.ledger.Finalize(context.WithoutCancel(r.Context()), claim.Claim, http.StatusOK, response); err != nil {
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded,
			"Idempotency finalize failed", id.requestID, apierror.WriteOpts{DocsBase: h.docsBase})
		return false
	}
	return true
}

func (h sessionTerminateHandler) admitTermination(w http.ResponseWriter, r *http.Request, id terminateIdentity, body terminateRequestBody) (idempotency.ClaimOutcome, bool) {
	if h.ledger == nil {
		return idempotency.ClaimOutcome{}, false
	}
	key := strings.TrimSpace(r.Header.Get("Idempotency-Key"))
	// Runes, not bytes: the ledger column and every other runtime bound the
	// key by characters, so a 256-character multibyte key is valid here too.
	if key == "" || utf8.RuneCountInString(key) > 256 {
		detail := "Idempotency-Key is required for session termination"
		if utf8.RuneCountInString(key) > 256 {
			detail = "Idempotency-Key must be 256 characters or fewer"
		}
		apierror.WriteStatus(w, http.StatusBadRequest, apierror.CodeValidationError, sessionTerminateValidationMessage, id.requestID,
			apierror.WriteOpts{Detail: detail, DocsBase: h.docsBase})
		return idempotency.ClaimOutcome{}, true
	}
	requestHash, err := terminateRequestFingerprint(id, body)
	if err != nil {
		apierror.WriteStatus(w, http.StatusInternalServerError, apierror.CodeInternalError,
			msgInternalError, id.requestID, apierror.WriteOpts{DocsBase: h.docsBase})
		return idempotency.ClaimOutcome{}, true
	}
	claim, err := h.ledger.ClaimWithOperation(r.Context(), idempotency.ClaimRequest{
		Principal: idempotency.Principal{OrgID: id.orgID, AgentID: id.agentID},
		Key:       key, RequestHash: string(requestHash), Operation: operationSessionTerminate,
	})
	if err != nil {
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded, "Idempotency ledger unavailable", id.requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return idempotency.ClaimOutcome{}, true
	}
	return claim, false
}

// terminateRequestFingerprint binds one termination request to the shared
// request-idempotency-core.v1 envelope. The external session id is part of the
// payload, not the path, so two sessions terminated under the same key with the
// same body still conflict.
func terminateRequestFingerprint(id terminateIdentity, body terminateRequestBody) (idempotency.Fingerprint, error) {
	payload, err := json.Marshal(struct {
		SessionID string `json:"session_id"`
		Reason    string `json:"reason"`
		Status    string `json:"status"`
	}{SessionID: id.externalID, Reason: body.Reason, Status: body.Status})
	if err != nil {
		return "", err
	}
	return idempotency.FingerprintRequest(http.MethodPost, "/v1/sessions/{session_id}/terminate", payload)
}

func (h sessionTerminateHandler) writeClaimOutcome(w http.ResponseWriter, r *http.Request, id terminateIdentity, claim idempotency.ClaimOutcome) bool {
	if h.ledger == nil {
		return false
	}
	switch claim.Kind {
	case idempotency.ClaimReplay:
		h.recoverReplayEnqueue(r.Context(), id)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(claim.Status)
		_, _ = io.Copy(w, bytes.NewReader(claim.Response)) // nosemgrep: go.lang.security.audit.xss.no-direct-write-to-responsewriter.no-direct-write-to-responsewriter
		return true
	case idempotency.ClaimConflict:
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyKeyReuse, "Idempotency-Key was already used with a different request", id.requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return true
	case idempotency.ClaimInProgress:
		if claim.RetryAfter > 0 {
			w.Header().Set("Retry-After", fmt.Sprintf("%d", int(claim.RetryAfter.Seconds())+1))
		}
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyInProgress, "A request with this Idempotency-Key is still in progress", id.requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return true
	case idempotency.ClaimTerminalFailed:
		apierror.WriteStatus(w, http.StatusConflict, apierror.CodeIdempotencyTerminalFailure, "A previous request with this Idempotency-Key reached a terminal failure", id.requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return true
	case idempotency.ClaimOwned:
		return false
	default:
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded, "Idempotency ledger unavailable", id.requestID,
			apierror.WriteOpts{DocsBase: h.docsBase})
		return true
	}
}

func (h sessionTerminateHandler) recoverReplayEnqueue(parent context.Context, id terminateIdentity) {
	if h.store == nil {
		return
	}
	result, sessionID, err := h.store.CompleteByExternalID(parent, id.orgID, id.agentID, id.externalID)
	if err != nil {
		if h.log != nil {
			h.log.WarnCtx(parent, "idempotent termination replay recovery lookup failed", "error", err, "external_id", id.externalID)
		}
		return
	}
	if result != session.CompleteOK && result != session.CompleteNoop {
		return
	}
	go h.afterTerminateEnqueue(context.WithoutCancel(parent), terminateEnqueueJob{
		orgID: id.orgID, agentID: id.agentID, sessionID: sessionID,
		externalID: id.externalID, requestID: id.requestID,
	})
}

func (h sessionTerminateHandler) resolveTerminateIdentity(
	w http.ResponseWriter, r *http.Request,
) (terminateIdentity, bool) {
	requestID := requestIDFromContext(r.Context())
	externalID := strings.TrimSpace(r.PathValue("session_id"))
	if externalID == "" {
		apierror.WriteStatus(w, http.StatusBadRequest, apierror.CodeValidationError,
			sessionTerminateValidationMessage, requestID,
			apierror.WriteOpts{Detail: "session_id path parameter is required", DocsBase: h.docsBase})
		return terminateIdentity{}, false
	}
	authRes, ok := auth.FromContext(r.Context())
	if !ok {
		apierror.WriteStatus(w, http.StatusInternalServerError, apierror.CodeInternalError,
			msgInternalError, requestID,
			apierror.WriteOpts{Detail: "missing auth context", DocsBase: h.docsBase})
		return terminateIdentity{}, false
	}
	agent, ok := AgentFromContext(r.Context())
	if !ok {
		apierror.WriteStatus(w, http.StatusInternalServerError, apierror.CodeInternalError,
			msgInternalError, requestID,
			apierror.WriteOpts{Detail: "missing agent context", DocsBase: h.docsBase})
		return terminateIdentity{}, false
	}
	return terminateIdentity{
		orgID: authRes.OrgID, agentID: agent.ID, externalID: externalID, requestID: requestID,
	}, true
}

func (h sessionTerminateHandler) validateTerminateBody(
	w http.ResponseWriter, r *http.Request, requestID string,
) (terminateRequestBody, bool) {
	body, ok := parseTerminateBody(w, r, requestID, h.docsBase)
	if !ok {
		return terminateRequestBody{}, false
	}
	if body.Status != session.StatusCompleted {
		apierror.WriteStatus(w, http.StatusBadRequest, apierror.CodeValidationError,
			sessionTerminateValidationMessage, requestID,
			apierror.WriteOpts{Detail: `status must be "completed"`, DocsBase: h.docsBase})
		return terminateRequestBody{}, false
	}
	return body, true
}

func (h sessionTerminateHandler) completeSession(
	w http.ResponseWriter, r *http.Request, id terminateIdentity,
) (session.CompleteResult, uuid.UUID, bool) {
	if h.store == nil {
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded,
			"Session store unavailable", id.requestID, apierror.WriteOpts{DocsBase: h.docsBase})
		return 0, uuid.Nil, false
	}
	result, sessionID, err := h.store.CompleteByExternalID(r.Context(), id.orgID, id.agentID, id.externalID)
	if err != nil {
		if h.log != nil {
			h.log.ErrorCtx(r.Context(), "session complete failed", "error", err)
		}
		apierror.WriteStatus(w, http.StatusServiceUnavailable, apierror.CodeServiceDegraded,
			"Session terminate failed", id.requestID, apierror.WriteOpts{DocsBase: h.docsBase})
		return 0, uuid.Nil, false
	}
	if result == session.CompleteNotFound {
		apierror.WriteStatus(w, http.StatusNotFound, apierror.CodeInvalidRequest,
			"Session not found", id.requestID, apierror.WriteOpts{DocsBase: h.docsBase})
		return 0, uuid.Nil, false
	}
	return result, sessionID, true
}

func parseTerminateBody(w http.ResponseWriter, r *http.Request, requestID, docsBase string) (terminateRequestBody, bool) {
	defer func() { _ = r.Body.Close() }()
	raw, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
	if err != nil {
		apierror.WriteStatus(w, http.StatusBadRequest, apierror.CodeInvalidJSON,
			"Malformed JSON in request body", requestID, apierror.WriteOpts{DocsBase: docsBase})
		return terminateRequestBody{}, false
	}
	var body terminateRequestBody
	if err := json.Unmarshal(raw, &body); err != nil {
		apierror.WriteStatus(w, http.StatusBadRequest, apierror.CodeInvalidJSON,
			"Malformed JSON in request body", requestID, apierror.WriteOpts{DocsBase: docsBase})
		return terminateRequestBody{}, false
	}
	body.Status = strings.TrimSpace(body.Status)
	return body, true
}

func terminateOKBody(externalID string) []byte {
	body, _ := json.Marshal(map[string]any{
		"data": terminateResponseData{
			SessionID:    externalID,
			FinalStatus:  session.StatusCompleted,
			TerminatedAt: time.Now().UTC().Format(time.RFC3339Nano),
		},
	})
	return append(body, '\n')
}

type terminateEnqueueJob struct {
	orgID      uuid.UUID
	agentID    uuid.UUID
	sessionID  uuid.UUID
	externalID string
	requestID  string
}

func (h sessionTerminateHandler) afterTerminateEnqueue(parent context.Context, job terminateEnqueueJob) {
	defer h.signalEnqueueDone()
	run := func() { h.runAfterTerminateEnqueue(parent, job) }
	if job.sessionID == uuid.Nil {
		run()
		return
	}
	h.flight().Do(job.sessionID.String(), run)
}

func (h sessionTerminateHandler) signalEnqueueDone() {
	if h.enqueueDone != nil {
		h.enqueueDone()
	}
}

func (h sessionTerminateHandler) flight() *terminateEnqueueFlight {
	if h.enqueueFlight != nil {
		return h.enqueueFlight
	}
	return defaultTerminateEnqueueFlight
}

func (h sessionTerminateHandler) runAfterTerminateEnqueue(parent context.Context, job terminateEnqueueJob) {
	ctx, cancel := context.WithTimeout(parent, extractionenqueue.DefaultTimeout+time.Second)
	defer cancel()
	if job.requestID != "" {
		ctx = reqid.WithRequestID(ctx, job.requestID)
	}
	snap, ok := h.loadEnqueueSnapshot(ctx, job)
	if !ok {
		return
	}
	h.dispatchEnqueue(ctx, job, snap)
}

func (h sessionTerminateHandler) loadEnqueueSnapshot(
	ctx context.Context, job terminateEnqueueJob,
) (extractionbuffer.Snapshot, bool) {
	snap, err := h.peekSnapshot(ctx, job)
	if err != nil {
		h.recordEnqueue("failed", "buffer_read")
		if h.log != nil {
			h.log.WarnCtx(ctx, "extraction buffer peek failed", "error", err, "external_id", job.externalID)
		}
		return extractionbuffer.Snapshot{}, false
	}
	if len(snap.Turns) == 0 {
		h.recordEnqueue("skipped", "empty_buffer")
		return extractionbuffer.Snapshot{}, false
	}
	return snap, true
}

func (h sessionTerminateHandler) dispatchEnqueue(
	ctx context.Context, job terminateEnqueueJob, snap extractionbuffer.Snapshot,
) {
	if !h.enqueueReady() {
		h.recordEnqueue("skipped", "disabled")
		return
	}
	if err := h.postEnqueue(ctx, job, snap.Turns); err != nil {
		h.failEnqueue(ctx, job, err)
		return
	}
	h.ackAfterSuccess(ctx, job, snap.Raw)
}

func (h sessionTerminateHandler) enqueueReady() bool {
	if h.enqueue == nil {
		return false
	}
	return h.enqueue.Enabled()
}

func (h sessionTerminateHandler) failEnqueue(ctx context.Context, job terminateEnqueueJob, err error) {
	h.recordEnqueue("failed", "http")
	if h.log == nil {
		return
	}
	h.log.WarnCtx(ctx, "extraction enqueue failed; buffer retained",
		"error", err, "session_id", job.sessionID.String())
}

func (h sessionTerminateHandler) ackAfterSuccess(ctx context.Context, job terminateEnqueueJob, raw string) {
	err := h.ackSnapshot(ctx, job, raw)
	if err != nil {
		h.warnAck(ctx, job, err)
	}
	h.recordEnqueue("success", "ok")
}

func (h sessionTerminateHandler) warnAck(ctx context.Context, job terminateEnqueueJob, err error) {
	if h.log == nil {
		return
	}
	h.log.WarnCtx(ctx, "extraction buffer ack failed after enqueue",
		"error", err, "external_id", job.externalID)
}

func (h sessionTerminateHandler) postEnqueue(
	ctx context.Context, job terminateEnqueueJob, turns []extractionbuffer.Turn,
) error {
	// Single attempt: worker dedupes via Idempotency-Key=session_id. Blind retries risk
	// double-dispatch when the first call was accepted but the response was lost.
	return h.enqueue.Enqueue(ctx, extractionenqueue.Request{
		OrgID: job.orgID, AgentID: job.agentID, SessionID: job.sessionID,
		Turns: toEnqueueTurns(turns),
	})
}

func (h sessionTerminateHandler) bufferKey(job terminateEnqueueJob) extractionbuffer.LookupKey {
	return extractionbuffer.LookupKey{
		OrgID: job.orgID, AgentID: job.agentID, ExternalID: job.externalID,
	}
}

func (h sessionTerminateHandler) peekSnapshot(
	ctx context.Context, job terminateEnqueueJob,
) (extractionbuffer.Snapshot, error) {
	if h.buffer == nil {
		return extractionbuffer.Snapshot{}, nil
	}
	return h.buffer.Peek(ctx, h.bufferKey(job))
}

func (h sessionTerminateHandler) ackSnapshot(ctx context.Context, job terminateEnqueueJob, raw string) error {
	if h.buffer == nil {
		return nil
	}
	return h.buffer.Ack(ctx, h.bufferKey(job), raw)
}

func (h sessionTerminateHandler) recordEnqueue(result, reason string) {
	if h.metrics != nil {
		h.metrics.IncExtractionEnqueue(result, reason)
	}
}

func toEnqueueTurns(in []extractionbuffer.Turn) []extractionenqueue.Turn {
	out := make([]extractionenqueue.Turn, len(in))
	for i, t := range in {
		out[i] = extractionenqueue.Turn{TurnIndex: t.TurnIndex, Role: t.Role, Content: t.Content}
	}
	return out
}
