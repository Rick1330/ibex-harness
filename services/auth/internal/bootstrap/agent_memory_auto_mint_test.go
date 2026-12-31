package bootstrap

import (
	"bytes"
	"context"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
)

func autoMintTestConfig(t *testing.T) bootstrapConfig {
	t.Helper()
	cfg := testConfig(t)
	cfg.MemoryToken = ""
	cfg.MemoryCredentialKey = testMemoryCredentialKeyBase64
	cfg.MemoryCredentialKeyID = "v1"
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		t.Fatalf("prepare agent memory credentials: %v", err)
	}
	cfg.agentMemoryCredentials = prepared
	return cfg
}

func queryArg(t *testing.T, query int, index int) any {
	t.Helper()
	if query < 0 || query >= len(queryLog) {
		t.Fatalf("query %d missing from log of %d", query, len(queryLog))
	}
	if index < 0 || index >= len(queryLog[query]) {
		t.Fatalf("query %d arg %d missing from %d", query, index, len(queryLog[query]))
	}
	return queryLog[query][index].Value
}

func queryString(t *testing.T, query, index int) string {
	t.Helper()
	value, ok := queryArg(t, query, index).(string)
	if !ok {
		t.Fatalf("query %d arg %d = %T, want string", query, index, queryArg(t, query, index))
	}
	return value
}

func queryBytes(t *testing.T, query, index int) []byte {
	t.Helper()
	value, ok := queryArg(t, query, index).([]byte)
	if !ok {
		t.Fatalf("query %d arg %d = %T, want []byte", query, index, queryArg(t, query, index))
	}
	return value
}

type autoMintQueryRef struct {
	orgID           uuid.UUID
	agentID         uuid.UUID
	tokenQuery      int
	credentialQuery int
}

type autoMintedCredential struct {
	plaintext string
	prefix    string
	hash      string
}

func openAutoMintedCredential(
	t *testing.T,
	ref autoMintQueryRef,
) autoMintedCredential {
	t.Helper()
	tokenID := queryString(t, ref.credentialQuery, 0)
	if got := queryString(t, ref.credentialQuery, 1); got != ref.orgID.String() {
		t.Fatalf("credential org arg = %q, want %q", got, ref.orgID)
	}
	if got := queryString(t, ref.credentialQuery, 2); got != ref.agentID.String() {
		t.Fatalf("credential agent arg = %q, want %q", got, ref.agentID)
	}
	keyID := queryString(t, ref.credentialQuery, 3)
	wrapped := queryBytes(t, ref.credentialQuery, 4)
	ciphertext := queryBytes(t, ref.credentialQuery, 5)
	prefix := queryString(t, ref.tokenQuery, 3)
	hash := queryString(t, ref.tokenQuery, 2)
	key := testMemoryCredentialKey(t)
	aad := crypto.AgentMemoryCredentialAAD(crypto.AgentMemoryCredentialBinding{
		KeyID:       keyID,
		TokenID:     tokenID,
		OrgID:       ref.orgID.String(),
		AgentID:     ref.agentID.String(),
		TokenPrefix: prefix,
	})
	plain, err := crypto.OpenWithAAD(crypto.OpenRequest{
		Master: key.master,
		Blob: crypto.SealedBlob{
			WrappedDEK: wrapped, Ciphertext: ciphertext, KeyID: keyID,
		},
		AAD: aad,
	})
	if err != nil {
		t.Fatalf("open sealed auto-minted credential: %v", err)
	}
	return autoMintedCredential{plaintext: string(plain), prefix: prefix, hash: hash}
}

func assertAutoMintTokenQuery(
	t *testing.T,
	ref autoMintQueryRef,
) (prefix, hash string) {
	t.Helper()
	if got := queryString(t, ref.tokenQuery, 0); got != ref.orgID.String() {
		t.Fatalf("token org arg = %q, want %q", got, ref.orgID)
	}
	if got := queryString(t, ref.tokenQuery, 1); got != ref.agentID.String() {
		t.Fatalf("token agent arg = %q, want %q", got, ref.agentID)
	}
	hash = queryString(t, ref.tokenQuery, 2)
	prefix = queryString(t, ref.tokenQuery, 3)
	perms, ok := queryArg(t, ref.tokenQuery, 4).(int64)
	if !ok {
		t.Fatalf("token permissions arg = %v, want int64", queryArg(t, ref.tokenQuery, 4))
	}
	if perms != int64(permissions.MemoryRead|permissions.MemoryWrite) {
		t.Fatalf("token permissions arg = %v, want 3", queryArg(t, ref.tokenQuery, 4))
	}
	return prefix, hash
}

