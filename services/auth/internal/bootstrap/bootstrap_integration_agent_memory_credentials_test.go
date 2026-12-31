//go:build integration

package bootstrap

import (
	"bytes"
	"database/sql"
	"errors"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/google/uuid"
)

type agentCredentialRow struct {
	tokenID    uuid.UUID
	orgID      uuid.UUID
	agentID    uuid.UUID
	keyID      string
	wrappedDEK []byte
	ciphertext []byte
}

func credentialForAgent(
	t *testing.T,
	f *agentMemoryFixture,
	agentID uuid.UUID,
) (agentCredentialRow, bool) {
	t.Helper()
	ctx, tx := openServiceTx(t, f.ownerDB)
	var row agentCredentialRow
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: literal statement with $n placeholders and every value bound.
	err := tx.QueryRowContext(ctx, `
		SELECT token_id, org_id, agent_id, key_id, wrapped_dek, ciphertext
		FROM ibex_core.agent_memory_credentials
		WHERE org_id = $1 AND agent_id = $2`,
		f.first.OrgID.String(), agentID.String(),
	).Scan(&row.tokenID, &row.orgID, &row.agentID, &row.keyID, &row.wrappedDEK, &row.ciphertext)
	if errors.Is(err, sql.ErrNoRows) {
		return agentCredentialRow{}, false
	}
	if err != nil {
		t.Fatalf("read agent credential: %v", err)
	}
	return row, true
}

func assertNoCredentialForAgent(t *testing.T, f *agentMemoryFixture, agentID uuid.UUID) {
	t.Helper()
	if row, ok := credentialForAgent(t, f, agentID); ok {
		t.Fatalf("agent %s still has a sealed credential row (token %s)", agentID, row.tokenID)
	}
}

func openCredentialToken(
	t *testing.T,
	f *agentMemoryFixture,
	agentID uuid.UUID,
) (string, agentCredentialRow) {
	t.Helper()
	row, ok := credentialForAgent(t, f, agentID)
	if !ok {
		t.Fatalf("agent %s has no sealed credential row", agentID)
	}
	assertCredentialRowMatchesAgent(t, row, f, agentID)
	tokenRow := f.row(row.tokenID)
	assertTokenRowForCredential(t, tokenRow, agentID)
	return openCredentialRow(t, row, tokenRow), row
}

func assertCredentialRowMatchesAgent(
	t *testing.T,
	row agentCredentialRow,
	f *agentMemoryFixture,
	agentID uuid.UUID,
) {
	t.Helper()
	if row.orgID != f.first.OrgID {
		t.Fatalf("credential row org = %s, want %s", row.orgID, f.first.OrgID)
	}
	if row.agentID != agentID {
		t.Fatalf("credential row agent = %s, want %s", row.agentID, agentID)
	}
	if row.keyID != "v1" {
		t.Fatalf("credential key_id = %q, want v1", row.keyID)
	}
	if len(row.wrappedDEK) != 60 {
		t.Fatalf("wrapped_dek length = %d, want 60", len(row.wrappedDEK))
	}
	if len(row.ciphertext) < 29 {
		t.Fatalf("ciphertext length = %d, want 29..512", len(row.ciphertext))
	}
	if len(row.ciphertext) > 512 {
		t.Fatalf("ciphertext length = %d, want 29..512", len(row.ciphertext))
	}
}

func assertTokenRowForCredential(
	t *testing.T,
	tokenRow agentTokenRow,
	agentID uuid.UUID,
) {
	t.Helper()
	if tokenRow.agentID != agentID {
		t.Fatalf("credential token agent = %s, want %s", tokenRow.agentID, agentID)
	}
	if tokenRow.revoked {
		t.Fatal("credential is backed by a revoked token")
	}
}

func openCredentialRow(
	t *testing.T,
	row agentCredentialRow,
	tokenRow agentTokenRow,
) string {
	t.Helper()
	key := testMemoryCredentialKey(t)
	aad := crypto.AgentMemoryCredentialAAD(crypto.AgentMemoryCredentialBinding{
		KeyID:       row.keyID,
		TokenID:     row.tokenID.String(),
		OrgID:       row.orgID.String(),
		AgentID:     row.agentID.String(),
		TokenPrefix: tokenRow.prefix,
	})
	plain, err := crypto.OpenWithAAD(crypto.OpenRequest{
		Master: key.master,
		Blob: crypto.SealedBlob{
			WrappedDEK: row.wrappedDEK, Ciphertext: row.ciphertext, KeyID: row.keyID,
		},
		AAD: aad,
	})
	if err != nil {
		t.Fatalf("open sealed credential for agent %s: %v", row.agentID, err)
	}
	return string(plain)
}

func assertCredentialOpens(
	t *testing.T,
	f *agentMemoryFixture,
	agentID uuid.UUID,
	wantToken string,
) agentCredentialRow {
	t.Helper()
	plain, row := openCredentialToken(t, f, agentID)
	if plain != wantToken {
		t.Fatal("sealed credential does not open to the expected token")
	}
	return row
}

func TestBootstrapIntegrationAgentMemoryCredentialsTwoAgentsAndRotation(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	rotationToken := generatePAT(t)

	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, firstToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	firstBefore := assertCredentialOpens(t, f, f.first.AgentID, firstToken)
	assertCredentialOpens(t, f, f.secondAgent, secondToken)

	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, rotationToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	firstAfter := assertCredentialOpens(t, f, f.first.AgentID, rotationToken)
	assertCredentialOpens(t, f, f.secondAgent, secondToken)
	if firstAfter.tokenID != firstBefore.tokenID {
		t.Fatal("rotation replaced the managed token id")
	}
	if bytes.Equal(firstBefore.ciphertext, firstAfter.ciphertext) {
		t.Fatal("rotation left the sealed credential ciphertext unchanged")
	}
	if bytes.Equal(firstBefore.wrappedDEK, firstAfter.wrappedDEK) {
		t.Fatal("rotation left the wrapped DEK unchanged")
	}
}

