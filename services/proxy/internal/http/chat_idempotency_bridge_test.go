package http

import (
	"context"
	"errors"
	"net/http"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
)

type bridgeLedger struct {
	finalized    int
	finalStatus  int
	finalBody    []byte
	finalizeErr  error
	released     int
	heartbeats   int
	lastClaimTok idempotency.ClaimToken
}

func (l *bridgeLedger) Claim(context.Context, idempotency.Principal, string, string) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{}, nil
}

func (l *bridgeLedger) ClaimWithOperation(context.Context, idempotency.ClaimRequest) (idempotency.ClaimOutcome, error) {
	return idempotency.ClaimOutcome{}, nil
}

func (l *bridgeLedger) Finalize(_ context.Context, token idempotency.ClaimToken, status int, body []byte) error {
	l.finalized++
	l.lastClaimTok = token
	l.finalStatus = status
	l.finalBody = append([]byte(nil), body...)
	return l.finalizeErr
}

func (l *bridgeLedger) Release(context.Context, idempotency.ClaimToken) error {
	l.released++
	return nil
}

func (l *bridgeLedger) Heartbeat(context.Context, idempotency.ClaimToken) (bool, error) {
	l.heartbeats++
	return true, nil
}

type bridgeStore struct {
	committed  int
	released   int
	lastToken  idempotency.Token
	lastRecord idempotency.Record
	commitErr  error
}

func (s *bridgeStore) Claim(context.Context, idempotency.Token, idempotency.Fingerprint) (idempotency.Outcome, error) {
	return idempotency.Outcome{}, nil
}

func (s *bridgeStore) Commit(_ context.Context, token idempotency.Token, rec idempotency.Record) error {
	s.committed++
	s.lastToken = token
	s.lastRecord = rec
	return s.commitErr
}

func (s *bridgeStore) Release(context.Context, idempotency.Token, idempotency.Fingerprint) error {
	s.released++
	return nil
}

func TestUnit_FinishIdempotencyCommitted_LedgerFinalizesDeterministic503(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte(`{"error":"unavailable"}`))
	if ledger.finalized != 1 {
		t.Fatalf("finalized=%d token=%+v", ledger.finalized, ledger.lastClaimTok)
	}
	if ledger.lastClaimTok != claimToken {
		t.Fatalf("finalized=%d token=%+v", ledger.finalized, ledger.lastClaimTok)
	}
	if ledger.finalStatus != http.StatusServiceUnavailable {
		t.Fatalf("finalized status=%d body=%s", ledger.finalStatus, ledger.finalBody)
	}
	if string(ledger.finalBody) != `{"error":"unavailable"}` {
		t.Fatalf("finalized status=%d body=%s", ledger.finalStatus, ledger.finalBody)
	}
	if ledger.released != 0 {
		t.Fatalf("released=%d want 0", ledger.released)
	}
	if claim.Heartbeat != nil {
		t.Fatal("heartbeat was not stopped")
	}
}

func TestUnit_FinishIdempotencyCommitted_LedgerFinalizeFailureKeepsClaimBlocked(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{finalizeErr: errors.New("ledger down")}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte(`{"error":"unavailable"}`))
	if ledger.finalized != 1 {
		t.Fatalf("finalized=%d want 1", ledger.finalized)
	}
	if ledger.released != 0 {
		t.Fatalf("released=%d want 0 on finalize failure", ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; pending claim would expire and allow re-billing")
	}
}

