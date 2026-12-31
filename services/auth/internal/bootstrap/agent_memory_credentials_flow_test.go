package bootstrap

import (
	"bytes"
	"context"
	"database/sql"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/google/uuid"
)

const (
	testMemCredOrg    = "11111111-1111-4111-8111-111111111111"
	testMemCredAgent  = "22222222-2222-4222-8222-222222222222"
	testMemCredPrefix = "ibex_pat_33333333-3333-4333-8333-333333333333"
	testMemCredBearer = testMemCredPrefix + "_abcdefghijklmnop"
)

func testReconciler(
	ctx context.Context,
	tx *sql.Tx,
	orgID uuid.UUID,
	key memoryCredentialKey,
) agentMemoryReconciler {
	return agentMemoryReconciler{ctx: ctx, tx: tx, orgID: orgID, key: key}
}

func testMemoryCredentialKey(t *testing.T) memoryCredentialKey {
	t.Helper()
	mk, err := crypto.ParseMasterKeyBase64(testMemoryCredentialKeyBase64)
	if err != nil {
		t.Fatalf("parse test key: %v", err)
	}
	return memoryCredentialKey{master: mk, keyID: "v1", configured: true}
}

func requireBootstrapConfigError(
	t *testing.T,
	env map[string]string,
	wantSubstring string,
) error {
	t.Helper()
	_, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, env)))
	if err == nil {
		t.Fatalf("expected error containing %q, got nil", wantSubstring)
	}
	if !strings.Contains(err.Error(), wantSubstring) {
		t.Fatalf("error = %v, want containing %q", err, wantSubstring)
	}
	return err
}

func TestLoadBootstrapConfigMemoryCredentialEntriesRequireKey(t *testing.T) {
	entries := rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer)
	err := requireBootstrapConfigError(t, map[string]string{
		memoryCredentialsEnvVar: entries,
	}, memoryCredentialKeyEnvVar)
	assertNoSecretEcho(t, err, testMemCredBearer)
}

func TestLoadBootstrapConfigMemoryCredentialRejectsInvalidKeyWithoutEcho(t *testing.T) {
	entries := rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer)
	badKey := "not-base64-key!!"
	err := requireBootstrapConfigError(t, map[string]string{
		memoryCredentialsEnvVar:   entries,
		memoryCredentialKeyEnvVar: badKey,
	}, memoryCredentialKeyEnvVar)
	assertNoSecretEcho(t, err, badKey, testMemCredBearer)
}

func TestLoadBootstrapConfigMemoryCredentialAcceptsUnpaddedBase64(t *testing.T) {
	rawKey := strings.TrimRight(testMemoryCredentialKeyBase64, "=")
	entries := rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer)
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialsEnvVar:   entries,
		memoryCredentialKeyEnvVar: rawKey,
	})))
	if err != nil {
		t.Fatalf("loadBootstrapConfig: %v", err)
	}
	if cfg.MemoryCredentialKeyID != defaultMemoryCredentialKeyID {
		t.Fatalf("key id = %q, want %q", cfg.MemoryCredentialKeyID, defaultMemoryCredentialKeyID)
	}
}

func TestLoadBootstrapConfigMemoryCredentialKeyWithoutEntriesValidates(t *testing.T) {
	_ = requireBootstrapConfigError(t, map[string]string{
		memoryCredentialKeyEnvVar: "not-base64-key!!",
	}, memoryCredentialKeyEnvVar)
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		memoryCredentialKeyEnvVar: testMemoryCredentialKeyBase64,
	})))
	if err != nil {
		t.Fatalf("valid key without entries: %v", err)
	}
	if cfg.agentMemoryCredentials == nil {
		t.Fatal("valid key without entries did not parse a credential set")
	}
	if !cfg.agentMemoryCredentials.key.configured {
		t.Fatal("valid key without entries did not retain the configured key")
	}
	if len(cfg.agentMemoryCredentials.entries) != 0 {
		t.Fatal("key without entries created map entries")
	}
}

func TestLoadBootstrapConfigMemoryCredentialKeyIDValidation(t *testing.T) {
	t.Run("custom valid", func(t *testing.T) {
		cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
			memoryCredentialKeyIDEnvVar: "k-2026.1",
		})))
		if err != nil {
			t.Fatalf("loadBootstrapConfig: %v", err)
		}
		if cfg.MemoryCredentialKeyID != "k-2026.1" {
			t.Fatalf("key id = %q", cfg.MemoryCredentialKeyID)
		}
	})
	for _, bad := range []string{"V1", ".v1", "v/1", "v 1", strings.Repeat("a", 65)} {
		t.Run("invalid_"+bad[:min(len(bad), 8)], func(t *testing.T) {
			_ = requireBootstrapConfigError(t, map[string]string{
				memoryCredentialKeyIDEnvVar: bad,
			}, memoryCredentialKeyIDEnvVar)
		})
	}
}

