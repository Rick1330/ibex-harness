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
	"github.com/google/uuid"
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

type rejectCase struct {
	name string
	raw  string
	want string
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

func TestMemoryCredentialsContractAccepted(t *testing.T) {
	fixture := loadContractFixture(t)
	if len(fixture.Accepted) == 0 {
		t.Fatal("contract fixture has no accepted cases")
	}
	for index, tc := range fixture.Accepted {
		t.Run(fmt.Sprintf("case-%d", index), func(t *testing.T) {
			assertAcceptedCase(t, tc)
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

func TestMemoryCredentialsContractRejected(t *testing.T) {
	fixture := loadContractFixture(t)
	if len(fixture.Rejected) == 0 {
		t.Fatal("contract fixture has no rejected cases")
	}
	for index, tc := range fixture.Rejected {
		t.Run(fmt.Sprintf("case-%d", index), func(t *testing.T) {
			assertRejectedContractCase(t, tc)
		})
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
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			assertRejectedRawCase(t, tc, token)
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

func assertNoSecretEcho(t *testing.T, err error, secrets ...string) {
	t.Helper()
	for _, secret := range secrets {
		assertNoSecretEchoOne(t, err, secret)
	}
}

func assertNoSecretEchoOne(t *testing.T, err error, secret string) {
	t.Helper()
	if secret == "" {
		return
	}
	if strings.Contains(err.Error(), secret) {
		t.Fatal("validation error echoed a secret value")
	}
}

func rawEntry(org, agent, bearer string) string {
	return `[{"org_id":"` + org + `","agent_id":"` + agent + `","token":"` + bearer + `"}]`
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

func TestLoadBootstrapConfigMemoryCredentialsValid(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialsEnvVar: rawEntry(org, agent, bearer),
	})))
	if err != nil {
		t.Fatalf("loadBootstrapConfig: %v", err)
	}
	assertConfigSingleMemoryCredential(t, cfg, bearer)
}

func assertConfigSingleMemoryCredential(t *testing.T, cfg bootstrapConfig, bearer string) {
	t.Helper()
	if len(cfg.preparedMemoryCredentials()) != 0 {
		t.Fatal("hashes must be computed before the transaction, not in config load")
	}
	if cfg.agentMemoryCredentials == nil {
		t.Fatal("parsed credentials missing")
	}
	if len(cfg.agentMemoryCredentials.entries) != 1 {
		t.Fatalf("parsed entries = %d, want 1", len(cfg.agentMemoryCredentials.entries))
	}
	if cfg.agentMemoryCredentials.entries[0].token != bearer {
		t.Fatal("parsed token mismatch")
	}
}

func TestLoadBootstrapConfigMemoryCredentialsRejectsInvalid(t *testing.T) {
	_, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialsEnvVar: "not json",
	})))
	if err == nil {
		t.Fatal("invalid map accepted")
	}
	if !strings.Contains(err.Error(), "must be valid JSON") {
		t.Fatalf("invalid map error = %v", err)
	}
}

func TestLoadBootstrapConfigMemoryCredentialsRejectsLegacyCollision(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	_, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		"IBEX_MEMORY_API_TOKEN": bearer,
		memoryCredentialsEnvVar: rawEntry(org, agent, bearer),
	})))
	if err == nil {
		t.Fatal("legacy token collision accepted")
	}
	if !strings.Contains(err.Error(), "must differ from IBEX_MEMORY_API_TOKEN") {
		t.Fatalf("collision error = %v", err)
	}
	assertNoSecretEcho(t, err, bearer)
}

func TestPrepareAgentMemoryCredentialsDirectConfig(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	cfg := bootstrapConfig{MemoryCredentials: rawEntry(org, agent, bearer)}
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		t.Fatalf("prepare: %v", err)
	}
	assertPreparedSingleCredential(t, prepared, bearer)
}

func assertPreparedSingleCredential(t *testing.T, prepared *memoryCredentialSet, bearer string) {
	t.Helper()
	if prepared == nil {
		t.Fatal("prepared set is nil")
	}
	if len(prepared.prepared) != 1 {
		t.Fatalf("prepared entries = %d, want 1", len(prepared.prepared))
	}
	entry := prepared.prepared[0]
	if entry.hash == "" {
		t.Fatal("prepared entry is missing hash")
	}
	if entry.prefix == "" {
		t.Fatal("prepared entry is missing prefix")
	}
	if entry.hash == bearer {
		t.Fatal("prepared entry stored the plaintext token as hash")
	}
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

func TestMemoryCredentialsConfigLoadTrimsC0(t *testing.T) {
	for _, raw := range []string{"\x1c", "\x1c[]\x1c"} {
		t.Run(fmt.Sprintf("raw-%x", raw), func(t *testing.T) {
			assertConfigLoadTrimsEmptyC0(t, raw)
		})
	}
}

func assertConfigLoadTrimsEmptyC0(t *testing.T, raw string) {
	t.Helper()
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialsEnvVar: raw,
	})))
	if err != nil {
		t.Fatalf("loadBootstrapConfig(%q): %v", raw, err)
	}
	if cfg.agentMemoryCredentials != nil {
		t.Fatalf("loadBootstrapConfig(%q) kept entries", raw)
	}
}

func TestMemoryCredentialsDirectPrepareTrimsC0(t *testing.T) {
	prepared, err := prepareAgentMemoryCredentials(bootstrapConfig{MemoryCredentials: "\x1c"})
	if err != nil {
		t.Fatalf("prepare(\\x1c) error: %v", err)
	}
	if prepared != nil {
		t.Fatalf("prepare(\\x1c) = %+v, want nil", prepared)
	}
}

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
			"revoked", "RUNBOOK-credential-rotation.md",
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