func TestUnit_FinishIdempotencyCommitted_OversizeBodyKeepsClaimBlocked(t *testing.T) {
	t.Parallel()
	ledger := &bridgeLedger{}
	h := chatCompletionHandler{terminationLedger: ledger}
	claimToken := idempotency.ClaimToken{ID: uuid.New(), Key: "k"}
	claim := &idempotencyClaim{
		OrgID: uuid.New(), Key: "k", FP: "fp", RequestID: "req-1", Ledger: &claimToken,
		Heartbeat: idempotency.StartHeartbeat(context.Background(), idempotency.HeartbeatOptions{
			Ledger: ledger, Claim: claimToken, Interval: time.Hour,
		}),
	}
	t.Cleanup(func() { stopClaimHeartbeat(claim) })
	body := make([]byte, validation.MaxProviderResponseBytes+1)
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, body)
	if ledger.finalized != 0 || ledger.released != 0 {
		t.Fatalf("finalized=%d released=%d want 0/0", ledger.finalized, ledger.released)
	}
	if claim.Heartbeat == nil {
		t.Fatal("heartbeat stopped; oversize committed response must leave claim blocked")
	}
}

func TestUnit_FinishIdempotencyCommitted_StoreCommitsDeterministic503(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	orgID, fp := uuid.New(), idempotency.Fingerprint("fp")
	claim := &idempotencyClaim{OrgID: orgID, Key: "k", FP: fp}
	body := []byte(`{"error":"unavailable"}`)
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, body)
	if store.committed != 1 {
		t.Fatalf("committed=%d released=%d want 1/0", store.committed, store.released)
	}
	if store.released != 0 {
		t.Fatalf("committed=%d released=%d want 1/0", store.committed, store.released)
	}
	if store.lastToken != (idempotency.Token{OrgID: orgID, Key: "k"}) {
		t.Fatalf("token=%+v", store.lastToken)
	}
	if store.lastRecord.Fingerprint != fp {
		t.Fatalf("record=%+v", store.lastRecord)
	}
	if store.lastRecord.Status != http.StatusServiceUnavailable {
		t.Fatalf("record=%+v", store.lastRecord)
	}
	if string(store.lastRecord.Body) != string(body) {
		t.Fatalf("record=%+v", store.lastRecord)
	}
}

func TestUnit_FinishIdempotencyCommitted_CommitFailureDoesNotRelease(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{commitErr: context.DeadlineExceeded}
	h := chatCompletionHandler{idempotencyStore: store}
	claim := &idempotencyClaim{OrgID: uuid.New(), Key: "k", FP: "fp"}
	h.finishIdempotencyCommitted(claim, http.StatusServiceUnavailable, []byte("{}"))
	if store.committed != 1 {
		t.Fatalf("committed=%d want 1", store.committed)
	}
	if store.released != 0 {
		t.Fatalf("released=%d want 0 on commit failure", store.released)
	}
}

func TestUnit_FinishIdempotencyCertifiedWrappersMarkCommittedBodies(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	claim := &idempotencyClaim{OrgID: uuid.New(), Key: "k", FP: "fp"}
	for _, tc := range []struct {
		name   string
		status int
		body   []byte
		finish func(*idempotencyClaim, int, []byte)
	}{
		{
			name: "durable 200", status: http.StatusOK, body: []byte(`{"ok":true}`),
			finish: h.finishIdempotencyCertified,
		},
		{
			name: "committed 503", status: http.StatusServiceUnavailable, body: []byte(`{"error":"unavailable"}`),
			finish: h.finishIdempotencyCertifiedCommitted,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			tc.finish(claim, tc.status, tc.body)
			stripped, certified := stripEvidenceCertified(store.lastRecord.Body)
			if !certified {
				t.Fatalf("stored body missing certified marker: %q", store.lastRecord.Body)
			}
			if string(stripped) != string(tc.body) {
				t.Fatalf("stripped body=%q want %q", stripped, tc.body)
			}
		})
	}
}

func TestUnit_FinishIdempotencyCommitted_NilClaimIsNoOp(t *testing.T) {
	t.Parallel()
	store := &bridgeStore{}
	h := chatCompletionHandler{idempotencyStore: store}
	h.finishIdempotencyCommitted(nil, http.StatusServiceUnavailable, []byte("{}"))
	if store.committed != 0 {
		t.Fatalf("committed=%d released=%d want 0/0", store.committed, store.released)
	}
	if store.released != 0 {
		t.Fatalf("committed=%d released=%d want 0/0", store.committed, store.released)
	}
}
