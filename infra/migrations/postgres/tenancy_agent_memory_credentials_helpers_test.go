//go:build integration

package postgres

import (
	"bytes"
	"database/sql"
	"errors"
	"testing"
)

// memOutcomeResult is one bootstrap_upsert_agent_memory_* result row.
type memOutcomeResult struct {
	outcome string
	tokenID sql.NullString
}

type memTokenResult = memOutcomeResult
type memCredentialResult = memOutcomeResult

// memCredentialRow is one lookup_agent_memory_credential row.
type memCredentialRow struct {
	tokenID string
	prefix  string
	keyID   string
	wrapped []byte
	cipher  []byte
}

// memTokenSeed seeds one raw token row directly as the owner.
type memTokenSeed struct {
	orgID     string
	agentID   sql.NullString
	tokenType string
	name      string
	hash      string
	prefix    string
	perms     int64
	revoked   bool
	userID    sql.NullString
	expiresAt sql.NullTime
}

type memTokenCall struct {
	orgID   string
	agentID string
	hash    string
	prefix  string
	mask    any
}

func newMemTokenCall(orgID, agentID, hash, prefix string) memTokenCall {
	return memTokenCall{
		orgID: orgID, agentID: agentID, hash: hash, prefix: prefix, mask: int64(3),
	}
}

type memCredentialCall struct {
	tokenID string
	orgID   string
	agentID string
	keyID   string
	wrapped []byte
	cipher  []byte
}

type memLookupAsCall struct {
	login   string
	orgID   any
	agentID any
}

type memLookupWant struct {
	tokenID string
	prefix  string
	keyID   string
	wrapped []byte
	cipher  []byte
}

type memSealedRow struct {
	tokenID string
	orgID   string
	agentID string
	keyID   string
	wrapped []byte
	cipher  []byte
}

type activeMemCredential struct {
	tokenID string
	keyID   string
	wrapped []byte
	cipher  []byte
}

func (a activeMemCredential) want(prefix string) memLookupWant {
	return memLookupWant{
		tokenID: a.tokenID, prefix: prefix, keyID: a.keyID,
		wrapped: a.wrapped, cipher: a.cipher,
	}
}

func memWrapped(tag byte) []byte { return bytes.Repeat([]byte{tag}, 60) }
func memCipher(tag byte) []byte  { return bytes.Repeat([]byte{tag}, 48) }

func callMemBootstrapOutcome(
	t *testing.T,
	f *tenancyFixture,
	query string,
	args ...any,
) (memOutcomeResult, error) {
	t.Helper()
	var result memOutcomeResult
	err := f.asBootstrap(t.Context(), func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static test fixture SQL; every value is a bound parameter.
		return tx.QueryRowContext(t.Context(), query, args...).
			Scan(&result.outcome, &result.tokenID)
	})
	return result, err
}

