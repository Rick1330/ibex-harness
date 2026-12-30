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

type responseBoundTestInput struct {
	persister EvidencePersister
	fence     any
	snap      httptrace.AssembleInput
	meta      SnapshotMeta
	extras    EvidenceExtras
}

func (in responseBoundTestInput) persist(ctx context.Context) EvidencePersistOutcome {
	return PersistResponseBoundEvidence(ctx, PersistResponseBoundInput{
		Persister: in.persister, FenceStore: in.fence,
		Snap: in.snap, Meta: in.meta, Extras: in.extras,
		Profile: EvidenceAckProfile{Required: true},
	})
}

func (in responseBoundTestInput) preflight(ctx context.Context, orgID, sessionID uuid.UUID) error {
	return PreflightResponseBoundEvidence(ctx, PreflightInput{
		Persister: in.persister, FenceStore: in.fence,
		OrgID: orgID, SessionID: sessionID,
	})
}

func assertDurableAck(t *testing.T, out EvidencePersistOutcome) {
	t.Helper()
	if out.Status != EvidenceAckDurable {
		t.Fatalf("outcome=%+v want durable", out)
	}
	if out.Err != nil {
		t.Fatalf("outcome=%+v want durable", out)
	}
	status, _ := EvidenceAckHTTP(out)
	if status != http.StatusOK {
		t.Fatalf("http status=%d want 200", status)
	}
}

func assertCertifiedPersistProof(t *testing.T, persister *fakeEvidenceStore, fence *fenceLookupStub, snap httptrace.AssembleInput) {
	t.Helper()
	if persister.calls != 1 {
		t.Fatalf("persist calls=%d want 1", persister.calls)
	}
	if fence.calls != 1 {
		t.Fatalf("fence lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	if fence.lastOrgID != snap.OrgID {
		t.Fatalf("fence lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	if fence.lastSession != *snap.SessionID {
		t.Fatalf("fence lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	assertPersistedCertifiedEvidence(t, persister.last)
}

func assertPersistedCertifiedEvidence(t *testing.T, last evidenceoutbox.RunInput) {
	t.Helper()
	if last.TombstoneFence == nil {
		t.Fatalf("persisted input missing certified fence: %+v", last)
	}
	if last.TombstoneFence.ResourceVersion != 3 {
		t.Fatalf("persisted input missing certified fence: %+v", last)
	}
	if last.Producer == nil {
		t.Fatalf("persisted input missing producer proof: %+v", last.Producer)
	}
	if last.Producer.Source != "proxy.session.evidence" {
		t.Fatalf("persisted input missing producer proof: %+v", last.Producer)
	}
}

func assertEvidenceUnavailableOutcome(t *testing.T, out EvidencePersistOutcome, wantErr string) {
	t.Helper()
	if out.Status != EvidenceAckUnavailable {
		t.Fatalf("status=%q want %q err=%v", out.Status, EvidenceAckUnavailable, out.Err)
	}
	if out.Err == nil {
		t.Fatalf("err=<nil> want containing %q", wantErr)
	}
	if !strings.Contains(out.Err.Error(), wantErr) {
		t.Fatalf("err=%v want containing %q", out.Err, wantErr)
	}
	status, _ := EvidenceAckHTTP(out)
	if status != http.StatusServiceUnavailable {
		t.Fatalf("http status=%d want 503", status)
	}
}

func TestUnit_PersistResponseBoundEvidence_SucceedsWithCertifiedFence(t *testing.T) {
	t.Parallel()
	snap, meta, extras, fence := responseBoundFixture()
	persister := &fakeEvidenceStore{}
	in := responseBoundTestInput{persister: persister, fence: fence, snap: snap, meta: meta, extras: extras}
	out := in.persist(context.Background())
	assertDurableAck(t, out)
	assertCertifiedPersistProof(t, persister, fence, snap)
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
	in := responseBoundTestInput{persister: persister, fence: fence, snap: snap, meta: meta, extras: extras}
	out := in.persist(context.Background())
	if out.Status != EvidenceAckReplay {
		t.Fatalf("outcome=%+v want replay", out)
	}
	if out.Err != nil {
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
			in := responseBoundTestInput{persister: tc.persister, fence: tc.fence, snap: snap, meta: meta, extras: extras}
			out := in.persist(context.Background())
			assertEvidenceUnavailableOutcome(t, out, tc.wantErr)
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
			in := responseBoundTestInput{persister: &fakeEvidenceStore{}, fence: fence, snap: snap, meta: meta, extras: extras}
			out := in.persist(context.Background())
			assertEvidenceUnavailableOutcome(t, out, "invalid authoritative session fence")
		})
	}
}

func assertPreflightLookup(t *testing.T, fence *fenceLookupStub, orgID, sessionID uuid.UUID) {
	t.Helper()
	if fence.calls != 1 {
		t.Fatalf("preflight lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	if fence.lastOrgID != orgID {
		t.Fatalf("preflight lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
	if fence.lastSession != sessionID {
		t.Fatalf("preflight lookup calls=%d org=%s session=%s", fence.calls, fence.lastOrgID, fence.lastSession)
	}
}

func assertPreflightError(t *testing.T, err error, wantErr string) {
	t.Helper()
	if err == nil {
		t.Fatalf("error=<nil> want containing %q", wantErr)
	}
	if !strings.Contains(err.Error(), wantErr) {
		t.Fatalf("error=%v want containing %q", err, wantErr)
	}
}

func TestUnit_PreflightResponseBoundEvidence(t *testing.T) {
	t.Parallel()
	orgID, sessionID := uuid.New(), uuid.New()
	validFence := &fenceLookupStub{fence: pkgsession.EvidenceFence{
		ResourceType: "session", ResourceID: sessionID, ResourceVersion: 1,
	}}
	validIn := responseBoundTestInput{persister: &fakeEvidenceStore{}, fence: validFence}
	if err := validIn.preflight(context.Background(), orgID, sessionID); err != nil {
		t.Fatalf("valid preflight error=%v", err)
	}
	assertPreflightLookup(t, validFence, orgID, sessionID)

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
			in := responseBoundTestInput{persister: tc.persister, fence: tc.fence}
			err := in.preflight(context.Background(), tc.orgID, tc.sessionID)
			assertPreflightError(t, err, tc.wantErr)
		})
	}
}
