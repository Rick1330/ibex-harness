package session

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"sort"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

// EvidenceAckProfile is selected by an operation's capture policy. A profile
// may permit an explicitly uncertified 202 only when PostgreSQL reconciliation
// proves a durable retryable outbox row. Required remains descriptive;
// synchronous response-bound calls always treat persistence as required and
// fail closed regardless of Required, and a failed/unknown write is never a
// 200.
type EvidenceAckProfile struct {
	Required         bool
	AllowUncertified bool
}

// PersistEvidenceForProfile is the synchronous acknowledgement boundary. The
// legacy post-response finalizer uses it internally but does not rewrite a
// response already sent to the chat client.
func PersistEvidenceForProfile(ctx context.Context, p EvidencePersister, in evidenceoutbox.RunInput, profile EvidenceAckProfile) EvidencePersistOutcome {
	out := EvidencePersistOutcome{Input: in}
	p = EffectiveEvidence(p)
	if p == nil {
		out.Status = EvidenceAckUnavailable
		out.Err = errors.New("evidence persister is unavailable")
		return out
	}
	result, err := p.PersistRun(ctx, in)
	if isDurablePersistResult(result, err) {
		return durableOutcome(out, result)
	}
	return resolvePersistFailure(ctx, persistFailure{p: p, in: in, profile: profile, out: out, err: err})
}

type persistFailure struct {
	p       EvidencePersister
	in      evidenceoutbox.RunInput
	profile EvidenceAckProfile
	out     EvidencePersistOutcome
	err     error
}

func durableOutcome(out EvidencePersistOutcome, result evidenceoutbox.PersistResult) EvidencePersistOutcome {
	out.Result = result
	out.Status = EvidenceAckDurable
	if result.Replayed {
		out.Status = EvidenceAckReplay
	}
	return out
}

func resolvePersistFailure(ctx context.Context, f persistFailure) EvidencePersistOutcome {
	unknown := f.err == nil
	if unknown {
		f.err = errors.New("evidence commit outcome is unknown")
	}
	f.out.Err = f.err
	if errors.Is(f.err, evidenceoutbox.ErrReplayMismatch) {
		// A replay mismatch means durable evidence already exists for this
		// org/request/trace with a different binding (model, tokens, session,
		// etc). Reconciliation matches only the identity subset and could
		// otherwise report the stale run as a successful replay, so fail
		// closed without reconciling.
		f.out.Status = EvidenceAckUnavailable
		return f.out
	}
	req := reconcileRequest{persister: f.p, input: f.in, profile: f.profile, outcome: f.out}
	if reconciled, ok := reconcileBounded(ctx, req); ok {
		return reconciled
	}
	f.out.Status = failureAckStatus(unknown)
	return f.out
}

func failureAckStatus(unknown bool) EvidenceAckStatus {
	if unknown {
		return EvidenceAckUnknown
	}
	return EvidenceAckUnavailable
}

type reconcileRequest struct {
	persister EvidencePersister
	input     evidenceoutbox.RunInput
	profile   EvidenceAckProfile
	outcome   EvidencePersistOutcome
}

// reconcileBounded caps reconciliation by the remaining parent deadline so a
// response-bound request never outlives its own budget by a full
// CheckpointTaskTimeout.
func reconcileBounded(ctx context.Context, req reconcileRequest) (EvidencePersistOutcome, bool) {
	timeout, ok := reconciliationTimeout(ctx)
	if !ok {
		return req.outcome, false
	}
	reconcileCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), timeout)
	defer cancel()
	return reconcileEvidenceFailure(reconcileCtx, req)
}

func reconciliationTimeout(ctx context.Context) (time.Duration, bool) {
	timeout := CheckpointTaskTimeout
	deadline, hasDeadline := ctx.Deadline()
	if !hasDeadline {
		return timeout, true
	}
	remaining := time.Until(deadline)
	if remaining <= 0 {
		return 0, false
	}
	if remaining < timeout {
		timeout = remaining
	}
	return timeout, true
}

