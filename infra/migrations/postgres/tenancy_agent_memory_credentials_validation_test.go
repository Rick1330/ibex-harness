//go:build integration

package postgres

import (
	"bytes"
	"database/sql"
	"strings"
	"testing"

	"github.com/google/uuid"
)

type memValidationFixture struct {
	f       *tenancyFixture
	tenant  seededAgentTenant
	tokenID string
	wrapped []byte
	cipher  []byte
}

func TestAgentMemoryCredentialValidationAndTokenInvalid(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "mem-cred-validate")
	token := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-cred-valid", "ibex_pat_cred_valid"))
	tokenID := assertMemTokenInserted(t, token)
	fixture := memValidationFixture{
		f: f, tenant: tenant, tokenID: tokenID,
		wrapped: memWrapped(0x55), cipher: memCipher(0x66),
	}
	assertInvalidCredentialInputs(t, fixture)
	assertInvalidCredentialTokenCases(t, fixture)
	assertInvalidCredentialFieldCases(t, fixture)
	assertCredentialInactiveDoesNotWrite(t, f)
	assertCredentialOrgMissing(t, f)
	assertCredentialStaleRowCleanup(t, f)
}

func assertInvalidCredentialInputs(t *testing.T, v memValidationFixture) {
	t.Helper()
	invalidInputs := []struct {
		name    string
		keyID   string
		wrapped []byte
		cipher  []byte
	}{
		{"key uppercase", "Key-1", v.wrapped, v.cipher},
		{"key too long", strings.Repeat("a", 65), v.wrapped, v.cipher},
		{"key bad start", "-key", v.wrapped, v.cipher},
		{"wrapped short", "key-ok", bytes.Repeat([]byte{1}, 59), v.cipher},
		{"wrapped long", "key-ok", bytes.Repeat([]byte{1}, 61), v.cipher},
		{"cipher short", "key-ok", v.wrapped, bytes.Repeat([]byte{1}, 28)},
		{"cipher long", "key-ok", v.wrapped, bytes.Repeat([]byte{1}, 513)},
	}
	for _, tc := range invalidInputs {
		t.Run("input/"+tc.name, func(t *testing.T) {
			_, err := callMemCredential(t, v.f, memCredentialCall{
				tokenID: v.tokenID, orgID: v.tenant.orgID, agentID: v.tenant.agentID,
				keyID: tc.keyID, wrapped: tc.wrapped, cipher: tc.cipher,
			})
			v.f.requireGuardError(err, sqlState{code: "22023"}, "bootstrap_upsert_agent_memory_credential")
		})
	}
	assertMemSealedForToken(t, v.f, v.tokenID, 0)
}

func assertInvalidCredentialTokenCases(t *testing.T, v memValidationFixture) {
	t.Helper()
	other := seedAgentTenant(t, v.f, "mem-cred-other")
	otherAgent := v.f.seedAgent(v.f.t.Context(), v.tenant.orgID, "mem-cred-other-agent", sql.NullString{String: v.tenant.ownerID, Valid: true})
	tokenCases := []struct {
		name    string
		tokenID string
		orgID   string
		agentID string
		setup   func() error
	}{
		{"missing token", uuid.NewString(), v.tenant.orgID, v.tenant.agentID, nil},
		{"wrong org", v.tokenID, other.orgID, v.tenant.agentID, nil},
		{"wrong agent", v.tokenID, v.tenant.orgID, otherAgent, nil},
		{"expired", v.tokenID, v.tenant.orgID, v.tenant.agentID, func() error {
			return execMemCredSQL(v.f, `UPDATE ibex_core.tokens SET expires_at = NOW() - interval '1 minute' WHERE id = $1::uuid`, v.tokenID)
		}},
		{"revoked", v.tokenID, v.tenant.orgID, v.tenant.agentID, func() error {
			return execMemCredSQL(v.f, `UPDATE ibex_core.tokens SET expires_at = NULL, is_revoked = true, revoked_at = NOW() WHERE id = $1::uuid`, v.tokenID)
		}},
	}
	for _, tc := range tokenCases {
		t.Run("token/"+tc.name, func(t *testing.T) {
			runTokenCaseSetup(t, tc.setup)
			res, err := callMemCredential(t, v.f, memCredentialCall{
				tokenID: tc.tokenID, orgID: tc.orgID, agentID: tc.agentID,
				keyID: "key-ok", wrapped: v.wrapped, cipher: v.cipher,
			})
			if err != nil {
				t.Fatalf("credential call: %v", err)
			}
			assertMemOutcome(t, res, "token_invalid", "")
			assertMemSealedForOrg(t, v.f, v.tenant.orgID, 0)
		})
	}
}

func runTokenCaseSetup(t *testing.T, setup func() error) {
	t.Helper()
	if setup == nil {
		return
	}
	if err := setup(); err != nil {
		t.Fatalf("token mutation: %v", err)
	}
}