func TestBootstrapIntegrationAgentMemoryCredentialsSweepRevokesArchivedAgent(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, firstToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	secondRow := f.agentRows(f.secondAgent)[0]
	assertCredentialOpens(t, f, f.secondAgent, secondToken)

	archiveSecondAgent(t, f)
	// An empty map still runs the sweep, proving it is unconditional. The
	// configured key auto-mints (rotates) the default agent's token in the same
	// run because the map no longer names it.
	result := f.runWithMap()
	if result.AgentMemoryTokensManaged != 1 || result.AgentMemoryTokensSkipped != 0 {
		t.Fatalf("empty-map managed/skipped = %d/%d, want 1/0",
			result.AgentMemoryTokensManaged, result.AgentMemoryTokensSkipped)
	}
	if result.AgentMemoryCredentialsRevoked != 1 || result.AgentMemoryCredentialsDeleted != 1 {
		t.Fatalf("sweep = revoked %d deleted %d, want 1/1",
			result.AgentMemoryCredentialsRevoked, result.AgentMemoryCredentialsDeleted)
	}
	after := f.row(secondRow.id)
	if !after.revoked {
		t.Fatal("sweep did not revoke the archived agent's managed token")
	}
	assertNoCredentialForAgent(t, f, f.secondAgent)
	rotated, _ := openCredentialToken(t, f, f.first.AgentID)
	if rotated == firstToken {
		t.Fatal("auto-mint with an empty map did not rotate the default agent token")
	}
	assertRowBearer(t, f.agentRows(f.first.AgentID)[0], rotated)
}

func TestBootstrapIntegrationAgentMemoryCredentialsPausedRetainedAcrossReactivation(
	t *testing.T,
) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	entries := []mapEntry{
		{f.first.OrgID, f.first.AgentID, firstToken},
		{f.first.OrgID, f.secondAgent, secondToken},
	}
	f.runWithMap(entries...)
	assertCredentialOpens(t, f, f.secondAgent, secondToken)
	before := f.agentRows(f.secondAgent)[0]

	for _, status := range []string{"paused", "suspended"} {
		c := pausedRetentionCase{
			f: f, entries: entries, status: status,
			tokenID: before.id, secondToken: secondToken,
		}
		assertRetainedWhileNonActive(t, c)
		assertReactivatedAfterNonActive(t, c)
	}
}

type pausedRetentionCase struct {
	f           *agentMemoryFixture
	entries     []mapEntry
	status      string
	tokenID     uuid.UUID
	secondToken string
}

func assertRetainedWhileNonActive(t *testing.T, c pausedRetentionCase) {
	t.Helper()
	current := c.f.row(c.tokenID)
	setSecondAgentStatus(t, c.f, c.status)
	result := c.f.runWithMap(c.entries...)
	if result.AgentMemoryTokensManaged != 1 || result.AgentMemoryTokensSkipped != 1 {
		t.Fatalf("%s managed/skipped = %d/%d, want 1/1", c.status,
			result.AgentMemoryTokensManaged, result.AgentMemoryTokensSkipped)
	}
	if result.AgentMemoryCredentialsRevoked != 0 || result.AgentMemoryCredentialsDeleted != 0 {
		t.Fatalf("%s sweep revoked/deleted = %d/%d, want 0/0", c.status,
			result.AgentMemoryCredentialsRevoked, result.AgentMemoryCredentialsDeleted)
	}
	after := c.f.row(c.tokenID)
	if after.revoked {
		t.Fatalf("%s agent's managed token was revoked", c.status)
	}
	assertRowHashPrefixUnchanged(t, current, after)
	assertCredentialOpens(t, c.f, c.f.secondAgent, c.secondToken)
}

func assertReactivatedAfterNonActive(t *testing.T, c pausedRetentionCase) {
	t.Helper()
	setSecondAgentStatus(t, c.f, "active")
	reactivated := c.f.runWithMap(c.entries...)
	if reactivated.AgentMemoryTokensManaged != 2 || reactivated.AgentMemoryTokensSkipped != 0 {
		t.Fatalf("%s reactivation managed/skipped = %d/%d, want 2/0", c.status,
			reactivated.AgentMemoryTokensManaged, reactivated.AgentMemoryTokensSkipped)
	}
	reopened := assertCredentialOpens(t, c.f, c.f.secondAgent, c.secondToken)
	if reopened.tokenID != c.tokenID {
		t.Fatalf("%s reactivation replaced token %s with %s", c.status, c.tokenID, reopened.tokenID)
	}
}

func TestBootstrapIntegrationAgentMemoryCredentialsSweepAfterActiveEntries(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, firstToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	secondRow := f.agentRows(f.secondAgent)[0]

	archiveSecondAgent(t, f)
	result := f.runWithMap(mapEntry{f.first.OrgID, f.first.AgentID, firstToken})
	if result.AgentMemoryTokensManaged != 1 {
		t.Fatalf("managed = %d, want 1", result.AgentMemoryTokensManaged)
	}
	if result.AgentMemoryCredentialsRevoked != 1 || result.AgentMemoryCredentialsDeleted != 1 {
		t.Fatalf("sweep = revoked %d deleted %d, want 1/1",
			result.AgentMemoryCredentialsRevoked, result.AgentMemoryCredentialsDeleted)
	}
	if !f.row(secondRow.id).revoked {
		t.Fatal("sweep did not revoke the archived second agent's token")
	}
	assertNoCredentialForAgent(t, f, f.secondAgent)
	assertCredentialOpens(t, f, f.first.AgentID, firstToken)
}
