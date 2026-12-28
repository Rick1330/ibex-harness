package bootstrap

import (
	"context"
	"strings"
	"testing"

	"github.com/google/uuid"
)

func TestWriteSummariesReportAgentMemoryTokens(t *testing.T) {
	const sentinel = "ibex_pat_99999999-9999-4999-8999-999999999999_SENTINELsecretTOKEN"
	result := bootstrapResult{
		OrgID: uuid.New(), AgentMemoryTokensManaged: 2, PAT: sentinel,
		PATPath: "/run/ibex/bootstrap.pat",
	}
	var already strings.Builder
	writeAlreadyBootstrapped(&already, result)
	assertAgentMemorySummary(t, already.String(), "agent memory tokens: 2")
	complete := result
	complete.AlreadyBootstrapped = false
	var completeOut strings.Builder
	writeBootstrapComplete(&completeOut, complete)
	assertAgentMemorySummary(t, completeOut.String(), "Agent memory tokens: 2")
}

func assertAgentMemorySummary(t *testing.T, output, prefix string) {
	t.Helper()
	if !strings.Contains(output, prefix) {
		t.Fatalf("summary missing %q: %s", prefix, output)
	}
	if !strings.Contains(output, memoryCredentialsEnvVar) {
		t.Fatalf("summary missing env var name %s: %s", memoryCredentialsEnvVar, output)
	}
	if strings.Contains(output, "ibex_pat_") {
		t.Fatalf("summary leaked a token-shaped value: %s", output)
	}
}

func TestBootstrapReturnsMemoryCredentialPrepareError(t *testing.T) {
	result, err := bootstrap(context.Background(), nil, bootstrapConfig{MemoryCredentials: "not json"})
	assertCredentialErrorContains(t, err, "must be valid JSON")
	if result.OrgID != uuid.Nil {
		t.Fatalf("result OrgID = %s, want zero", result.OrgID)
	}
}