func isDurablePersistResult(result evidenceoutbox.PersistResult, err error) bool {
	return err == nil && result.RunID != uuid.Nil && len(result.OutboxIDs) != 0
}

func reconcileEvidenceFailure(ctx context.Context, req reconcileRequest) (EvidencePersistOutcome, bool) {
	out := req.outcome
	source, ok := req.persister.(evidenceoutbox.ReconciliationSource)
	if !ok {
		return out, false
	}
	proof, err := source.ReconcileRun(ctx, req.input)
	if err != nil {
		return out, false
	}
	if !proof.Matches(req.input) {
		return out, false
	}
	out.Proof = &proof
	out.Result = evidenceoutbox.PersistResult{
		RunID: proof.RunID, OutboxIDs: append([]uuid.UUID(nil), proof.OutboxIDs...),
		AggregateID: proof.RequestID, Replayed: true,
	}
	if proof.AllDelivered(req.input) {
		out.Status = EvidenceAckReplay
		out.Err = nil
		return out, true
	}
	if !req.profile.AllowUncertified {
		return out, false
	}
	// Reaching here means Matches is true and AllDelivered is false, which
	// requires a non-empty RetryableOutboxIDs set; HasDurableRetry is therefore
	// already guaranteed.
	out.Status = EvidenceAckUncertified
	return out, true
}

// EvidenceAckHTTP implements the owner-approved mapping. Uncertified is 202
// only if the attached, request-bound proof verifies at least one durable retry
// row; unknown, failed, and unproved uncertified outcomes all fail closed to 503.
func EvidenceAckHTTP(out EvidencePersistOutcome) (int, apierror.Code) {
	switch out.Status {
	case EvidenceAckDurable, EvidenceAckReplay:
		if validPersistResult(out.Result) {
			return http.StatusOK, ""
		}
	case EvidenceAckUncertified:
		if uncertifiedAccepted(out) {
			return http.StatusAccepted, ""
		}
	}
	return http.StatusServiceUnavailable, apierror.CodeEvidenceUnavailable
}

func uncertifiedAccepted(out EvidencePersistOutcome) bool {
	if out.Proof == nil {
		return false
	}
	if !out.Proof.HasDurableRetry(out.Input) {
		return false
	}
	if out.Proof.RunID != out.Result.RunID {
		return false
	}
	return sameUUIDList(out.Proof.OutboxIDs, out.Result.OutboxIDs)
}

// WriteEvidenceAck writes the stable success/accepted body or payload-free 503
// envelope. It is an adapter for a response-bound operation; it must not be
// called after an unrelated response has already been committed.
func WriteEvidenceAck(w http.ResponseWriter, out EvidencePersistOutcome, requestID string) {
	status, code := EvidenceAckHTTP(out)
	if code != "" {
		apierror.WriteStatus(w, status, code, "Evidence is temporarily unavailable", requestID, apierror.WriteOpts{})
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(struct {
		Data struct {
			Outcome EvidenceAckStatus `json:"outcome"`
			RunID   string            `json:"run_id"`
		} `json:"data"`
	}{Data: struct {
		Outcome EvidenceAckStatus `json:"outcome"`
		RunID   string            `json:"run_id"`
	}{Outcome: out.Status, RunID: out.Result.RunID.String()}})
}

func validPersistResult(result evidenceoutbox.PersistResult) bool {
	if result.RunID == uuid.Nil {
		return false
	}
	if len(result.OutboxIDs) == 0 {
		return false
	}
	for _, id := range result.OutboxIDs {
		if id == uuid.Nil {
			return false
		}
	}
	return true
}

func sameUUIDList(a, b []uuid.UUID) bool {
	if len(a) != len(b) {
		return false
	}
	left := append([]uuid.UUID(nil), a...)
	right := append([]uuid.UUID(nil), b...)
	sort.Slice(left, func(i, j int) bool { return left[i].String() < left[j].String() })
	sort.Slice(right, func(i, j int) bool { return right[i].String() < right[j].String() })
	for i := range left {
		if left[i] != right[i] {
			return false
		}
	}
	return true
}
