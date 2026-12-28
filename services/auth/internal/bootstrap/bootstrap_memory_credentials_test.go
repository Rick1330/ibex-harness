package bootstrap

import (
	"fmt"
	"strings"
	"testing"

	"github.com/google/uuid"
)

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

func TestPrepareAgentMemoryCredentialsRejectsInvalidRaw(t *testing.T) {
	_, err := prepareAgentMemoryCredentials(bootstrapConfig{MemoryCredentials: "not json"})
	assertCredentialErrorContains(t, err, "must be valid JSON")
}

func TestPrepareAgentMemoryCredentialsRejectsLegacyCollision(t *testing.T) {
	org := "11111111-1111-4111-8111-111111111111"
	agent := "22222222-2222-4222-8222-222222222222"
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	cfg := bootstrapConfig{
		MemoryCredentials: rawEntry(org, agent, bearer),
		MemoryToken:       bearer,
	}
	_, err := prepareAgentMemoryCredentials(cfg)
	assertCredentialErrorContains(t, err, "must differ from IBEX_MEMORY_API_TOKEN")
	assertNoSecretEcho(t, err, bearer)
}

func TestPrepareAgentMemoryCredentialsUsesParsedSet(t *testing.T) {
	orgID := uuid.MustParse("11111111-1111-4111-8111-111111111111")
	agentID := uuid.MustParse("22222222-2222-4222-8222-222222222222")
	bearer := "ibex_pat_33333333-3333-4333-8333-333333333333_abcdefghijklmnop"
	cfg := bootstrapConfig{
		MemoryCredentials: "not json",
		agentMemoryCredentials: &memoryCredentialSet{entries: []memoryCredentialEntry{{
			orgID: orgID, agentID: agentID, token: bearer, prefix: "ibex_pat_33333333-3333-4333-8333-333333333333",
		}}},
	}
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		t.Fatalf("prepare: %v", err)
	}
	assertPreparedSingleCredential(t, prepared, bearer)
}
