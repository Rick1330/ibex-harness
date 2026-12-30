package session

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

func TestWriteEvidenceAck_GoldenHTTPOutcomes(t *testing.T) {
	agentID, sessionID := uuid.New(), uuid.New()
	in := evidenceoutbox.RunInput{
		OrgID: uuid.New(), AgentID: &agentID, SessionID: &sessionID,
		RequestID: "req-golden", TraceID: "aabbccddeeff00112233445566778899",
	}
	runID, outboxID := uuid.New(), uuid.New()
	proof := &evidenceoutbox.ReconciliationProof{
		OrgID: in.OrgID, AgentID: &agentID, SessionID: &sessionID,
		RequestID: in.RequestID, TraceID: in.TraceID, RunID: runID,
		OutboxIDs: []uuid.UUID{outboxID}, RetryableOutboxIDs: []uuid.UUID{outboxID},
	}
	valid := evidenceoutbox.PersistResult{RunID: runID, OutboxIDs: []uuid.UUID{outboxID}}
	cases := []struct {
		name          string
		out           EvidencePersistOutcome
		wantStatus    int
		wantOutcome   EvidenceAckStatus
		wantErrorCode apierror.Code
		wantRunID     string
	}{
		{name: "durable", out: EvidencePersistOutcome{Status: EvidenceAckDurable, Input: in, Result: valid}, wantStatus: http.StatusOK, wantOutcome: EvidenceAckDurable, wantRunID: runID.String()},
		{name: "replayed", out: EvidencePersistOutcome{Status: EvidenceAckReplay, Input: in, Result: evidenceoutbox.PersistResult{RunID: runID, OutboxIDs: []uuid.UUID{outboxID}, Replayed: true}}, wantStatus: http.StatusOK, wantOutcome: EvidenceAckReplay, wantRunID: runID.String()},
		{name: "uncertified-with-durable-proof", out: EvidencePersistOutcome{Status: EvidenceAckUncertified, Input: in, Result: evidenceoutbox.PersistResult{RunID: runID, OutboxIDs: []uuid.UUID{outboxID}}, Proof: proof}, wantStatus: http.StatusAccepted, wantOutcome: EvidenceAckUncertified, wantRunID: runID.String()},
		{name: "uncertified-without-proof", out: EvidencePersistOutcome{Status: EvidenceAckUncertified, Input: in, Result: valid}, wantStatus: http.StatusServiceUnavailable, wantErrorCode: apierror.CodeEvidenceUnavailable},
		{name: "unknown", out: EvidencePersistOutcome{Status: EvidenceAckUnknown, Input: in, Err: errors.New("unknown")}, wantStatus: http.StatusServiceUnavailable, wantErrorCode: apierror.CodeEvidenceUnavailable},
		{name: "failed-or-unavailable", out: EvidencePersistOutcome{Status: EvidenceAckUnavailable, Input: in, Err: errors.New("unavailable")}, wantStatus: http.StatusServiceUnavailable, wantErrorCode: apierror.CodeEvidenceUnavailable},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			response := httptest.NewRecorder()
			WriteEvidenceAck(response, tc.out, in.RequestID)
			if response.Code != tc.wantStatus {
				t.Fatalf("status=%d want %d body=%s", response.Code, tc.wantStatus, response.Body.String())
			}
			if got := response.Header().Get("Content-Type"); got != "application/json" {
				t.Fatalf("content-type=%q", got)
			}
			assertEvidenceAckEnvelope(t, response, in, tc)
		})
	}
}

func TestEvidenceAckHelpers_RejectMalformedResultsAndLists(t *testing.T) {
	validRun, validOutbox := uuid.New(), uuid.New()
	for name, result := range map[string]evidenceoutbox.PersistResult{
		"nil run":       {OutboxIDs: []uuid.UUID{validOutbox}},
		"empty outbox":  {RunID: validRun},
		"nil outbox id": {RunID: validRun, OutboxIDs: []uuid.UUID{uuid.Nil}},
	} {
		if validPersistResult(result) {
			t.Errorf("%s: malformed result accepted", name)
		}
	}
	if !validPersistResult(evidenceoutbox.PersistResult{RunID: validRun, OutboxIDs: []uuid.UUID{validOutbox}}) {
		t.Fatal("valid result rejected")
	}
	other := uuid.New()
	for name, tc := range map[string]struct{ a, b []uuid.UUID }{
		"different lengths":  {a: []uuid.UUID{validOutbox}, b: nil},
		"different values":   {a: []uuid.UUID{validOutbox}, b: []uuid.UUID{other}},
		"duplicate mismatch": {a: []uuid.UUID{validOutbox, validOutbox}, b: []uuid.UUID{validOutbox}},
	} {
		if sameUUIDList(tc.a, tc.b) {
			t.Errorf("%s: mismatched lists considered equal", name)
		}
	}
	if !sameUUIDList([]uuid.UUID{validOutbox, other}, []uuid.UUID{other, validOutbox}) {
		t.Fatal("order-independent matching lists rejected")
	}
}

