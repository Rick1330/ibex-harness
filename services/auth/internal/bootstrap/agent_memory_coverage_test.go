package bootstrap

import (
	"context"
	"database/sql/driver"
	"testing"

	"github.com/google/uuid"
)

func TestValidateAgentMemoryOrgEntriesSuccessAndMismatch(t *testing.T) {
	org, other := uuid.New(), uuid.New()
	cfg := preparedMapConfig(t, org, uuid.New(), mustPAT(t))
	entries := cfg.preparedMemoryCredentials()
	if len(entries) != 1 {
		t.Fatalf("entries = %d, want 1", len(entries))
	}
	if err := validateAgentMemoryOrgEntries(entries, org); err != nil {
		t.Fatalf("matching org rejected: %v", err)
	}
	if err := validateAgentMemoryOrgEntries(entries, other); err == nil {
		t.Fatal("foreign org accepted")
	}
}

func TestReconcileOptionalAgentMemoryCredentialsRejectsForeignOrg(t *testing.T) {
	org := uuid.New()
	cfg := preparedMapConfig(t, org, uuid.New(), mustPAT(t))
	if _, err := reconcileOptionalAgentMemoryCredentials(
		context.Background(), nil, cfg, uuid.New(),
	); err == nil {
		t.Fatal("foreign organization accepted")
	}
}

func TestMemoryCredentialSourceLabelAutoMinted(t *testing.T) {
	auto := memoryCredentialSourceLabel(preparedAgentMemoryCredential{autoMinted: true})
	if auto != "auto-minted default agent memory token" {
		t.Fatalf("auto label = %q", auto)
	}
	manual := memoryCredentialSourceLabel(preparedAgentMemoryCredential{index: 3})
	if manual == "" {
		t.Fatal("empty manual label")
	}
}

func TestReconcileAutoMintedDefaultAgentForOrgLookupError(t *testing.T) {
	db := openFaultDB(t, faultConfig{query: errInjected})
	tx := beginFaultTx(t, db)
	if _, err := reconcileAutoMintedDefaultAgentForOrg(
		context.Background(), tx, autoMintTestConfig(t), uuid.New(),
	); err == nil {
		t.Fatal("lookup error was not returned")
	}
}

func TestReconcileAutoMintedDefaultAgentForOrgNoActiveAgent(t *testing.T) {
	db := openFaultDB(t, faultConfig{rows: []faultRow{{
		columns: []string{"owner_id", "agent_id"},
		values:  []driver.Value{nil, nil},
	}}})
	tx := beginFaultTx(t, db)
	counts, err := reconcileAutoMintedDefaultAgentForOrg(
		context.Background(), tx, autoMintTestConfig(t), uuid.New(),
	)
	if err != nil {
		t.Fatalf("no active agent returned error: %v", err)
	}
	if counts != (agentMemoryCounts{}) {
		t.Fatalf("counts = %+v, want zero", counts)
	}
}

func TestReconcileAgentMemoryEntriesWriteError(t *testing.T) {
	db := openFaultDB(t, faultConfig{query: errInjected})
	tx := beginFaultTx(t, db)
	org, agent := uuid.New(), uuid.New()
	entry := preparedAgentMemoryCredential{
		index: 0, orgID: org, agentID: agent,
		token: mustPAT(t), prefix: "ibex_pat_cov", hash: "hash-cov",
	}
	r := agentMemoryReconciler{
		ctx: context.Background(), tx: tx, orgID: org, key: testMemoryCredentialKey(t),
	}
	if _, err := reconcileAgentMemoryEntries(r, []preparedAgentMemoryCredential{entry}); err == nil {
		t.Fatal("query error was not returned")
	}
}

func TestReconcileAgentMemoryCredentialMissingTokenID(t *testing.T) {
	db := openFaultDB(t, faultConfig{rows: []faultRow{{
		columns: []string{"outcome", "token_id"},
		values:  []driver.Value{outcomeInserted, nil},
	}}})
	tx := beginFaultTx(t, db)
	org, agent := uuid.New(), uuid.New()
	entry := preparedAgentMemoryCredential{
		index: 0, orgID: org, agentID: agent,
		token: mustPAT(t), prefix: "ibex_pat_cov2", hash: "hash-cov2",
	}
	r := agentMemoryReconciler{
		ctx: context.Background(), tx: tx, orgID: org, key: testMemoryCredentialKey(t),
	}
	if _, err := reconcileAgentMemoryCredential(r, entry); err == nil {
		t.Fatal("missing token id was not rejected")
	}
}

func TestWriteIdentityCredentialsPropagatesAutoMintError(t *testing.T) {
	db := openFaultDB(t, faultConfig{query: errInjected})
	tx := beginFaultTx(t, db)
	cfg := autoMintTestConfig(t)
	if _, err := writeIdentityCredentials(context.Background(), tx, identityCredentialInput{
		cfg: cfg, orgID: uuid.New(), agentID: uuid.New(),
	}); err == nil {
		t.Fatal("auto-mint lookup error was not returned")
	}
}

func TestReconcileAutoMintedDefaultAgentReconcileError(t *testing.T) {
	org, agent := uuid.New(), uuid.New()
	cfg := autoMintTestConfig(t)
	db := openFaultDB(t, faultConfig{query: errInjected})
	tx := beginFaultTx(t, db)
	r := agentMemoryReconciler{
		ctx: context.Background(), tx: tx, orgID: org, key: cfg.preparedMemoryCredentialKey(),
	}
	if _, err := reconcileAutoMintedDefaultAgent(r, cfg, agent); err == nil {
		t.Fatal("auto-mint reconcile error was not returned")
	}
}

func TestWriteIdentityCredentialsPropagatesSweepError(t *testing.T) {
	tokenID := uuid.NewString()
	db := openFaultDB(t, faultConfig{
		queryAfter: 2,
		query:      errInjected,
		rows: []faultRow{
			{
				columns: []string{"outcome", "token_id"},
				values:  []driver.Value{outcomeInserted, tokenID},
			},
			{
				columns: []string{"outcome", "credential_token_id"},
				values:  []driver.Value{outcomeInserted, tokenID},
			},
		},
	})
	tx := beginFaultTx(t, db)
	if _, err := writeIdentityCredentials(context.Background(), tx, identityCredentialInput{
		cfg: autoMintTestConfig(t), orgID: uuid.New(), agentID: uuid.New(),
	}); err == nil {
		t.Fatal("sweep query error was not returned")
	}
}

func TestCreateIdentityRefusesPreparedMapOnFirstRun(t *testing.T) {
	org := uuid.New()
	cfg := preparedMapConfig(t, org, uuid.New(), mustPAT(t))
	if _, err := createIdentity(context.Background(), nil, cfg, org); err == nil {
		t.Fatal("first-run createIdentity accepted a prepared map")
	}
}