func assertInvalidCredentialFieldCases(t *testing.T, v memValidationFixture) {
	t.Helper()
	fieldCases := []struct {
		name  string
		sql   string
		extra any
	}{
		{"non-null user", `UPDATE ibex_core.tokens SET user_id = $2::uuid WHERE id = $1::uuid`, v.tenant.ownerID},
		{"wrong type", `UPDATE ibex_core.tokens SET type = 'pat' WHERE id = $1::uuid`, nil},
		{"wrong name", `UPDATE ibex_core.tokens SET name = 'memory-service' WHERE id = $1::uuid`, nil},
		{"wrong mask", `UPDATE ibex_core.tokens SET permissions = 7 WHERE id = $1::uuid`, nil},
	}
	for _, tc := range fieldCases {
		t.Run("field/"+tc.name, func(t *testing.T) {
			freshToken := seedMemTokenRow(t, v.f, memTokenSeed{
				orgID: v.tenant.orgID, agentID: sql.NullString{String: v.tenant.agentID, Valid: true},
				hash: "hash-field-" + uuid.NewString(), prefix: "ibex_pat_field_" + uuid.NewString(),
				perms: 3,
			})
			if err := execMemCredSQL(v.f, tc.sql, fieldMutationArgs(freshToken, tc.extra)...); err != nil {
				t.Fatalf("mutate token: %v", err)
			}
			res, err := callMemCredential(t, v.f, memCredentialCall{
				tokenID: freshToken, orgID: v.tenant.orgID, agentID: v.tenant.agentID,
				keyID: "key-ok", wrapped: v.wrapped, cipher: v.cipher,
			})
			if err != nil {
				t.Fatalf("credential call: %v", err)
			}
			assertMemOutcome(t, res, "token_invalid", "")
			assertMemSealedForToken(t, v.f, freshToken, 0)
		})
	}
}

func fieldMutationArgs(tokenID string, extra any) []any {
	if extra == nil {
		return []any{tokenID}
	}
	return []any{tokenID, extra}
}

func assertCredentialInactiveDoesNotWrite(t *testing.T, f *tenancyFixture) {
	t.Helper()
	inactive := seedAgentTenant(t, f, "mem-cred-inactive")
	tok := mustMemToken(t, f, newMemTokenCall(
		inactive.orgID, inactive.agentID, "hash-cred-inactive", "ibex_pat_cred_inactive"))
	originalKeyID := "key-existing"
	originalWrapped := memWrapped(0x77)
	originalCipher := memCipher(0x88)
	seedMemSealedRow(t, f, memSealedRow{
		tokenID: tok.tokenID.String, orgID: inactive.orgID, agentID: inactive.agentID,
		keyID: originalKeyID, wrapped: originalWrapped, cipher: originalCipher,
	})
	setAgentStatus(t, f, inactive.agentID, "paused")
	res, err := callMemCredential(t, f, memCredentialCall{
		tokenID: tok.tokenID.String, orgID: inactive.orgID, agentID: inactive.agentID,
		keyID: "key-new", wrapped: memWrapped(0x99), cipher: memCipher(0xaa),
	})
	if err != nil {
		t.Fatalf("credential call: %v", err)
	}
	assertMemOutcome(t, res, "agent_inactive", "")
	assertMemSealedForOrg(t, f, inactive.orgID, 1)
	storedKeyID, storedWrapped, storedCipher := readMemSealedRow(t, f, tok.tokenID.String)
	if storedKeyID != originalKeyID {
		t.Fatalf("stored key_id = %q, want unchanged %q", storedKeyID, originalKeyID)
	}
	if !bytes.Equal(storedWrapped, originalWrapped) {
		t.Fatal("stored wrapped_dek changed after an inactive-agent upsert")
	}
	if !bytes.Equal(storedCipher, originalCipher) {
		t.Fatal("stored ciphertext changed after an inactive-agent upsert")
	}
}

// readMemSealedRow reads the stored sealed credential fields for tokenID.
func readMemSealedRow(t *testing.T, f *tenancyFixture, tokenID string) (string, []byte, []byte) {
	t.Helper()
	var keyID string
	var wrapped, cipher []byte
	if err := f.db.QueryRowContext(t.Context(), `
		SELECT key_id, wrapped_dek, ciphertext
		FROM ibex_core.agent_memory_credentials
		WHERE token_id = $1::uuid`, tokenID).Scan(&keyID, &wrapped, &cipher); err != nil {
		t.Fatalf("read sealed credential row: %v", err)
	}
	return keyID, wrapped, cipher
}

func assertCredentialOrgMissing(t *testing.T, f *tenancyFixture) {
	t.Helper()
	missingOrg := seedAgentTenant(t, f, "mem-cred-org-missing")
	tok := mustMemToken(t, f, newMemTokenCall(
		missingOrg.orgID, missingOrg.agentID, "hash-cred-org-del", "ibex_pat_cred_org_del"))
	setOrganizationDeleted(t, f, missingOrg.orgID)
	res, err := callMemCredential(t, f, memCredentialCall{
		tokenID: tok.tokenID.String, orgID: missingOrg.orgID, agentID: missingOrg.agentID,
		keyID: "key-ok", wrapped: memWrapped(0x11), cipher: memCipher(0x22),
	})
	if err != nil {
		t.Fatalf("credential call: %v", err)
	}
	assertMemOutcome(t, res, "org_missing", "")
}

func assertCredentialStaleRowCleanup(t *testing.T, f *tenancyFixture) {
	t.Helper()
	stale := seedAgentTenant(t, f, "mem-cred-stale")
	_ = seedActiveMemCredential(t, f, stale, "mem-cred-stale")
	secondToken := seedMemTokenRow(t, f, memTokenSeed{
		orgID: stale.orgID, agentID: sql.NullString{String: stale.agentID, Valid: true},
		hash: "hash-stale-second", prefix: "ibex_pat_stale_second", perms: 3,
	})
	mustMemCredential(t, f, memCredentialCall{
		tokenID: secondToken, orgID: stale.orgID, agentID: stale.agentID,
		keyID: "key-second", wrapped: memWrapped(0xbb), cipher: memCipher(0xcc),
	}, "inserted")
	assertMemSealedForOrg(t, f, stale.orgID, 1)
	assertMemSealedForToken(t, f, secondToken, 1)
	mustMemCredential(t, f, memCredentialCall{
		tokenID: secondToken, orgID: stale.orgID, agentID: stale.agentID,
		keyID: "key-second-2", wrapped: memWrapped(0xdd), cipher: memCipher(0xee),
	}, "updated")
}