func TestEvidenceAck_HandlesUnavailableAndUnreconcilablePersisters(t *testing.T) {
	in := evidenceoutbox.RunInput{OrgID: uuid.New(), RequestID: "req", TraceID: "trace"}
	if out := PersistEvidenceForProfile(context.Background(), nil, in, EvidenceAckProfile{}); out.Status != EvidenceAckUnavailable || out.Err == nil {
		t.Fatalf("nil persister outcome=%+v", out)
	}
	plain := plainEvidencePersister{}
	if out := PersistEvidenceForProfile(context.Background(), plain, in, EvidenceAckProfile{}); out.Status != EvidenceAckUnavailable {
		t.Fatalf("unreconcilable persister outcome=%+v", out)
	}
	rowID, runID := uuid.New(), uuid.New()
	agentID, sessionID := uuid.New(), uuid.New()
	in.AgentID, in.SessionID = &agentID, &sessionID
	proof := &evidenceoutbox.ReconciliationProof{OrgID: in.OrgID, AgentID: &agentID, SessionID: &sessionID, RequestID: in.RequestID, TraceID: in.TraceID, RunID: runID, OutboxIDs: []uuid.UUID{rowID}, RetryableOutboxIDs: []uuid.UUID{rowID}}
	store := &fakeEvidenceStore{err: errors.New("db down"), proof: proof}
	if out := PersistEvidenceForProfile(context.Background(), store, in, EvidenceAckProfile{}); out.Status != EvidenceAckUnavailable {
		t.Fatalf("required profile incorrectly accepted uncertified proof: %+v", out)
	}
	if sameUUIDList([]uuid.UUID{rowID, runID}, []uuid.UUID{rowID, rowID}) {
		t.Fatal("unmatched UUID multiset accepted")
	}
}

type plainEvidencePersister struct{}

func (plainEvidencePersister) PersistRun(context.Context, evidenceoutbox.RunInput) (evidenceoutbox.PersistResult, error) {
	return evidenceoutbox.PersistResult{}, errors.New("db down")
}

type blockingReconcilePersister struct {
	reconcileCalls atomic.Int32
}

func (*blockingReconcilePersister) PersistRun(context.Context, evidenceoutbox.RunInput) (evidenceoutbox.PersistResult, error) {
	return evidenceoutbox.PersistResult{}, errors.New("db down")
}

func (p *blockingReconcilePersister) ReconcileRun(ctx context.Context, _ evidenceoutbox.RunInput) (evidenceoutbox.ReconciliationProof, error) {
	p.reconcileCalls.Add(1)
	<-ctx.Done()
	return evidenceoutbox.ReconciliationProof{}, ctx.Err()
}

type replayMismatchReconcilePersister struct {
	reconcileCalls atomic.Int32
	proof          evidenceoutbox.ReconciliationProof
}

func (p *replayMismatchReconcilePersister) PersistRun(context.Context, evidenceoutbox.RunInput) (evidenceoutbox.PersistResult, error) {
	return evidenceoutbox.PersistResult{}, fmt.Errorf("%w for request", evidenceoutbox.ErrReplayMismatch)
}

func (p *replayMismatchReconcilePersister) ReconcileRun(context.Context, evidenceoutbox.RunInput) (evidenceoutbox.ReconciliationProof, error) {
	p.reconcileCalls.Add(1)
	return p.proof, nil
}

