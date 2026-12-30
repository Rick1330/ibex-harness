package session

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

type fenceLookupStub struct {
	fence       pkgsession.EvidenceFence
	err         error
	calls       int
	lastOrgID   uuid.UUID
	lastSession uuid.UUID
}

func (f *fenceLookupStub) LookupEvidenceFence(_ context.Context, orgID, sessionID uuid.UUID) (pkgsession.EvidenceFence, error) {
	f.calls++
	f.lastOrgID = orgID
	f.lastSession = sessionID
	if f.err != nil {
		return pkgsession.EvidenceFence{}, f.err
	}
	return f.fence, nil
}

func responseBoundFixture() (httptrace.AssembleInput, SnapshotMeta, EvidenceExtras, *fenceLookupStub) {
	orgID, agentID, sessionID := uuid.New(), uuid.New(), uuid.New()
	snap := httptrace.AssembleInput{
		RequestID: "req-response-bound", OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: "aabbccddeeff00112233445566778899", RootSpanID: "aabbccddeeff0011",
		Model: "gpt-4o", Completeness: "complete",
		Outcome: httptrace.RequestOutcome{StatusCode: 200, IsComplete: true},
	}
	meta := SnapshotMeta{
		RequestID: snap.RequestID, OrgID: orgID, AgentID: agentID, SessionID: &sessionID,
		TraceID: snap.TraceID, RootSpanID: snap.RootSpanID,
	}
	fence := &fenceLookupStub{fence: pkgsession.EvidenceFence{
		ResourceType: "session", ResourceID: sessionID, ResourceVersion: 3,
	}}
	return snap, meta, EvidenceExtras{}, fence
}

func TestUnit_PersistResponseBoundEvidence_SucceedsWithCertifiedFence(t *testing.T) {
	t.Parallel()
	snap, meta, extras, fence := responseBoundFixture()
	persister := &fakeEvidenceStore{}
	out := PersistResponseBoundEvidence(context.Background(), persister, fence, snap, meta, extras, EvidenceAckProfile{Required: true})
	if out.Status != EvidenceAckDurable || out.Err != nil {
		t.Fatalf("outcome=%+v want durable", out)
	}
	if status, _ := EvidenceAckHTTP(out); status != http.StatusOK {
		t.Fatalf("http status=%d want 200", status)
	}
	if persister.calls != 1 {
		t.Fatalf("persist calls=%d want 1", persister.calls)
	}
	if fence.calls != 1 || fence.lastOrgID != snap.OrgID || fence.lastSession != *snap.SessionID {
		t.Fatalf("fence lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	if persister.last.TombstoneFence == nil || persister.last.TombstoneFence.ResourceVersion != 3 {
		t.Fatalf("persisted input missing certified fence: %+v", persister.last)
	}
	if persister.last.Producer == nil || persister.last.Producer.Source != "proxy.session.evidence" {
		t.Fatalf("persisted input missing producer proof: %+v", persister.last.Producer)
	}
}

func TestUnit_PersistResponseBoundEvidence_Replayed(t *testing.T) {
	t.Parallel()
	snap, meta, extras, fence := responseBoundFixture()
	runID, outboxID := uuid.New(), uuid.New()
	persister := &fakeEvidenceStore{
		useResult: true,
		result: evidenceoutbox.PersistResult{
			RunID: runID, OutboxIDs: []uuid.UUID{outboxID}, Replayed: true,
		},
	}
	out := PersistResponseBoundEvidence(context.Background(), persister, fence, snap, meta, extras, EvidenceAckProfile{Required: true})
	if out.Status != EvidenceAckReplay || out.Err != nil {
		t.Fatalf("outcome=%+v want replay", out)
	}
	if status, _ := EvidenceAckHTTP(out); status != http.StatusOK {
		t.Fatalf("http status=%d want 200", status)
	}
}

func TestUnit_PersistResponseBoundEvidence_FailsClosed(t *testing.T) {
	t.Parallel()
	snap, meta, extras, fence := responseBoundFixture()
	var typedNilPersister *fakeEvidenceStore
	var typedNilFence *fenceLookupStub
	cases := []struct {
		name      string
		persister EvidencePersister
		fence     any
		wantErr   string
	}{
		{name: "missing persister", persister: nil, fence: fence, wantErr: "evidence persister is unavailable"},
		{name: "typed nil persister", persister: typedNilPersister, fence: fence, wantErr: "evidence persister is unavailable"},
		{name: "missing fence store", persister: &fakeEvidenceStore{}, fence: nil, wantErr: "authoritative session fence unavailable"},
		{name: "typed nil fence store", persister: &fakeEvidenceStore{}, fence: typedNilFence, wantErr: "authoritative session fence unavailable"},
		{name: "non conforming fence store", persister: &fakeEvidenceStore{}, fence: struct{}{}, wantErr: "authoritative session fence unavailable"},
		{name: "fence lookup error", persister: &fakeEvidenceStore{}, fence: &fenceLookupStub{err: errors.New("db down")}, wantErr: "authoritative session fence unavailable"},
		{name: "lookup persisted failure", persister: &fakeEvidenceStore{err: errors.New("db down")}, fence: fence, wantErr: "db down"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			out := PersistResponseBoundEvidence(context.Background(), tc.persister, tc.fence, snap, meta, extras, EvidenceAckProfile{Required: true})
			if out.Status != EvidenceAckUnavailable {
				t.Fatalf("status=%q want %q err=%v", out.Status, EvidenceAckUnavailable, out.Err)
			}
			if out.Err == nil || !strings.Contains(out.Err.Error(), tc.wantErr) {
				t.Fatalf("err=%v want containing %q", out.Err, tc.wantErr)
			}
			if status, _ := EvidenceAckHTTP(out); status != http.StatusServiceUnavailable {
				t.Fatalf("http status=%d want 503", status)
			}
		})
	}
}

