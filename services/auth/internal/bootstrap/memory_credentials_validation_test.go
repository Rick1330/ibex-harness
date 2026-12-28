package bootstrap

import (
	"fmt"
	"strings"
	"testing"

	"github.com/google/uuid"
)

type rejectCase struct {
	name string
	raw  string
	want string
}

func TestMemoryCredentialsEdgeCases(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	upperOrg := "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"
	upperAgent := "BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB"
	token := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	cases := []rejectCase{
		{"uppercase uuid", rawEntry(upperOrg, agent, token), "canonical UUID"},
		{"uppercase agent uuid", rawEntry(org, upperAgent, token), "canonical UUID"},
		{"extra key", `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":"` + token + `","extra":"x"}]`, "must contain exactly"},
		{"missing key", `[{"org_id":"` + org + `","agent_id":"` + agent + `"}]`, "must contain exactly"},
		{"missing org_id with extra key", `[{"agent_id":"` + agent + `","token":"` + token + `","extra":"x"}]`, "must contain exactly"},
		{"missing agent_id with extra key", `[{"org_id":"` + org + `","token":"` + token + `","extra":"x"}]`, "must contain exactly"},
		{"invalid uuid syntax", rawEntry("not-a-uuid", agent, token), "canonical UUID"},
		{"non-string uuid", `[{"org_id":1,"agent_id":"` + agent + `","token":"` + token + `"}]`, "canonical UUID"},
		{"non-string token", `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":1}]`, "token must be a string"},
		{"null token", `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":null}]`, "token must be a string"},
		{"short secret 15", rawEntry(org, agent, "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmno"), "PAT-shaped"},
		{"token over 128 bytes", rawEntry(org, agent, "ibex_pat_33333333-3333-4333-8333-333333333333_"+strings.Repeat("a", 84)), "PAT-shaped"},
		{"trailing json", "[] {}", "must be valid JSON"},
		{"non-object entry", `[1]`, "must contain exactly"},
		{"not a list", `{"org_id":"` + org + `"}`, "must be a JSON list"},
		{"duplicate token value", `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":"` + token + `"},{"org_id":"44444444-4444-4444-8444-444444444444","agent_id":"55555555-5555-4555-8555-555555555555","token":"` + token + `"}]`, "repeats a token value"},
	}
	secrets := map[string]string{
		"short secret 15":      "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmno",
		"token over 128 bytes": "ibex_pat_33333333-3333-4333-8333-333333333333_" + strings.Repeat("a", 84),
	}
	for _, tc := range cases {
		secret := token
		if override, ok := secrets[tc.name]; ok {
			secret = override
		}
		t.Run(tc.name, func(t *testing.T) {
			assertRejectedRawCase(t, tc, secret)
		})
	}
}

func assertRejectedRawCase(t *testing.T, tc rejectCase, secret string) {
	t.Helper()
	_, err := parseMemoryCredentials(tc.raw, memoryCredentialsEnvVar)
	if err == nil {
		t.Fatalf("case %q accepted", tc.name)
	}
	if !strings.Contains(err.Error(), tc.want) {
		t.Fatalf("error = %v, want %q", err, tc.want)
	}
	assertNoSecretEcho(t, err, secret)
}

func TestMemoryCredentialsSecretLength16(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	if _, err := parseMemoryCredentials(rawEntry(org, agent, bearer), memoryCredentialsEnvVar); err != nil {
		t.Fatalf("16-char secret rejected: %v", err)
	}
}

func TestMemoryCredentialsTokenByteBounds(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	prefix := "ibex_pat_33333333-3333-4333-8333-333333333333_"
	maxToken := prefix + strings.Repeat("a", maxMemoryCredentialTokenBytes-len(prefix))
	if len(maxToken) != maxMemoryCredentialTokenBytes {
		t.Fatalf("fixture token length = %d", len(maxToken))
	}
	if _, err := parseMemoryCredentials(rawEntry(org, agent, maxToken), memoryCredentialsEnvVar); err != nil {
		t.Fatalf("128-byte token rejected: %v", err)
	}
	overToken := prefix + strings.Repeat("a", maxMemoryCredentialTokenBytes-len(prefix)+1)
	if _, err := parseMemoryCredentials(rawEntry(org, agent, overToken), memoryCredentialsEnvVar); err == nil {
		t.Fatal("129-byte token accepted")
	}
}