func TestUnit_PersistEvidenceForProfile_ReplayMismatchNeverReconciles(t *testing.T) {
	t.Parallel()
	agentID, sessionID := uuid.New(), uuid.New()
	in := evidenceoutbox.RunInput{
		OrgID: uuid.New(), AgentID: &agentID, SessionID: &sessionID,
		RequestID: "req-mismatch", TraceID: "trace-mismatch",
	}
	runID, outboxID := uuid.New(), uuid.New()
	proof := evidenceoutbox.ReconciliationProof{
		OrgID: in.OrgID, AgentID: &agentID, SessionID: &sessionID,
		RequestID: in.RequestID, TraceID: in.TraceID, RunID: runID,
		OutboxIDs: []uuid.UUID{outboxID},
	}
	if !proof.Matches(in) || !proof.AllDelivered(in) {
		t.Fatalf("test proof is not an otherwise-matching delivered proof: %+v", proof)
	}
	store := &replayMismatchReconcilePersister{proof: proof}
	out := PersistEvidenceForProfile(context.Background(), store, in, EvidenceAckProfile{Required: true})
	assertReplayMismatchOutcome(t, out, store)
}

func assertReplayMismatchOutcome(t *testing.T, out EvidencePersistOutcome, store *replayMismatchReconcilePersister) {
	t.Helper()
	if out.Status != EvidenceAckUnavailable {
		t.Fatalf("status=%q want unavailable for replay mismatch", out.Status)
	}
	if !errors.Is(out.Err, evidenceoutbox.ErrReplayMismatch) {
		t.Fatalf("err=%v want ErrReplayMismatch", out.Err)
	}
	if out.Result.RunID != uuid.Nil || len(out.Result.OutboxIDs) != 0 {
		t.Fatalf("result=%+v want no reconciled result", out.Result)
	}
	if store.reconcileCalls.Load() != 0 {
		t.Fatalf("reconcile calls=%d want 0 for replay mismatch", store.reconcileCalls.Load())
	}
	if status, _ := EvidenceAckHTTP(out); status != http.StatusServiceUnavailable {
		t.Fatalf("http status=%d want 503", status)
	}
}

func TestUnit_PersistEvidenceForProfile_ReconcileBoundedByParentDeadline(t *testing.T) {
	t.Parallel()
	in := evidenceoutbox.RunInput{OrgID: uuid.New(), RequestID: "req-short", TraceID: "trace"}
	store := &blockingReconcilePersister{}
	ctx, cancel := context.WithTimeout(context.Background(), 80*time.Millisecond)
	defer cancel()
	start := time.Now()
	out := PersistEvidenceForProfile(ctx, store, in, EvidenceAckProfile{Required: true})
	elapsed := time.Since(start)
	if elapsed >= time.Second {
		t.Fatalf("reconciliation returned after %s, want bounded by short parent deadline", elapsed)
	}
	if out.Status != EvidenceAckUnavailable || out.Err == nil {
		t.Fatalf("outcome=%+v want unavailable with error", out)
	}
	if status, _ := EvidenceAckHTTP(out); status != http.StatusServiceUnavailable {
		t.Fatalf("http status=%d want 503", status)
	}
	if store.reconcileCalls.Load() != 1 {
		t.Fatalf("reconcile calls=%d want 1", store.reconcileCalls.Load())
	}
}

func TestUnit_PersistEvidenceForProfile_SkipsReconcileWhenDeadlineExpired(t *testing.T) {
	t.Parallel()
	in := evidenceoutbox.RunInput{OrgID: uuid.New(), RequestID: "req-expired", TraceID: "trace"}
	store := &blockingReconcilePersister{}
	ctx, cancel := context.WithDeadline(context.Background(), time.Now().Add(-time.Second))
	defer cancel()
	out := PersistEvidenceForProfile(ctx, store, in, EvidenceAckProfile{Required: true})
	if out.Status != EvidenceAckUnavailable {
		t.Fatalf("status=%q want unavailable", out.Status)
	}
	if store.reconcileCalls.Load() != 0 {
		t.Fatalf("reconcile calls=%d want 0 with expired parent deadline", store.reconcileCalls.Load())
	}
}