func TestUnit_PersistResponseBoundEvidence_InvalidFenceFailsClosed(t *testing.T) {
	t.Parallel()
	snap, meta, extras, fence := responseBoundFixture()
	sessionID := *snap.SessionID
	cases := map[string]pkgsession.EvidenceFence{
		"wrong resource type": {ResourceType: "memory", ResourceID: sessionID, ResourceVersion: 1},
		"wrong resource id":   {ResourceType: "session", ResourceID: uuid.New(), ResourceVersion: 1},
		"zero version":        {ResourceType: "session", ResourceID: sessionID, ResourceVersion: 0},
		"negative version":    {ResourceType: "session", ResourceID: sessionID, ResourceVersion: -1},
	}
	for name, invalid := range cases {
		t.Run(name, func(t *testing.T) {
			fence.fence = invalid
			out := PersistResponseBoundEvidence(context.Background(), &fakeEvidenceStore{}, fence, snap, meta, extras, EvidenceAckProfile{Required: true})
			if out.Status != EvidenceAckUnavailable || out.Err == nil || !strings.Contains(out.Err.Error(), "invalid authoritative session fence") {
				t.Fatalf("outcome=%+v want invalid fence unavailable", out)
			}
			if status, _ := EvidenceAckHTTP(out); status != http.StatusServiceUnavailable {
				t.Fatalf("http status=%d want 503", status)
			}
		})
	}
}

func TestUnit_PreflightResponseBoundEvidence(t *testing.T) {
	t.Parallel()
	orgID, sessionID := uuid.New(), uuid.New()
	validFence := &fenceLookupStub{fence: pkgsession.EvidenceFence{
		ResourceType: "session", ResourceID: sessionID, ResourceVersion: 1,
	}}
	if err := PreflightResponseBoundEvidence(context.Background(), &fakeEvidenceStore{}, validFence, orgID, sessionID); err != nil {
		t.Fatalf("valid preflight error=%v", err)
	}
	if validFence.calls != 1 || validFence.lastOrgID != orgID || validFence.lastSession != sessionID {
		t.Fatalf("preflight lookup calls=%d org=%s session=%s", validFence.calls, validFence.lastOrgID, validFence.lastSession)
	}

	var typedNilPersister *fakeEvidenceStore
	var typedNilFence *fenceLookupStub
	cases := []struct {
		name      string
		persister EvidencePersister
		fence     any
		orgID     uuid.UUID
		sessionID uuid.UUID
		wantErr   string
	}{
		{name: "missing persister", persister: nil, fence: validFence, orgID: orgID, sessionID: sessionID, wantErr: "evidence persister is unavailable"},
		{name: "typed nil persister", persister: typedNilPersister, fence: validFence, orgID: orgID, sessionID: sessionID, wantErr: "evidence persister is unavailable"},
		{name: "missing fence store", persister: &fakeEvidenceStore{}, fence: nil, orgID: orgID, sessionID: sessionID, wantErr: "authoritative session fence unavailable"},
		{name: "typed nil fence store", persister: &fakeEvidenceStore{}, fence: typedNilFence, orgID: orgID, sessionID: sessionID, wantErr: "authoritative session fence unavailable"},
		{name: "non conforming fence store", persister: &fakeEvidenceStore{}, fence: struct{}{}, orgID: orgID, sessionID: sessionID, wantErr: "authoritative session fence unavailable"},
		{name: "nil org", persister: &fakeEvidenceStore{}, fence: validFence, orgID: uuid.Nil, sessionID: sessionID, wantErr: "authoritative session fence unavailable"},
		{name: "nil session", persister: &fakeEvidenceStore{}, fence: validFence, orgID: orgID, sessionID: uuid.Nil, wantErr: "authoritative session fence unavailable"},
		{name: "lookup error", persister: &fakeEvidenceStore{}, fence: &fenceLookupStub{err: errors.New("db down")}, orgID: orgID, sessionID: sessionID, wantErr: "authoritative session fence unavailable"},
		{name: "wrong resource type", persister: &fakeEvidenceStore{}, fence: &fenceLookupStub{fence: pkgsession.EvidenceFence{ResourceType: "memory", ResourceID: sessionID, ResourceVersion: 1}}, orgID: orgID, sessionID: sessionID, wantErr: "invalid authoritative session fence"},
		{name: "wrong resource id", persister: &fakeEvidenceStore{}, fence: &fenceLookupStub{fence: pkgsession.EvidenceFence{ResourceType: "session", ResourceID: uuid.New(), ResourceVersion: 1}}, orgID: orgID, sessionID: sessionID, wantErr: "invalid authoritative session fence"},
		{name: "zero version", persister: &fakeEvidenceStore{}, fence: &fenceLookupStub{fence: pkgsession.EvidenceFence{ResourceType: "session", ResourceID: sessionID, ResourceVersion: 0}}, orgID: orgID, sessionID: sessionID, wantErr: "invalid authoritative session fence"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := PreflightResponseBoundEvidence(context.Background(), tc.persister, tc.fence, tc.orgID, tc.sessionID)
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error=%v want containing %q", err, tc.wantErr)
			}
		})
	}
}