func preparedMapConfig(
	t *testing.T,
	orgID, agentID uuid.UUID,
	bearer string,
) bootstrapConfig {
	t.Helper()
	cfg := autoMintTestConfig(t)
	cfg.MemoryCredentials = rawEntry(orgID.String(), agentID.String(), bearer)
	cfg.agentMemoryCredentials = nil
	prepared, err := prepareAgentMemoryCredentials(cfg)
	if err != nil {
		t.Fatalf("prepare map: %v", err)
	}
	cfg.agentMemoryCredentials = prepared
	return cfg
}

type autoMintRunSpec struct {
	orgID   uuid.UUID
	agentID uuid.UUID
	outcome string
	tokenID string
}

func runAutoMintReconcile(
	t *testing.T,
	cfg bootstrapConfig,
	spec autoMintRunSpec,
) agentMemoryCounts {
	t.Helper()
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		serviceTokenRow(spec.outcome, spec.tokenID),
		agentMemoryCredentialRow(spec.outcome, spec.tokenID),
	}})
	counts, err := reconcileAutoMintedDefaultAgent(
		testReconciler(
			context.Background(), beginFaultTx(t, db), spec.orgID,
			cfg.preparedMemoryCredentialKey(),
		),
		cfg, spec.agentID,
	)
	if err != nil {
		t.Fatalf("reconcileAutoMintedDefaultAgent: %v", err)
	}
	return counts
}

func assertAutoMintedCredential(
	t *testing.T,
	ref autoMintQueryRef,
) autoMintedCredential {
	t.Helper()
	prefix, hash := assertAutoMintTokenQuery(t, ref)
	cred := openAutoMintedCredential(t, ref)
	if cred.prefix != prefix {
		t.Fatal("sealed credential prefix does not match token query args")
	}
	if cred.hash != hash {
		t.Fatal("sealed credential hash does not match token query args")
	}
	parsed, err := token.ParsePAT(cred.plaintext)
	if err != nil {
		t.Fatalf("auto-minted token is not PAT-shaped: %v", err)
	}
	if parsed.Prefix != prefix {
		t.Fatalf("auto-minted prefix = %q, want %q", parsed.Prefix, prefix)
	}
	ok, err := crypto.VerifyToken(cred.plaintext, hash, crypto.ProductionParams())
	if err != nil {
		t.Fatalf("verify auto-minted token hash: %v", err)
	}
	if !ok {
		t.Fatal("stored hash does not verify auto-minted token")
	}
	if bytes.Contains(queryBytes(t, ref.credentialQuery, 5), []byte(cred.plaintext)) {
		t.Fatal("sealed ciphertext carries the plaintext token")
	}
	return cred
}

func assertAutoMintedRotated(
	t *testing.T,
	first autoMintedCredential,
	rotated autoMintedCredential,
) {
	t.Helper()
	if rotated.plaintext == first.plaintext {
		t.Fatal("second bootstrap run reused the auto-minted token plaintext")
	}
	if rotated.hash == first.hash {
		t.Fatal("second bootstrap run reused the auto-minted token hash")
	}
	if rotated.prefix == first.prefix {
		t.Fatal("second bootstrap run reused the auto-minted token prefix")
	}
}

func TestReconcileAutoMintedDefaultAgentSealsAndRotates(t *testing.T) {
	orgID := uuid.New()
	agentID := uuid.New()
	tokenID := uuid.NewString()
	cfg := autoMintTestConfig(t)
	ref := autoMintQueryRef{orgID: orgID, agentID: agentID, tokenQuery: 0, credentialQuery: 1}

	counts := runAutoMintReconcile(t, cfg, autoMintRunSpec{
		orgID: orgID, agentID: agentID, outcome: outcomeInserted, tokenID: tokenID,
	})
	if counts.managed != 1 {
		t.Fatalf("counts = %+v, want managed=1", counts)
	}
	if counts.skipped != 0 {
		t.Fatalf("counts = %+v, want skipped=0", counts)
	}
	if queryCalls != 2 {
		t.Fatalf("queries = %d, want 2 (token + credential)", queryCalls)
	}
	first := assertAutoMintedCredential(t, ref)

	result := bootstrapResult{
		OrgID: orgID, AgentMemoryTokensManaged: counts.managed,
		PATPath: "/run/ibex/bootstrap.pat",
	}
	assertAutoMintNotInSummaries(t, result, first.plaintext)

	rotatedTokenID := uuid.NewString()
	rotatedCounts := runAutoMintReconcile(t, cfg, autoMintRunSpec{
		orgID: orgID, agentID: agentID, outcome: outcomeUpdated, tokenID: rotatedTokenID,
	})
	if rotatedCounts.managed != 1 {
		t.Fatalf("second run counts = %+v, want managed=1", rotatedCounts)
	}
	rotated := assertAutoMintedCredential(t, ref)
	assertAutoMintedRotated(t, first, rotated)
	assertAutoMintNotInSummaries(t, result, rotated.plaintext)
}