func assertEvidenceAckEnvelope(t *testing.T, response *httptest.ResponseRecorder, in evidenceoutbox.RunInput, tc struct {
	name          string
	out           EvidencePersistOutcome
	wantStatus    int
	wantOutcome   EvidenceAckStatus
	wantErrorCode apierror.Code
	wantRunID     string
}) {
	t.Helper()
	if tc.wantErrorCode != "" {
		var body apierror.Response
		if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
			t.Fatalf("decode error envelope: %v", err)
		}
		if body.Error.Code != tc.wantErrorCode || body.Error.RequestID != in.RequestID || body.Error.Message == "" || body.Error.Timestamp.IsZero() {
			t.Fatalf("unexpected 503 error envelope: %+v", body.Error)
		}
		if body.Error.Detail != "" || body.Error.DocsURL != "" {
			t.Fatalf("503 must not disclose persistence details: %+v", body.Error)
		}
		return
	}
	var body struct {
		Data struct {
			Outcome EvidenceAckStatus `json:"outcome"`
			RunID   string            `json:"run_id"`
		} `json:"data"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode success envelope: %v", err)
	}
	if body.Data.Outcome != tc.wantOutcome || body.Data.RunID != tc.wantRunID {
		t.Fatalf("success envelope=%+v want outcome=%q run_id=%q", body.Data, tc.wantOutcome, tc.wantRunID)
	}
}

func TestUnit_PersistEvidenceForProfile_MismatchedProofFailsClosed(t *testing.T) {
	t.Parallel()
	agentID, sessionID := uuid.New(), uuid.New()
	in := evidenceoutbox.RunInput{
		OrgID: uuid.New(), AgentID: &agentID, SessionID: &sessionID,
		RequestID: "req-mismatched-proof", TraceID: "trace-mismatched-proof",
	}
	rowID := uuid.New()
	proof := evidenceoutbox.ReconciliationProof{
		OrgID: in.OrgID, AgentID: &agentID, SessionID: &sessionID,
		RequestID: in.RequestID, TraceID: "other-trace", RunID: uuid.New(),
		OutboxIDs: []uuid.UUID{rowID}, RetryableOutboxIDs: []uuid.UUID{rowID},
	}
	store := &fakeEvidenceStore{err: errors.New("db down"), proof: &proof}
	out := PersistEvidenceForProfile(context.Background(), store, in, EvidenceAckProfile{Required: true, AllowUncertified: true})
	if out.Status != EvidenceAckUnavailable {
		t.Fatalf("status=%q want unavailable for mismatched proof", out.Status)
	}
	if out.Proof != nil {
		t.Fatalf("proof=%+v want nil for mismatched proof", out.Proof)
	}
	if store.reconcileCalls != 1 {
		t.Fatalf("reconcile calls=%d want 1", store.reconcileCalls)
	}
	if status, code := EvidenceAckHTTP(out); status != http.StatusServiceUnavailable || code != apierror.CodeEvidenceUnavailable {
		t.Fatalf("status=%d code=%q want 503 EVIDENCE_UNAVAILABLE", status, code)
	}
}

func TestUnit_EvidenceAckHTTP_UncertifiedRequiresDurableRetryAndMatchingRun(t *testing.T) {
	t.Parallel()
	agentID, sessionID := uuid.New(), uuid.New()
	in := evidenceoutbox.RunInput{
		OrgID: uuid.New(), AgentID: &agentID, SessionID: &sessionID,
		RequestID: "req-uncertified-proof", TraceID: "trace-uncertified-proof",
	}
	runID, outboxID := uuid.New(), uuid.New()
	baseProof := evidenceoutbox.ReconciliationProof{
		OrgID: in.OrgID, AgentID: &agentID, SessionID: &sessionID,
		RequestID: in.RequestID, TraceID: in.TraceID, RunID: runID,
		OutboxIDs: []uuid.UUID{outboxID}, RetryableOutboxIDs: []uuid.UUID{outboxID},
	}
	result := evidenceoutbox.PersistResult{RunID: runID, OutboxIDs: []uuid.UUID{outboxID}}
	withoutRetry := baseProof
	withoutRetry.RetryableOutboxIDs = nil
	runMismatch := baseProof
	runMismatch.RunID = uuid.New()
	for _, tc := range []struct {
		name  string
		proof *evidenceoutbox.ReconciliationProof
	}{
		{name: "no durable retry", proof: &withoutRetry},
		{name: "run id mismatch", proof: &runMismatch},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := EvidencePersistOutcome{
				Status: EvidenceAckUncertified, Input: in, Result: result, Proof: tc.proof,
			}
			status, code := EvidenceAckHTTP(out)
			if status != http.StatusServiceUnavailable || code != apierror.CodeEvidenceUnavailable {
				t.Fatalf("status=%d code=%q want 503 EVIDENCE_UNAVAILABLE", status, code)
			}
		})
	}
}
