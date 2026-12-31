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

const testSentinelToken = "ibex_pat_33333333-3333-4333-8333-333333333333_SENTINELsecret"

func testOutcomeEntry() preparedAgentMemoryCredential {
	agentID := uuid.MustParse("22222222-2222-4222-8222-222222222222")
	orgID := uuid.MustParse("11111111-1111-4111-8111-111111111111")
	return preparedAgentMemoryCredential{
		index: 3, orgID: orgID, agentID: agentID,
		token: testSentinelToken, hash: "hash",
		prefix: "ibex_pat_33333333-3333-4333-8333-333333333333",
	}
}

func TestAgentMemoryTokenOutcomeNil(t *testing.T) {
	entry := testOutcomeEntry()
	for _, outcome := range []string{outcomeInserted, outcomeUpdated} {
		skipped, err := agentMemoryTokenOutcome(outcome, entry, entry.orgID)
		if err != nil || skipped {
			t.Fatalf("token outcome %q = skipped %t err %v, want false nil", outcome, skipped, err)
		}
	}
}

func TestAgentMemoryTokenOutcomeSkips(t *testing.T) {
	cases := []struct {
		name       string
		outcome    string
		autoMinted bool
	}{
		{name: "inactive", outcome: outcomeAgentInactive},
		{name: "auto-minted revoked_refused", outcome: outcomeRevokedRefused, autoMinted: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			entry := testOutcomeEntry()
			entry.autoMinted = tc.autoMinted
			skipped, err := agentMemoryTokenOutcome(tc.outcome, entry, entry.orgID)
			if err != nil {
				t.Fatalf("%s returned error: %v", tc.outcome, err)
			}
			if !skipped {
				t.Fatalf("%s did not report a skipped entry", tc.outcome)
			}
		})
	}
}

func TestAgentMemoryTokenOutcomeErrors(t *testing.T) {
	entry := testOutcomeEntry()
	orgID, agentID := entry.orgID, entry.agentID
	cases := []outcomeErrorCase{
		{"org_missing", outcomeOrgMissing, []string{
			"organization " + orgID.String() + " is missing or soft-deleted",
			"cannot bind per-agent memory credentials",
		}},
		{"agent_invalid", outcomeAgentInvalid, []string{
			"IBEX_BOOTSTRAP_MEMORY_CREDENTIALS entry 3", agentID.String(),
			"not an active agent in organization " + orgID.String(),
		}},
		{"prefix_conflict", outcomePrefixConflict, []string{
			"IBEX_BOOTSTRAP_MEMORY_CREDENTIALS entry 3",
			"already bound to another token", "use a fresh value",
		}},
		{"revoked_refused", outcomeRevokedRefused, []string{
			"memory-agent-service token for agent " + agentID.String(),
			"revoked", "delete the revoked managed row(s)",
			"RUNBOOK-credential-rotation.md",
		}},
		{"unknown", "mystery", []string{"unrecognised outcome", `"mystery"`}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			assertTokenOutcomeErrorCase(t, tc, entry)
		})
	}
}

func assertTokenOutcomeErrorCase(
	t *testing.T,
	tc outcomeErrorCase,
	entry preparedAgentMemoryCredential,
) {
	t.Helper()
	skipped, err := agentMemoryTokenOutcome(tc.outcome, entry, entry.orgID)
	if skipped {
		t.Fatalf("outcome %q reported skipped alongside error", tc.outcome)
	}
	if err == nil {
		t.Fatalf("outcome %q returned no error", tc.outcome)
	}
	for _, want := range tc.wants {
		assertOutcomeContains(t, err, want)
	}
	assertNoTokenShapeInError(t, err)
}

func TestAgentMemoryCredentialOutcomeNilAndInactive(t *testing.T) {
	entry := testOutcomeEntry()
	for _, outcome := range []string{outcomeInserted, outcomeUpdated} {
		skipped, err := agentMemoryCredentialOutcome(outcome, entry, entry.orgID)
		if err != nil || skipped {
			t.Fatalf("credential outcome %q = skipped %t err %v, want false nil", outcome, skipped, err)
		}
	}
	skipped, err := agentMemoryCredentialOutcome(outcomeAgentInactive, entry, entry.orgID)
	if err != nil || !skipped {
		t.Fatalf("credential agent_inactive = skipped %t err %v, want true nil", skipped, err)
	}
}

func TestAgentMemoryCredentialOutcomeErrors(t *testing.T) {
	entry := testOutcomeEntry()
	orgID, agentID := entry.orgID, entry.agentID
	cases := []outcomeErrorCase{
		{"token_invalid", outcomeTokenInvalid, []string{
			"memory-agent-service token for agent " + agentID.String(),
			"organization " + orgID.String(), "no longer valid",
		}},
		{"org_missing", outcomeOrgMissing, []string{
			"organization " + orgID.String() + " is missing or soft-deleted",
		}},
		{"unknown", "sideways", []string{"unrecognised outcome", `"sideways"`}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			skipped, err := agentMemoryCredentialOutcome(tc.outcome, entry, entry.orgID)
			if skipped {
				t.Fatalf("outcome %q reported skipped alongside error", tc.outcome)
			}
			if err == nil {
				t.Fatalf("outcome %q returned no error", tc.outcome)
			}
			for _, want := range tc.wants {
				assertOutcomeContains(t, err, want)
			}
			assertNoTokenShapeInError(t, err)
		})
	}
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
	if strings.Contains(err.Error(), testSentinelToken) {
		t.Fatalf("error leaked sentinel token: %q", err.Error())
	}
}