func TestPrepareAgentMemoryCredentialsRequiresKey(t *testing.T) {
	_, err := prepareAgentMemoryCredentials(bootstrapConfig{
		MemoryCredentials: rawEntry(testMemCredOrg, testMemCredAgent, testMemCredBearer),
	})
	if err == nil {
		t.Fatal("missing key was accepted")
	}
	if !strings.Contains(err.Error(), memoryCredentialKeyEnvVar) {
		t.Fatalf("prepare error = %v, want missing-key error", err)
	}
	assertNoSecretEcho(t, err, testMemCredBearer)
}

type preparedEntryArgs struct {
	index   int
	orgID   uuid.UUID
	agentID uuid.UUID
	token   string
	prefix  string
}

func testPreparedEntry(args preparedEntryArgs) preparedAgentMemoryCredential {
	return preparedAgentMemoryCredential{
		index: args.index, orgID: args.orgID, agentID: args.agentID,
		token: args.token, hash: "hash-" + args.token[len(args.token)-4:],
		prefix: args.prefix,
	}
}

func testTokenFixture(suffix string) (token, prefix string) {
	prefix = "ibex_pat_" + uuid.NewString()
	token = prefix + "_" + strings.Repeat("a", 16) + suffix
	return token, prefix
}

func TestReconcileAgentMemoryCredentialSealsAndWritesCredential(t *testing.T) {
	entry := testOutcomeEntry()
	key := testMemoryCredentialKey(t)
	tokenID := uuid.New()
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		serviceTokenRow(outcomeInserted, tokenID.String()),
		agentMemoryCredentialRow(outcomeInserted, tokenID.String()),
	}})
	tx := beginFaultTx(t, db)
	skipped, err := reconcileAgentMemoryCredential(
		testReconciler(context.Background(), tx, entry.orgID, key), entry,
	)
	if err != nil {
		t.Fatalf("reconcileAgentMemoryCredential: %v", err)
	}
	if skipped {
		t.Fatal("managed entry reported skipped")
	}
	if queryCalls != 2 {
		t.Fatalf("queries = %d, want 2 (token + credential)", queryCalls)
	}
	assertSealedCredentialQueryArgs(t, sealedCredentialExpectation{
		entry: entry, tokenID: tokenID, key: key,
	})
}

type sealedCredentialExpectation struct {
	entry   preparedAgentMemoryCredential
	tokenID uuid.UUID
	key     memoryCredentialKey
}

type sealedByteWant struct {
	index  int
	minLen int
	maxLen int
	name   string
}

type sealedQueryMaterial struct {
	wrapped    []byte
	ciphertext []byte
}

func assertSealedCredentialQueryArgs(
	t *testing.T,
	want sealedCredentialExpectation,
) {
	t.Helper()
	if len(lastQueryValues) != 6 {
		t.Fatalf("credential bound arguments = %d, want 6", len(lastQueryValues))
	}
	assertSealedArgString(t, 0, want.tokenID.String())
	assertSealedArgString(t, 1, want.entry.orgID.String())
	assertSealedArgString(t, 2, want.entry.agentID.String())
	assertSealedArgString(t, 3, want.key.keyID)
	wrapped := assertSealedArgBytes(t, sealedByteWant{
		index: 4, minLen: 60, maxLen: 60, name: "wrapped_dek",
	})
	ciphertext := assertSealedArgBytes(t, sealedByteWant{
		index: 5, minLen: 29, maxLen: 512, name: "ciphertext",
	})
	if bytes.Contains(ciphertext, []byte(want.entry.token)) {
		t.Fatal("credential ciphertext carries the plaintext token")
	}
	assertSealedArgsOpen(t, want, sealedQueryMaterial{wrapped: wrapped, ciphertext: ciphertext})
}

func assertSealedArgString(t *testing.T, index int, want string) {
	t.Helper()
	if got := lastQueryValues[index].Value; got != want {
		t.Fatalf("credential arg %d = %v, want %s", index, got, want)
	}
}

