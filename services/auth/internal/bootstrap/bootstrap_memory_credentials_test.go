package bootstrap

import (
	"encoding/base64"
	"fmt"
	"strings"
	"testing"

	"github.com/google/uuid"
)

// deterministicMemoryCredentialKey is 32 deterministic bytes (0..31),
// shared by unit and integration tests. Production keys are random.
func deterministicMemoryCredentialKey() string {
	key := make([]byte, 32)
	for i := range key {
		key[i] = byte(i)
	}
	return base64.StdEncoding.EncodeToString(key)
}

var testMemoryCredentialKeyBase64 = deterministicMemoryCredentialKey()

func directCredentialConfig(bearer string) bootstrapConfig {
	return bootstrapConfig{
		MemoryCredentials:   rawEntry(testMemCredOrg, testMemCredAgent, bearer),
		MemoryCredentialKey: testMemoryCredentialKeyBase64,
	}
}

func TestLoadBootstrapConfigMemoryCredentialsValid(t *testing.T) {
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialsEnvVar:     rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer),
		memoryCredentialKeyEnvVar:   testMemoryCredentialKeyBase64,
		memoryCredentialKeyIDEnvVar: "v1",
	})))
	if err != nil {
		t.Fatalf("loadBootstrapConfig: %v", err)
	}
	assertConfigSingleMemoryCredential(t, cfg, testMemCredBearer)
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
	_, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		"IBEX_MEMORY_API_TOKEN": testMemCredBearer,
		memoryCredentialsEnvVar: rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer),
	})))
	if err == nil {
		t.Fatal("legacy token collision accepted")
	}
	if !strings.Contains(err.Error(), "must differ from IBEX_MEMORY_API_TOKEN") {
		t.Fatalf("collision error = %v", err)
	}
	assertNoSecretEcho(t, err, testMemCredBearer)
}

func TestPrepareAgentMemoryCredentialsDirectConfig(t *testing.T) {
	prepared, err := prepareAgentMemoryCredentials(directCredentialConfig(testMemCredBearer))
	if err != nil {
		t.Fatalf("prepare: %v", err)
	}
	assertPreparedSingleCredential(t, prepared, testMemCredBearer)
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
	cfg := directCredentialConfig(testMemCredBearer)
	cfg.MemoryToken = testMemCredBearer
	_, err := prepareAgentMemoryCredentials(cfg)
	assertCredentialErrorContains(t, err, "must differ from IBEX_MEMORY_API_TOKEN")
	assertNoSecretEcho(t, err, testMemCredBearer)
}

func TestPrepareAgentMemoryCredentialsUsesParsedSet(t *testing.T) {
	orgID := uuid.MustParse(testMemCredOrg)
	agentID := uuid.MustParse(testMemCredAgent)
	cfg := bootstrapConfig{
		MemoryCredentials:   "not json",
		MemoryCredentialKey: testMemoryCredentialKeyBase64,
		agentMemoryCredentials: &memoryCredentialSet{entries: []memoryCredentialEntry{{
			orgID: orgID, agentID: agentID, token: testMemCredBearer, prefix: testMemCredPrefix,
		}}},
	}
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		t.Fatalf("prepare: %v", err)
	}
	assertPreparedSingleCredential(t, prepared, testMemCredBearer)
}