func assertNoTokenMaterial(t *testing.T, output, plaintext, label string) {
	t.Helper()
	if strings.Contains(output, plaintext) {
		t.Fatalf("%s leaked token material: %s", label, output)
	}
	if strings.Contains(output, "ibex_pat_") {
		t.Fatalf("%s leaked token-shaped material: %s", label, output)
	}
}

func assertAutoMintNotInSummaries(
	t *testing.T,
	result bootstrapResult,
	plaintext string,
) {
	t.Helper()
	var already strings.Builder
	writeAlreadyBootstrapped(&already, result)
	assertNoTokenMaterial(t, already.String(), plaintext, "already-bootstrapped summary")
	var complete strings.Builder
	writeBootstrapComplete(&complete, result)
	assertNoTokenMaterial(t, complete.String(), plaintext, "completion summary")
}

func TestReconcileAutoMintedDefaultAgentTreatsRevokedRefusedAsSkip(t *testing.T) {
	orgID := uuid.New()
	agentID := uuid.New()
	cfg := autoMintTestConfig(t)
	counts := runAutoMintReconcile(t, cfg, autoMintRunSpec{
		orgID: orgID, agentID: agentID,
		outcome: outcomeRevokedRefused, tokenID: uuid.NewString(),
	})
	if counts.managed != 0 || counts.skipped != 1 {
		t.Fatalf("counts = %+v, want managed=0 skipped=1", counts)
	}
	if queryCalls != 1 {
		t.Fatalf("queries = %d, want 1 (token write stopped at revoked_refused)", queryCalls)
	}
}

func TestReconcileAutoMintedDefaultAgentSkipsWhenMapCoversAgent(t *testing.T) {
	orgID := uuid.New()
	agentID := uuid.New()
	otherAgent := uuid.New()
	cfg := preparedMapConfig(t, orgID, agentID, mustPAT(t))

	db := openFaultDB(t, faultConfig{})
	counts, err := reconcileAutoMintedDefaultAgent(
		testReconciler(
			context.Background(), beginFaultTx(t, db), orgID, cfg.preparedMemoryCredentialKey(),
		),
		cfg, agentID,
	)
	if err != nil {
		t.Fatalf("reconcileAutoMintedDefaultAgent: %v", err)
	}
	if counts != (agentMemoryCounts{}) {
		t.Fatalf("counts=%+v, want no auto-mint when map names the agent", counts)
	}
	if queryCalls != 0 {
		t.Fatalf("queries = %d, want no auto-mint when map names the agent", queryCalls)
	}

	cfg = preparedMapConfig(t, orgID, otherAgent, mustPAT(t))
	counts = runAutoMintReconcile(t, cfg, autoMintRunSpec{
		orgID: orgID, agentID: agentID, outcome: outcomeUpdated, tokenID: uuid.NewString(),
	})
	if counts.managed != 1 {
		t.Fatalf("other-agent map: counts=%+v, want auto-mint", counts)
	}
	if queryCalls != 2 {
		t.Fatalf("other-agent map: queries=%d, want auto-mint", queryCalls)
	}
}

func TestReconcileAutoMintedDefaultAgentSkipsWhenKeyAbsent(t *testing.T) {
	cfg := testConfig(t)
	cfg.MemoryToken = ""
	cfg.agentMemoryCredentials = nil
	db := openFaultDB(t, faultConfig{})
	counts, err := reconcileAutoMintedDefaultAgent(
		testReconciler(
			context.Background(), beginFaultTx(t, db), uuid.New(), cfg.preparedMemoryCredentialKey(),
		),
		cfg, uuid.New(),
	)
	if err != nil {
		t.Fatalf("reconcileAutoMintedDefaultAgent: %v", err)
	}
	if counts != (agentMemoryCounts{}) {
		t.Fatalf("key absent: counts=%+v, want no-op", counts)
	}
	if queryCalls != 0 {
		t.Fatalf("key absent: queries=%d, want no-op", queryCalls)
	}
}