func callMemToken(
	t *testing.T,
	f *tenancyFixture,
	call memTokenCall,
) (memTokenResult, error) {
	t.Helper()
	mask := call.mask
	if mask == nil {
		mask = int64(3)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static test fixture SQL; every value is a bound parameter.
	return callMemBootstrapOutcome(t, f, `
		SELECT outcome, token_id::text
		FROM ibex_core.bootstrap_upsert_agent_memory_token(
			$1::uuid, $2::uuid, $3, $4, $5::bigint)`,
		call.orgID, call.agentID, call.hash, call.prefix, mask)
}

func mustMemToken(
	t *testing.T,
	f *tenancyFixture,
	call memTokenCall,
) memTokenResult {
	t.Helper()
	result, err := callMemToken(t, f, call)
	if err != nil {
		t.Fatalf("bootstrap_upsert_agent_memory_token: %v", err)
	}
	return result
}

func callMemCredential(
	t *testing.T,
	f *tenancyFixture,
	call memCredentialCall,
) (memCredentialResult, error) {
	t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static test fixture SQL; every value is a bound parameter.
	return callMemBootstrapOutcome(t, f, `
		SELECT outcome, credential_token_id::text
		FROM ibex_core.bootstrap_upsert_agent_memory_credential(
			$1::uuid, $2::uuid, $3::uuid, $4, $5::bytea, $6::bytea)`,
		call.tokenID, call.orgID, call.agentID, call.keyID, call.wrapped, call.cipher)
}

func mustMemCredential(
	t *testing.T,
	f *tenancyFixture,
	call memCredentialCall,
	wantOutcome string,
) memCredentialResult {
	t.Helper()
	result, err := callMemCredential(t, f, call)
	if err != nil {
		t.Fatalf("bootstrap_upsert_agent_memory_credential: %v", err)
	}
	if result.outcome != wantOutcome {
		t.Fatalf("credential outcome = %q, want %q", result.outcome, wantOutcome)
	}
	return result
}

func callMemReconcile(t *testing.T, f *tenancyFixture, orgID any) (int, int, error) {
	t.Helper()
	var revoked, deleted int
	err := f.asBootstrap(t.Context(), func(tx *sql.Tx) error {
		return tx.QueryRowContext(t.Context(), `
			SELECT revoked_count, deleted_credentials
			FROM ibex_core.bootstrap_reconcile_agent_memory_credentials($1::uuid)`,
			orgID,
		).Scan(&revoked, &deleted)
	})
	return revoked, deleted, err
}

func callMemLookupAs(
	t *testing.T,
	f *tenancyFixture,
	call memLookupAsCall,
) (memCredentialRow, bool, error) {
	t.Helper()
	var row memCredentialRow
	found := false
	err := f.withRole(t.Context(), role(call.login), func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static test fixture SQL; every value is a bound parameter.
		err := tx.QueryRowContext(t.Context(), `
			SELECT token_id::text, token_prefix, key_id, wrapped_dek, ciphertext
			FROM ibex_core.lookup_agent_memory_credential($1::uuid, $2::uuid)`,
			call.orgID, call.agentID,
		).Scan(&row.tokenID, &row.prefix, &row.keyID, &row.wrapped, &row.cipher)
		if errors.Is(err, sql.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		found = true
		return nil
	})
	return row, found, err
}

func lookupForTenant(
	t *testing.T,
	f *tenancyFixture,
	login string,
	tenant seededAgentTenant,
) (memCredentialRow, bool, error) {
	t.Helper()
	return callMemLookupAs(t, f, memLookupAsCall{
		login: login, orgID: tenant.orgID, agentID: tenant.agentID,
	})
}

func mustMemLookup(t *testing.T, f *tenancyFixture, login string, tenant seededAgentTenant) memCredentialRow {
	t.Helper()
	row, found := lookupMemOrFatal(t, f, login, tenant)
	if !found {
		t.Fatalf("%s lookup found no row, want one", login)
	}
	return row
}

func assertMemLookupMissing(t *testing.T, f *tenancyFixture, login string, tenant seededAgentTenant) {
	t.Helper()
	if _, found := lookupMemOrFatal(t, f, login, tenant); found {
		t.Fatalf("%s lookup returned a row, want zero rows", login)
	}
}

func lookupMemOrFatal(t *testing.T, f *tenancyFixture, login string, tenant seededAgentTenant) (memCredentialRow, bool) {
	t.Helper()
	row, found, err := lookupForTenant(t, f, login, tenant)
	if err != nil {
		t.Fatalf("%s lookup: %v", login, err)
	}
	return row, found
}

func seedMemTokenRow(t *testing.T, f *tenancyFixture, seed memTokenSeed) string {
	t.Helper()
	if seed.tokenType == "" {
		seed.tokenType = "service_token"
	}
	if seed.name == "" {
		seed.name = "memory-agent-service"
	}
	if seed.perms == 0 {
		seed.perms = 3
	}
	var id string
	err := f.db.QueryRowContext(t.Context(), `
		INSERT INTO ibex_core.tokens
			(org_id, user_id, agent_id, type, hash, prefix, name, permissions,
			 is_revoked, revoked_at, revoke_reason, expires_at)
		VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9,
		        CASE WHEN $9 THEN NOW() ELSE NULL END,
		        CASE WHEN $9 THEN 'seeded revoked' ELSE NULL END, $10)
		RETURNING id::text`,
		seed.orgID, seed.userID, seed.agentID, seed.tokenType, seed.hash,
		seed.prefix, seed.name, seed.perms, seed.revoked, seed.expiresAt,
	).Scan(&id)
	if err != nil {
		t.Fatalf("seed token row: %v", err)
	}
	return id
}

func seedMemSealedRow(t *testing.T, f *tenancyFixture, row memSealedRow) {
	t.Helper()
	err := f.db.QueryRowContext(t.Context(), `
		INSERT INTO ibex_core.agent_memory_credentials
			(token_id, org_id, agent_id, key_id, wrapped_dek, ciphertext)
		VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5::bytea, $6::bytea)
		RETURNING token_id::text`,
		row.tokenID, row.orgID, row.agentID, row.keyID, row.wrapped, row.cipher).
		Scan(&row.tokenID)
	if err != nil {
		t.Fatalf("seed sealed credential row: %v", err)
	}
}

func seedActiveMemCredential(
	t *testing.T,
	f *tenancyFixture,
	tenant seededAgentTenant,
	slug string,
) activeMemCredential {
	t.Helper()
	result := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-"+slug, "ibex_pat_"+slug))
	tokenID := assertMemTokenInserted(t, result)
	keyID := "key-" + slug
	wrapped := memWrapped(0x11)
	cipher := memCipher(0x22)
	cred := mustMemCredential(t, f, memCredentialCall{
		tokenID: tokenID, orgID: tenant.orgID, agentID: tenant.agentID,
		keyID: keyID, wrapped: wrapped, cipher: cipher,
	}, "inserted")
	if cred.tokenID.String != tokenID {
		t.Fatalf("credential token id = %q, want %q", cred.tokenID.String, tokenID)
	}
	return activeMemCredential{
		tokenID: tokenID, keyID: keyID, wrapped: wrapped, cipher: cipher,
	}
}

func countMemSealedForOrg(t *testing.T, f *tenancyFixture, orgID string) int {
	t.Helper()
	return f.countOne(t.Context(), "count sealed credentials for org", `
		SELECT COUNT(*) FROM ibex_core.agent_memory_credentials WHERE org_id = $1::uuid`, orgID)
}

func countMemSealedForToken(t *testing.T, f *tenancyFixture, tokenID string) int {
	t.Helper()
	return f.countOne(t.Context(), "count sealed credentials for token", `
		SELECT COUNT(*) FROM ibex_core.agent_memory_credentials WHERE token_id = $1::uuid`, tokenID)
}

func assertMemSealedForOrg(t *testing.T, f *tenancyFixture, orgID string, want int) {
	t.Helper()
	if n := countMemSealedForOrg(t, f, orgID); n != want {
		t.Fatalf("sealed rows for org = %d, want %d", n, want)
	}
}

func assertMemSealedForToken(t *testing.T, f *tenancyFixture, tokenID string, want int) {
	t.Helper()
	if n := countMemSealedForToken(t, f, tokenID); n != want {
		t.Fatalf("sealed rows for token = %d, want %d", n, want)
	}
}

func assertMemLookupMatches(t *testing.T, row memCredentialRow, want memLookupWant) {
	t.Helper()
	if row.tokenID != want.tokenID {
		t.Fatalf("lookup token_id = %q, want %q", row.tokenID, want.tokenID)
	}
	if row.prefix != want.prefix {
		t.Fatalf("lookup token_prefix = %q, want %q", row.prefix, want.prefix)
	}
	if row.keyID != want.keyID {
		t.Fatalf("lookup key_id = %q, want %q", row.keyID, want.keyID)
	}
	if !bytes.Equal(row.wrapped, want.wrapped) {
		t.Fatal("lookup wrapped DEK mismatch")
	}
	if !bytes.Equal(row.cipher, want.cipher) {
		t.Fatal("lookup ciphertext mismatch")
	}
}

func assertMemTokenInserted(t *testing.T, result memTokenResult) string {
	t.Helper()
	if result.outcome != "inserted" {
		t.Fatalf("token outcome = %q, want inserted", result.outcome)
	}
	if !result.tokenID.Valid {
		t.Fatal("token id is not valid")
	}
	return result.tokenID.String
}

func assertMemOutcome(
	t *testing.T,
	result memCredentialResult,
	wantOutcome string,
	wantTokenID string,
) {
	t.Helper()
	if result.outcome != wantOutcome {
		t.Fatalf("outcome = %q, want %q", result.outcome, wantOutcome)
	}
	if wantTokenID == "" {
		if result.tokenID.Valid {
			t.Fatalf("outcome %q returned token id %q, want none", wantOutcome, result.tokenID.String)
		}
		return
	}
	if result.tokenID.String != wantTokenID {
		t.Fatalf("token id = %q, want %q", result.tokenID.String, wantTokenID)
	}
}

func assertTokenRevokedReason(t *testing.T, state agentTokenState, reason string) {
	t.Helper()
	if !state.revoked {
		t.Fatalf("token was not revoked: %+v", state)
	}
	if !state.reason.Valid {
		t.Fatalf("revoked token has no reason: %+v", state)
	}
	if state.reason.String != reason {
		t.Fatalf("revoke reason = %q, want %q", state.reason.String, reason)
	}
}

func assertTokenNotRevoked(t *testing.T, state agentTokenState, label string) {
	t.Helper()
	if state.revoked {
		t.Fatalf("%s: token was revoked: %+v", label, state)
	}
}

func memTokenIDForAgent(t *testing.T, f *tenancyFixture, agentID string) string {
	t.Helper()
	return f.queryID(t.Context(), "read managed token id", `
		SELECT id::text FROM ibex_core.tokens
		WHERE agent_id = $1::uuid AND type = 'service_token'
		  AND name = 'memory-agent-service'
		ORDER BY created_at DESC LIMIT 1`, agentID)
}

// updateMemToken runs one static fixture UPDATE with the agent id as $1 and an
// optional second bound parameter.
func updateMemToken(t *testing.T, f *tenancyFixture, query string, args ...any) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), query, args...); err != nil {
		t.Fatalf("update token fixture: %v", err)
	}
}

func execMemCredSQL(f *tenancyFixture, query string, args ...any) error {
	_, err := f.db.ExecContext(f.t.Context(), query, args...)
	return err
}

type memObjectCheck struct {
	label      string
	query      string
	wantAbsent bool
}

func assertMemObjectAbsent(t *testing.T, f *tenancyFixture, check memObjectCheck) {
	t.Helper()
	var exists bool
	if err := f.db.QueryRowContext(t.Context(), check.query).Scan(&exists); err != nil {
		t.Fatalf("check %s: %v", check.label, err)
	}
	if exists == check.wantAbsent {
		t.Fatalf("%s exists = %v, want absent = %v", check.label, exists, check.wantAbsent)
	}
}