func TestMemoryCredentialsWhitespaceOnlyEmpty(t *testing.T) {
	entries, err := parseMemoryCredentials(" \n\t ", memoryCredentialsEnvVar)
	if err != nil {
		t.Fatalf("whitespace-only error: %v", err)
	}
	if len(entries) != 0 {
		t.Fatalf("whitespace-only = %d entries, want 0", len(entries))
	}
}

func TestMemoryCredentialsEntryCount1024(t *testing.T) {
	entries, err := parseMemoryCredentials(credentialList(t, maxMemoryCredentialEntries), memoryCredentialsEnvVar)
	if err != nil {
		t.Fatalf("1024 entries error: %v", err)
	}
	if len(entries) != maxMemoryCredentialEntries {
		t.Fatalf("1024 entries = %d", len(entries))
	}
}

func TestMemoryCredentialsEntryCount1025(t *testing.T) {
	_, err := parseMemoryCredentials(credentialList(t, maxMemoryCredentialEntries+1), memoryCredentialsEnvVar)
	if err == nil {
		t.Fatal("1025 entries accepted")
	}
	if !strings.Contains(err.Error(), "at most") {
		t.Fatalf("1025 entries error = %v", err)
	}
}

func TestMemoryCredentialsRawSize512KiB(t *testing.T) {
	raw := "[" + strings.Repeat(" ", maxMemoryCredentialsRawBytes-2) + "]"
	if len(raw) != maxMemoryCredentialsRawBytes {
		t.Fatalf("raw length = %d, want %d", len(raw), maxMemoryCredentialsRawBytes)
	}
	if _, err := parseMemoryCredentials(raw, memoryCredentialsEnvVar); err != nil {
		t.Fatalf("512 KiB raw rejected: %v", err)
	}
}

func TestMemoryCredentialsRawSizeOver512KiB(t *testing.T) {
	raw := "[" + strings.Repeat(" ", maxMemoryCredentialsRawBytes-1) + "]"
	_, err := parseMemoryCredentials(raw, memoryCredentialsEnvVar)
	if err == nil {
		t.Fatal("oversized raw accepted")
	}
	if !strings.Contains(err.Error(), "maximum size") {
		t.Fatalf("oversized raw error = %v", err)
	}
}

func credentialList(t *testing.T, count int) string {
	t.Helper()
	var b strings.Builder
	b.WriteByte('[')
	for i := 0; i < count; i++ {
		writeCredentialListItem(&b, i)
	}
	b.WriteByte(']')
	return b.String()
}

func writeCredentialListItem(b *strings.Builder, index int) {
	if index > 0 {
		b.WriteByte(',')
	}
	id := uuid.New()
	orgID := uuid.New()
	secret := fmt.Sprintf("%016x", index)
	fmt.Fprintf(b, `{"org_id":"%s","agent_id":"%s","token":"ibex_pat_%s_%s"}`,
		orgID, id, uuid.New(), secret)
}

func TestMemoryCredentialsPythonStripEmpty(t *testing.T) {
	for _, raw := range []string{"\x1c", "\x1c[]\x1c", "\x1d\x1e\x1f"} {
		t.Run(fmt.Sprintf("raw-%x", raw), func(t *testing.T) {
			assertEmptyParsedCredentials(t, raw)
		})
	}
}

func assertEmptyParsedCredentials(t *testing.T, raw string) {
	t.Helper()
	entries, err := parseMemoryCredentials(raw, memoryCredentialsEnvVar)
	if err != nil {
		t.Fatalf("raw %q error: %v", raw, err)
	}
	if len(entries) != 0 {
		t.Fatalf("raw %q = %d entries, want empty", raw, len(entries))
	}
}

func TestMemoryCredentialsPythonStripWrapsValidEntry(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	entries, err := parseMemoryCredentials("\x1c"+rawEntry(org, agent, bearer)+"\x1c", memoryCredentialsEnvVar)
	if err != nil {
		t.Fatalf("C0-wrapped entry error: %v", err)
	}
	if len(entries) != 1 {
		t.Fatalf("C0-wrapped entries = %d, want 1", len(entries))
	}
	if entries[0].token != bearer {
		t.Fatal("C0-wrapped token mismatch")
	}
}