func TestCreateIdentityAutoMintsDefaultAgentMemoryCredential(t *testing.T) {
	cfg := autoMintTestConfig(t)
	tokenID := uuid.NewString()
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		identityRow(),
		serviceTokenRow(outcomeInserted, tokenID),
		agentMemoryCredentialRow(outcomeInserted, tokenID),
		agentMemorySweepRow(0, 0),
	}})
	result, err := createIdentity(context.Background(), beginFaultTx(t, db), cfg, uuid.New())
	if err != nil {
		t.Fatalf("createIdentity: %v", err)
	}
	if result.AgentMemoryTokensManaged != 1 {
		t.Fatalf("managed=%d, want 1", result.AgentMemoryTokensManaged)
	}
	if result.AgentMemoryTokensSkipped != 0 {
		t.Fatalf("skipped=%d, want 0", result.AgentMemoryTokensSkipped)
	}
	if queryCalls != 4 {
		t.Fatalf("queries = %d, want 4 (identity, token, credential, sweep)", queryCalls)
	}
	ref := autoMintQueryRef{
		orgID: result.OrgID, agentID: result.AgentID, tokenQuery: 1, credentialQuery: 2,
	}
	cred := assertAutoMintedCredential(t, ref)
	assertAutoMintNotInSummaries(t, result, cred.plaintext)
}

func TestReconcileExistingAutoMintsDefaultAgentOnlyWithoutMapEntry(t *testing.T) {
	cfg := autoMintTestConfig(t)
	orgID := uuid.New()
	agentID := uuid.New()
	tokenID := uuid.NewString()
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		subjectsRow(uuid.NewString(), agentID.String()),
		serviceTokenRow(outcomeInserted, tokenID),
		agentMemoryCredentialRow(outcomeInserted, tokenID),
		agentMemorySweepRow(0, 0),
	}})
	result, err := reconcileExisting(context.Background(), beginFaultTx(t, db), cfg,
		bootstrapResult{OrgID: orgID, AlreadyBootstrapped: true})
	if err != nil {
		t.Fatalf("reconcileExisting: %v", err)
	}
	if result.AgentMemoryTokensManaged != 1 {
		t.Fatalf("managed=%d, want 1", result.AgentMemoryTokensManaged)
	}
	if queryCalls != 4 {
		t.Fatalf("queries=%d, want 4", queryCalls)
	}
	if got := queryString(t, 0, 0); got != orgID.String() {
		t.Fatalf("lookup org arg = %q, want %q", got, orgID)
	}
	ref := autoMintQueryRef{orgID: orgID, agentID: agentID, tokenQuery: 1, credentialQuery: 2}
	cred := openAutoMintedCredential(t, ref)
	assertAutoMintNotInSummaries(t, result, cred.plaintext)
}

func TestReconcileExistingDoesNotAutoMintCoveredDefaultAgent(t *testing.T) {
	orgID := uuid.New()
	agentID := uuid.New()
	mapBearer := mustPAT(t)
	cfg := preparedMapConfig(t, orgID, agentID, mapBearer)
	tokenID := uuid.NewString()
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		serviceTokenRow(outcomeInserted, tokenID),
		agentMemoryCredentialRow(outcomeInserted, tokenID),
		subjectsRow(uuid.NewString(), agentID.String()),
		agentMemorySweepRow(0, 0),
	}})
	result, err := reconcileExisting(context.Background(), beginFaultTx(t, db), cfg,
		bootstrapResult{OrgID: orgID, AlreadyBootstrapped: true})
	if err != nil {
		t.Fatalf("reconcileExisting: %v", err)
	}
	if result.AgentMemoryTokensManaged != 1 {
		t.Fatalf("managed=%d, want map entry only (1)", result.AgentMemoryTokensManaged)
	}
	if queryCalls != 4 {
		t.Fatalf("queries=%d, want map entry only (4)", queryCalls)
	}
	if got := queryString(t, 0, 2); got == "" {
		t.Fatal("map token hash missing")
	}
	assertAutoMintNotInSummaries(t, result, mapBearer)
}
