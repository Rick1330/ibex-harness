package contextclient

import (
	"bytes"
	"testing"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	contextv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/context/v1"
)

func TestUnit_ToProto_CorrelationFields(t *testing.T) {
	t.Parallel()
	pb := toProto(AssembleParams{
		OrgID: "o", AgentID: "a", Model: "m",
		RequestID: "rid", TraceID: "tid", SpanID: "sid",
		PrincipalContext: &authv1.PrincipalContext{OrgId: "o", AgentId: "a", Authority: "AuthService"},
		RecentMessages:   []Message{{Role: "user", Content: "hi"}},
		Options:          AssembleOptions{MaxMemories: 3},
	})
	assertCorrelation(t, pb)
	assertMaxMemories(t, pb, 3)
	principal := pb.GetPrincipalContext()
	if principal.GetOrgId() != "o" || principal.GetAgentId() != "a" {
		t.Fatalf("principal_context identity: org_id=%q agent_id=%q", principal.GetOrgId(), principal.GetAgentId())
	}
	if principal.GetAuthority() != "AuthService" {
		t.Fatalf("principal_context.authority=%q", principal.GetAuthority())
	}
}

func assertCorrelation(t *testing.T, pb *contextv1.AssembleContextRequest) {
	t.Helper()
	if pb.GetRequestId() != "rid" {
		t.Fatalf("request_id=%q", pb.GetRequestId())
	}
	if pb.GetTraceId() != "tid" {
		t.Fatalf("trace_id=%q", pb.GetTraceId())
	}
	if pb.GetSpanId() != "sid" {
		t.Fatalf("span_id=%q", pb.GetSpanId())
	}
}

func assertMaxMemories(t *testing.T, pb *contextv1.AssembleContextRequest, want int32) {
	t.Helper()
	if pb.GetOptions().GetMaxMemories() != want {
		t.Fatalf("max_memories=%d want %d", pb.GetOptions().GetMaxMemories(), want)
	}
}

func TestUnit_ToProto_PolicySnapshotMapsExactly(t *testing.T) {
	t.Parallel()
	env := &authv1.PolicySnapshotEnvelope{
		Algorithm: "RS256",
		KeyId:     "policy-key-v1",
		Payload:   []byte(`{"contract_version":"policy-snapshot.v1"}`),
		Signature: []byte("rs256-signature"),
	}
	got := toProto(AssembleParams{PolicySnapshot: env}).GetPolicySnapshot()
	if got == nil {
		t.Fatal("policy_snapshot missing from AssembleContextRequest")
	}
	if got.GetAlgorithm() != env.GetAlgorithm() {
		t.Fatalf("algorithm=%q want %q", got.GetAlgorithm(), env.GetAlgorithm())
	}
	if got.GetKeyId() != env.GetKeyId() {
		t.Fatalf("key_id=%q want %q", got.GetKeyId(), env.GetKeyId())
	}
	if !bytes.Equal(got.GetPayload(), env.GetPayload()) {
		t.Fatalf("payload=%q want %q", got.GetPayload(), env.GetPayload())
	}
	if !bytes.Equal(got.GetSignature(), env.GetSignature()) {
		t.Fatalf("signature=%q want %q", got.GetSignature(), env.GetSignature())
	}
}

func TestUnit_ToProto_NilPolicySnapshotStaysNil(t *testing.T) {
	t.Parallel()
	if got := toProto(AssembleParams{}).GetPolicySnapshot(); got != nil {
		t.Fatalf("policy_snapshot=%v want nil", got)
	}
}

func TestUnit_FromProto_NilFallback(t *testing.T) {
	t.Parallel()
	got := fromProto(nil)
	if !got.Fallback || got.FallbackReason != "nil_response" {
		t.Fatalf("%+v", got)
	}
}

func TestUnit_FromProto_MapsMetricsAndMemories(t *testing.T) {
	t.Parallel()
	got := fromProto(sampleAssembleResponse())
	assertMappedResult(t, got)
}

func sampleAssembleResponse() *contextv1.AssembleContextResponse {
	return &contextv1.AssembleContextResponse{
		AssembledContext: "ctx",
		TokensUsed:       10,
		MemoriesIncluded: 1,
		RequestId:        "r",
		TraceId:          "t",
		SpanId:           "s",
		ScoreSchema:      "interim_v1",
		Metrics: &contextv1.AssemblyMetrics{
			TotalMs: 12, RankingMs: 3, CandidatesEvaluated: 2,
		},
		MemoriesUsed: []*contextv1.MemoryUsed{
			{
				MemoryId: "11111111-1111-1111-1111-111111111111",
				Rank:     1, Exclusion: "included", Similarity: 0.9, Confidence: 0.8,
			},
			nil,
		},
	}
}

func assertMappedResult(t *testing.T, got AssembleResult) {
	t.Helper()
	assertMappedContext(t, got)
	assertMappedMetrics(t, got)
	assertMappedMemories(t, got)
}

func assertMappedContext(t *testing.T, got AssembleResult) {
	t.Helper()
	if got.AssembledContext != "ctx" {
		t.Fatalf("context=%q", got.AssembledContext)
	}
	if got.RequestID != "r" {
		t.Fatalf("request_id=%q", got.RequestID)
	}
	if got.TraceID != "t" {
		t.Fatalf("trace_id=%q", got.TraceID)
	}
	if got.SpanID != "s" {
		t.Fatalf("span_id=%q", got.SpanID)
	}
	if got.ScoreSchema != "interim_v1" {
		t.Fatalf("score_schema=%q", got.ScoreSchema)
	}
}

func assertMappedMetrics(t *testing.T, got AssembleResult) {
	t.Helper()
	if got.Metrics == nil {
		t.Fatal("nil metrics")
	}
	if got.Metrics.TotalMs != 12 {
		t.Fatalf("total_ms=%d", got.Metrics.TotalMs)
	}
}

func assertMappedMemories(t *testing.T, got AssembleResult) {
	t.Helper()
	if len(got.MemoriesUsed) != 1 {
		t.Fatalf("memories=%d", len(got.MemoriesUsed))
	}
	if got.MemoriesUsed[0].Exclusion != "included" {
		t.Fatalf("exclusion=%q", got.MemoriesUsed[0].Exclusion)
	}
}