func assertSealedArgBytes(t *testing.T, want sealedByteWant) []byte {
	t.Helper()
	value, ok := lastQueryValues[want.index].Value.([]byte)
	if !ok {
		t.Fatalf("%s arg = %v, want []byte", want.name, lastQueryValues[want.index].Value)
	}
	if len(value) < want.minLen {
		t.Fatalf("%s length = %d, want %d..%d", want.name, len(value), want.minLen, want.maxLen)
	}
	if len(value) > want.maxLen {
		t.Fatalf("%s length = %d, want %d..%d", want.name, len(value), want.minLen, want.maxLen)
	}
	return value
}

func assertSealedArgsOpen(
	t *testing.T,
	want sealedCredentialExpectation,
	material sealedQueryMaterial,
) {
	t.Helper()
	aad := crypto.AgentMemoryCredentialAAD(crypto.AgentMemoryCredentialBinding{
		KeyID:       want.key.keyID,
		TokenID:     want.tokenID.String(),
		OrgID:       want.entry.orgID.String(),
		AgentID:     want.entry.agentID.String(),
		TokenPrefix: want.entry.prefix,
	})
	plain, err := crypto.OpenWithAAD(crypto.OpenRequest{
		Master: want.key.master,
		Blob: crypto.SealedBlob{
			WrappedDEK: material.wrapped, Ciphertext: material.ciphertext, KeyID: want.key.keyID,
		},
		AAD: aad,
	})
	if err != nil {
		t.Fatalf("open sealed credential query args: %v", err)
	}
	if string(plain) != want.entry.token {
		t.Fatal("sealed credential does not open to the entry token")
	}
}

func TestReconcileAgentMemoryCredentialInactiveIsSkipped(t *testing.T) {
	entry := testOutcomeEntry()
	key := testMemoryCredentialKey(t)
	t.Run("token definer inactive", func(t *testing.T) {
		db := openFaultDB(t, faultConfig{rows: []faultRow{
			serviceTokenRow(outcomeAgentInactive, ""),
		}})
		skipped, err := reconcileAgentMemoryCredential(
			testReconciler(context.Background(), beginFaultTx(t, db), entry.orgID, key), entry,
		)
		if err != nil {
			t.Fatalf("reconcileAgentMemoryCredential: %v", err)
		}
		if !skipped {
			t.Fatal("inactive token outcome did not report skipped")
		}
		if queryCalls != 1 {
			t.Fatalf("queries = %d, want 1 (no credential written for inactive agent)", queryCalls)
		}
	})
	t.Run("credential definer inactive", func(t *testing.T) {
		tokenID := uuid.NewString()
		db := openFaultDB(t, faultConfig{rows: []faultRow{
			serviceTokenRow(outcomeInserted, tokenID),
			agentMemoryCredentialRow(outcomeAgentInactive, ""),
		}})
		skipped, err := reconcileAgentMemoryCredential(
			testReconciler(context.Background(), beginFaultTx(t, db), entry.orgID, key), entry,
		)
		if err != nil {
			t.Fatalf("reconcileAgentMemoryCredential: %v", err)
		}
		if !skipped {
			t.Fatal("inactive credential outcome did not report skipped")
		}
	})
}

func TestReconcileAgentMemoryCredentialErrorsDoNotLeakSecrets(t *testing.T) {
	entry := testOutcomeEntry()
	key := testMemoryCredentialKey(t)
	db := openFaultDB(t, faultConfig{
		query: errInjected, queryAfter: 1,
		rows: []faultRow{serviceTokenRow(outcomeInserted, uuid.NewString())},
	})
	_, err := reconcileAgentMemoryCredential(
		testReconciler(context.Background(), beginFaultTx(t, db), entry.orgID, key), entry,
	)
	if err == nil {
		t.Fatal("credential query error = nil, want injected error")
	}
	if !strings.Contains(err.Error(), "write per-agent memory credential") {
		t.Fatalf("credential query error = %v, want write failure", err)
	}
	assertNoSecretEcho(t, err, entry.token, testMemoryCredentialKeyBase64)
	if strings.Contains(err.Error(), "ibex_pat_") {
		t.Fatalf("error leaked token shape: %v", err)
	}
}

