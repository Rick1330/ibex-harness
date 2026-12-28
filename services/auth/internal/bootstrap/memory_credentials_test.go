package bootstrap

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
)

type contractFixture struct {
	Accepted []contractAccepted `json:"accepted"`
	Rejected []contractRejected `json:"rejected"`
}

type contractAccepted struct {
	Raw     string `json:"raw"`
	OrgID   string `json:"org_id"`
	AgentID string `json:"agent_id"`
	Token   string `json:"token"`
}

type contractRejected struct {
	Raw    string `json:"raw"`
	Reason string `json:"reason"`
}

func contractFixturePath(t *testing.T) string {
	t.Helper()
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("runtime.Caller failed")
	}
	return filepath.Join(filepath.Dir(file), "..", "..", "..", "..", "infra", "testing", "memory_credential_contract_cases.json")
}

func loadContractFixture(t *testing.T) contractFixture {
	t.Helper()
	// nosemgrep: go_filesystem_rule-fileread -- test fixture path derived from runtime.Caller, not caller input.
	body, err := os.ReadFile(contractFixturePath(t))
	if err != nil {
		t.Fatalf("read contract fixture: %v", err)
	}
	var fixture contractFixture
	if err := json.Unmarshal(body, &fixture); err != nil {
		t.Fatalf("parse contract fixture: %v", err)
	}
	return fixture
}

func TestMemoryCredentialsContractFixture(t *testing.T) {
	fixture := loadContractFixture(t)
	t.Run("accepted", func(t *testing.T) {
		runContractCases(t, "accepted", fixture.Accepted, assertAcceptedCase)
	})
	t.Run("rejected", func(t *testing.T) {
		runContractCases(t, "rejected", fixture.Rejected, assertRejectedContractCase)
	})
}

func runContractCases[T any](t *testing.T, label string, cases []T, check func(*testing.T, T)) {
	t.Helper()
	if len(cases) == 0 {
		t.Fatalf("contract fixture has no %s cases", label)
	}
	for index, tc := range cases {
		t.Run(fmt.Sprintf("case-%d", index), func(t *testing.T) {
			check(t, tc)
		})
	}
}

func assertAcceptedCase(t *testing.T, tc contractAccepted) {
	t.Helper()
	entries, err := parseMemoryCredentials(tc.Raw, memoryCredentialsEnvVar)
	if err != nil {
		t.Fatalf("accepted case: %v", err)
	}
	if len(entries) != 1 {
		t.Fatalf("%d entries, want 1", len(entries))
	}
	assertEntryMatches(t, entries[0], tc)
}

func assertEntryMatches(t *testing.T, entry memoryCredentialEntry, want contractAccepted) {
	t.Helper()
	assertEntryIDs(t, entry, want)
	assertEntryToken(t, entry, want)
	assertEntryPrefix(t, entry, want.Token)
}

func assertEntryIDs(t *testing.T, entry memoryCredentialEntry, want contractAccepted) {
	t.Helper()
	if entry.orgID.String() != want.OrgID {
		t.Fatalf("entry org = %s, want %s", entry.orgID, want.OrgID)
	}
	if entry.agentID.String() != want.AgentID {
		t.Fatalf("entry agent = %s, want %s", entry.agentID, want.AgentID)
	}
}

func assertEntryToken(t *testing.T, entry memoryCredentialEntry, want contractAccepted) {
	t.Helper()
	if entry.token != want.Token {
		t.Fatal("entry token does not match fixture")
	}
}

func assertEntryPrefix(t *testing.T, entry memoryCredentialEntry, bearer string) {
	t.Helper()
	parsed, err := token.ParsePAT(bearer)
	if err != nil {
		t.Fatalf("parse fixture token: %v", err)
	}
	if entry.prefix != parsed.Prefix {
		t.Fatalf("entry prefix = %q, want %q", entry.prefix, parsed.Prefix)
	}
}

func assertRejectedContractCase(t *testing.T, tc contractRejected) {
	t.Helper()
	_, err := parseMemoryCredentials(tc.Raw, memoryCredentialsEnvVar)
	if err == nil {
		t.Fatal("rejected contract case accepted")
	}
	if !strings.Contains(err.Error(), tc.Reason) {
		t.Fatalf("error = %v, want %q", err, tc.Reason)
	}
	if strings.Contains(err.Error(), tc.Raw) {
		t.Fatal("error echoed raw JSON")
	}
}
