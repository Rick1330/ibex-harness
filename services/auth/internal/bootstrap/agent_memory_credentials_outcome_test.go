package bootstrap

import (
	"strings"
	"testing"

	"github.com/google/uuid"
)

type outcomeErrorCase struct {
	name    string
	outcome string
	wants   []string
}

func TestAgentServiceTokenOutcomeNil(t *testing.T) {
	orgID := uuid.MustParse("11111111-1111-4111-8111-111111111111")
	agentID := uuid.MustParse("22222222-2222-4222-8222-222222222222")
	entry := preparedAgentMemoryCredential{
		index: 3, orgID: orgID, agentID: agentID, hash: "hash", prefix: "prefix",
	}
	assertOutcomeNil(t, agentServiceTokenOutcome("inserted", entry, orgID))
	assertOutcomeNil(t, agentServiceTokenOutcome("updated", entry, orgID))
}

func assertOutcomeNil(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatalf("outcome error = %v, want nil", err)
	}
}

func TestAgentServiceTokenOutcomeErrors(t *testing.T) {
	orgID := uuid.MustParse("11111111-1111-4111-8111-111111111111")
	agentID := uuid.MustParse("22222222-2222-4222-8222-222222222222")
	entry := preparedAgentMemoryCredential{
		index: 3, orgID: orgID, agentID: agentID, hash: "hash", prefix: "prefix",
	}
	cases := []outcomeErrorCase{
		{"org_missing", "org_missing", []string{
			"organization " + orgID.String() + " is missing or soft-deleted",
			"cannot bind per-agent memory credentials",
		}},
		{"agent_invalid", "agent_invalid", []string{
			"IBEX_BOOTSTRAP_MEMORY_CREDENTIALS entry 3", agentID.String(),
			"not an active agent in organization " + orgID.String(),
		}},
		{"prefix_conflict", "prefix_conflict", []string{
			"IBEX_BOOTSTRAP_MEMORY_CREDENTIALS entry 3",
			"already bound to another token", "use a fresh value",
		}},
		{"revoked_refused", "revoked_refused", []string{
			"memory-agent-service token for agent " + agentID.String(),
			"revoked", "delete the revoked managed row(s)",
			"RUNBOOK-credential-rotation.md",
		}},
		{"unknown", "mystery", []string{"unrecognised outcome", `"mystery"`}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			assertOutcomeErrorCase(t, tc, entry, orgID)
		})
	}
}

func assertOutcomeErrorCase(
	t *testing.T,
	tc outcomeErrorCase,
	entry preparedAgentMemoryCredential,
	orgID uuid.UUID,
) {
	t.Helper()
	err := agentServiceTokenOutcome(tc.outcome, entry, orgID)
	if err == nil {
		t.Fatalf("outcome %q returned no error", tc.outcome)
	}
	for _, want := range tc.wants {
		assertOutcomeContains(t, err, want)
	}
	assertNoTokenShapeInError(t, err)
}

func assertOutcomeContains(t *testing.T, err error, want string) {
	t.Helper()
	if !strings.Contains(err.Error(), want) {
		t.Fatalf("error = %q, want substring %q", err.Error(), want)
	}
}

func assertNoTokenShapeInError(t *testing.T, err error) {
	t.Helper()
	if strings.Contains(err.Error(), "ibex_pat_") {
		t.Fatalf("error leaked a token-shaped value: %q", err.Error())
	}
	const sentinel = "ibex_pat_33333333-3333-4333-8333-333333333333_SENTINELsecret"
	if strings.Contains(err.Error(), sentinel) {
		t.Fatalf("error leaked sentinel token: %q", err.Error())
	}
}