func TestReconcileOptionalAgentMemoryCredentialsCounts(t *testing.T) {
	orgID := uuid.New()
	agentOne := uuid.New()
	agentTwo := uuid.New()
	tokenOne, prefixOne := testTokenFixture("one")
	tokenTwo, prefixTwo := testTokenFixture("two")
	cfg := bootstrapConfig{agentMemoryCredentials: &memoryCredentialSet{
		entries: []memoryCredentialEntry{
			{orgID: orgID, agentID: agentOne, token: tokenOne, prefix: prefixOne},
			{orgID: orgID, agentID: agentTwo, token: tokenTwo, prefix: prefixTwo},
		},
		prepared: []preparedAgentMemoryCredential{
			testPreparedEntry(preparedEntryArgs{
				index: 0, orgID: orgID, agentID: agentOne, token: tokenOne, prefix: prefixOne,
			}),
			testPreparedEntry(preparedEntryArgs{
				index: 1, orgID: orgID, agentID: agentTwo, token: tokenTwo, prefix: prefixTwo,
			}),
		},
		key: testMemoryCredentialKey(t),
	}}
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		serviceTokenRow(outcomeInserted, uuid.NewString()),
		agentMemoryCredentialRow(outcomeInserted, ""),
		serviceTokenRow(outcomeAgentInactive, ""),
	}})
	counts, err := reconcileOptionalAgentMemoryCredentials(
		context.Background(), beginFaultTx(t, db), cfg, orgID,
	)
	if err != nil {
		t.Fatalf("reconcileOptionalAgentMemoryCredentials: %v", err)
	}
	if counts.managed != 1 {
		t.Fatalf("counts = %+v, want managed=1", counts)
	}
	if counts.skipped != 1 {
		t.Fatalf("counts = %+v, want skipped=1", counts)
	}
}

func TestReconcileExistingRunsSweepWithoutMap(t *testing.T) {
	orgID := uuid.New()
	cfg := testConfig(t)
	cfg.MemoryToken = ""
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		agentMemorySweepRow(3, 4),
	}})
	result, err := reconcileExisting(context.Background(), beginFaultTx(t, db), cfg,
		bootstrapResult{OrgID: orgID, AlreadyBootstrapped: true})
	if err != nil {
		t.Fatalf("reconcileExisting: %v", err)
	}
	if result.AgentMemoryCredentialsRevoked != 3 {
		t.Fatalf("sweep revoked = %d, want 3", result.AgentMemoryCredentialsRevoked)
	}
	if result.AgentMemoryCredentialsDeleted != 4 {
		t.Fatalf("sweep deleted = %d, want 4", result.AgentMemoryCredentialsDeleted)
	}
	if queryCalls != 1 {
		t.Fatalf("queries = %d, want the sweep alone", queryCalls)
	}
}

func TestReconcileAgentMemoryCredentialsForOrgError(t *testing.T) {
	db := openFaultDB(t, faultConfig{query: errInjected})
	_, err := reconcileAgentMemoryCredentialsForOrg(
		context.Background(), beginFaultTx(t, db), uuid.New(),
	)
	if err == nil {
		t.Fatal("sweep error = nil, want injected error")
	}
	if !strings.Contains(err.Error(), "reconcile per-agent memory credentials") {
		t.Fatalf("sweep error = %v, want reconcile failure", err)
	}
}

type summaryCounts struct {
	skipped string
	revoked string
	deleted string
}

func TestWriteSummariesReportSkippedAndSweepCountsWithoutSecrets(t *testing.T) {
	const sentinel = "ibex_pat_99999999-9999-4999-8999-999999999999_SENTINELsecretTOKEN"
	result := bootstrapResult{
		OrgID: uuid.New(), AgentMemoryTokensSkipped: 2,
		AgentMemoryCredentialsRevoked: 5, AgentMemoryCredentialsDeleted: 7,
		PAT: sentinel, PATPath: "/run/ibex/bootstrap.pat",
	}
	var already strings.Builder
	writeAlreadyBootstrapped(&already, result)
	want := summaryCounts{skipped: "2", revoked: "5", deleted: "7"}
	assertSkippedAndSweepSummary(t, already.String(), want)
	complete := result
	complete.AlreadyBootstrapped = false
	var completeOut strings.Builder
	writeBootstrapComplete(&completeOut, complete)
	assertSkippedAndSweepSummary(t, completeOut.String(), want)
}

func assertSkippedAndSweepSummary(
	t *testing.T,
	output string,
	want summaryCounts,
) {
	t.Helper()
	for _, expected := range []string{
		want.skipped + " inactive agent entry(ies)",
		want.revoked + " managed token(s) revoked",
		want.deleted + " sealed credential(s) deleted",
	} {
		if !strings.Contains(output, expected) {
			t.Fatalf("summary missing %q: %s", expected, output)
		}
	}
	if strings.Contains(output, "ibex_pat_") {
		t.Fatalf("summary leaked a token-shaped value: %s", output)
	}
}
