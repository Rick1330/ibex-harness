//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/google/uuid"
)

const agentServiceTokenMask = permissions.MemoryRead | permissions.MemoryWrite

type agentTokenCall struct {
	orgID   string
	agentID string
	hash    string
	prefix  string
}

type agentTokenResult struct {
	outcome string
	tokenID sql.NullString
}

type agentTokenState struct {
	agentID   string
	userID    sql.NullString
	tokenType string
	name      string
	hash      string
	prefix    string
	perms     int64
	revoked   bool
	reason    sql.NullString
	expiresAt sql.NullTime
}

type seededAgentTenant struct {
	orgID   string
	ownerID string
	agentID string
}

type agentManagedSeed struct {
	agentID string
	hash    string
	prefix  string
	age     time.Duration
	revoked bool
}

func seedAgentTenant(t *testing.T, f *tenancyFixture, slug string) seededAgentTenant {
	t.Helper()
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, slug+"-org")
	ownerID := f.seedUser(ctx, orgID, slug+"-owner", "owner")
	agentID := f.seedAgent(ctx, orgID, slug+"-agent", sql.NullString{String: ownerID, Valid: true})
	return seededAgentTenant{orgID: orgID, ownerID: ownerID, agentID: agentID}
}

func callAgentServiceToken(
	t *testing.T,
	f *tenancyFixture,
	call agentTokenCall,
	mask any,
) (agentTokenResult, error) {
	t.Helper()
	var result agentTokenResult
	err := f.asBootstrap(t.Context(), func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- static test fixture SQL; every value is a bound parameter.
		return tx.QueryRowContext(t.Context(), `
			SELECT outcome, token_id::text
			FROM ibex_core.bootstrap_upsert_agent_service_token(
				$1::uuid, $2::uuid, $3, $4, $5::bigint)`,
			call.orgID, call.agentID, call.hash, call.prefix, mask,
		).Scan(&result.outcome, &result.tokenID)
	})
	return result, err
}

func mustCallAgentServiceToken(
	t *testing.T,
	f *tenancyFixture,
	call agentTokenCall,
) agentTokenResult {
	t.Helper()
	result, err := callAgentServiceToken(t, f, call, agentServiceTokenMask)
	if err != nil {
		t.Fatalf("bootstrap_upsert_agent_service_token: %v", err)
	}
	return result
}

func readAgentTokenState(t *testing.T, f *tenancyFixture, tokenID string) agentTokenState {
	t.Helper()
	var state agentTokenState
	if err := f.db.QueryRowContext(t.Context(), `
		SELECT agent_id::text, user_id::text, type, name, hash, prefix, permissions,
		       is_revoked, revoke_reason, expires_at
		FROM ibex_core.tokens WHERE id = $1::uuid`, tokenID).
		Scan(&state.agentID, &state.userID, &state.tokenType, &state.name,
			&state.hash, &state.prefix, &state.perms, &state.revoked,
			&state.reason, &state.expiresAt); err != nil {
		t.Fatalf("read agent token row: %v", err)
	}
	return state
}

func seedExtraAgentToken(t *testing.T, f *tenancyFixture, spec agentTokenCall) string {
	t.Helper()
	var id string
	if err := f.db.QueryRowContext(t.Context(), `
		INSERT INTO ibex_core.tokens
			(id, org_id, user_id, agent_id, type, hash, prefix, name,
			 permissions, is_revoked, expires_at)
		VALUES (gen_random_uuid(), $1::uuid, NULL, $2::uuid, 'service_token',
		        $3, $4, 'memory-agent-service', $5, false, NULL)
		RETURNING id::text`,
		spec.orgID, spec.agentID, spec.hash, spec.prefix, agentServiceTokenMask).Scan(&id); err != nil {
		t.Fatalf("seed extra agent token: %v", err)
	}
	return id
}

func seedLegacyMemoryServiceRow(t *testing.T, f *tenancyFixture, spec agentTokenCall) string {
	t.Helper()
	id := seedExtraAgentToken(t, f, spec)
	if _, err := f.db.ExecContext(t.Context(),
		`UPDATE ibex_core.tokens SET name = 'memory-service' WHERE id = $1::uuid`, id); err != nil {
		t.Fatalf("rename legacy fixture: %v", err)
	}
	return id
}

type archiveAgentSeed struct {
	orgID   string
	ownerID string
	slug    string
}

func seedArchivedAgent(t *testing.T, f *tenancyFixture, seed archiveAgentSeed) string {
	t.Helper()
	agentID := f.seedAgent(t.Context(), seed.orgID, seed.slug,
		sql.NullString{String: seed.ownerID, Valid: true})
	setAgentStatus(t, f, agentID, "archived")
	return agentID
}

func seedAgentManagedToken(
	t *testing.T,
	f *tenancyFixture,
	orgID string,
	seed agentManagedSeed,
) string {
	t.Helper()
	var id string
	err := f.db.QueryRowContext(t.Context(), `
		INSERT INTO ibex_core.tokens
			(id, org_id, user_id, agent_id, type, hash, prefix, name,
			 permissions, is_revoked, revoked_at, revoke_reason, created_at, expires_at)
		VALUES (gen_random_uuid(), $1::uuid, NULL, $2::uuid, 'service_token',
		        $3, $4, 'memory-agent-service', $5, $6,
		        CASE WHEN $6 THEN NOW() ELSE NULL END,
		        CASE WHEN $6 THEN 'seeded revoked' ELSE NULL END,
		        $7, NULL)
		RETURNING id::text`,
		orgID, seed.agentID, seed.hash, seed.prefix, agentServiceTokenMask,
		seed.revoked, time.Now().Add(-seed.age)).Scan(&id)
	if err != nil {
		t.Fatalf("seed managed agent token: %v", err)
	}
	return id
}

func setAgentStatus(t *testing.T, f *tenancyFixture, agentID, status string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), `
		UPDATE ibex_core.agents SET status = $1 WHERE id = $2::uuid`,
		status, agentID); err != nil {
		t.Fatalf("set agent status %s: %v", status, err)
	}
}

func softDeleteAgentRow(t *testing.T, f *tenancyFixture, agentID string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), `
		UPDATE ibex_core.agents SET deleted_at = NOW() WHERE id = $1::uuid`, agentID); err != nil {
		t.Fatalf("soft-delete agent: %v", err)
	}
}

func countAgentServiceRows(t *testing.T, f *tenancyFixture, orgID string) int {
	t.Helper()
	return f.countOne(t.Context(), "agent service token rows", `
		SELECT count(*) FROM ibex_core.tokens
		WHERE org_id = $1::uuid AND name = 'memory-agent-service'`, orgID)
}

func assertAgentServiceRowCount(t *testing.T, f *tenancyFixture, orgID string, want int) {
	t.Helper()
	if got := countAgentServiceRows(t, f, orgID); got != want {
		t.Fatalf("managed rows = %d, want %d", got, want)
	}
}

func assertOutcomeID(t *testing.T, result agentTokenResult, wantOutcome, wantID string) {
	t.Helper()
	if result.outcome != wantOutcome {
		t.Fatalf("outcome = %q, want %q", result.outcome, wantOutcome)
	}
	if result.tokenID.String != wantID {
		t.Fatalf("token id = %q, want %q", result.tokenID.String, wantID)
	}
}

func assertOutcomeNoID(t *testing.T, result agentTokenResult, wantOutcome string) {
	t.Helper()
	if result.outcome != wantOutcome {
		t.Fatalf("outcome = %q, want %q", result.outcome, wantOutcome)
	}
	if result.tokenID.Valid {
		t.Fatalf("token id = %q, want NULL", result.tokenID.String)
	}
}

func assertActiveRowState(
	t *testing.T,
	state agentTokenState,
	wantHash, wantPrefix string,
) {
	t.Helper()
	if state.revoked {
		t.Fatalf("row is revoked: %+v", state)
	}
	if state.hash != wantHash {
		t.Fatalf("row hash = %q, want %q", state.hash, wantHash)
	}
	if state.prefix != wantPrefix {
		t.Fatalf("row prefix = %q, want %q", state.prefix, wantPrefix)
	}
}

func assertRevokedRowPreserved(t *testing.T, before, after agentTokenState) {
	t.Helper()
	if !after.revoked {
		t.Fatalf("row is not revoked: %+v", after)
	}
	if after.hash != before.hash {
		t.Fatalf("revoked row hash changed: before=%q after=%q", before.hash, after.hash)
	}
	if after.prefix != before.prefix {
		t.Fatalf("revoked row prefix changed: before=%q after=%q", before.prefix, after.prefix)
	}
	if after.reason != before.reason {
		t.Fatalf("revoked row reason changed: before=%+v after=%+v", before.reason, after.reason)
	}
}

func assertRowUnchanged(t *testing.T, before, after agentTokenState) {
	t.Helper()
	if after.hash != before.hash {
		t.Fatalf("row hash changed: before=%q after=%q", before.hash, after.hash)
	}
	if after.prefix != before.prefix {
		t.Fatalf("row prefix changed: before=%q after=%q", before.prefix, after.prefix)
	}
	if after.revoked != before.revoked {
		t.Fatalf("row revoked changed: before=%v after=%v", before.revoked, after.revoked)
	}
}

func assertInsertedRowFields(
	t *testing.T,
	state agentTokenState,
	want seededAgentTenant,
) {
	t.Helper()
	if state.agentID != want.agentID {
		t.Fatalf("row agent = %s, want %s", state.agentID, want.agentID)
	}
	if state.userID.Valid {
		t.Fatalf("row user_id = %s, want NULL", state.userID.String)
	}
	if state.name != "memory-agent-service" {
		t.Fatalf("row name = %q", state.name)
	}
	if state.perms != agentServiceTokenMask {
		t.Fatalf("row permissions = %d, want %d", state.perms, agentServiceTokenMask)
	}
	assertActiveRowState(t, state, "hash-a1", "ibex_pat_a1")
	if state.revoked {
		t.Fatal("inserted row must be active")
	}
}

func TestTenancyBootstrapAgentServiceTokenInsertAndUpdate(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "insert-update")
	inserted := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-a1", prefix: "ibex_pat_a1",
	})
	if !inserted.tokenID.Valid {
		t.Fatalf("insert result = %+v", inserted)
	}
	assertOutcomeID(t, inserted, "inserted", inserted.tokenID.String)
	state := readAgentTokenState(t, f, inserted.tokenID.String)
	assertInsertedRowFields(t, state, tenant)

	updated := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-a2", prefix: "ibex_pat_a2",
	})
	assertOutcomeID(t, updated, "updated", inserted.tokenID.String)
	updatedState := readAgentTokenState(t, f, updated.tokenID.String)
	assertActiveRowState(t, updatedState, "hash-a2", "ibex_pat_a2")
}

func TestTenancyBootstrapAgentServiceTokenRevokedRefused(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "revoked-outcome")
	inserted := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-b1", prefix: "ibex_pat_b1",
	})
	if !inserted.tokenID.Valid {
		t.Fatalf("setup insert = %+v", inserted)
	}
	revokeTokenID(t, f, inserted.tokenID.String)
	before := readAgentTokenState(t, f, inserted.tokenID.String)
	refused := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-b3", prefix: "ibex_pat_b3",
	})
	assertOutcomeID(t, refused, "revoked_refused", inserted.tokenID.String)
	assertRevokedRowPreserved(t, before, readAgentTokenState(t, f, inserted.tokenID.String))
}

func revokeTokenID(t *testing.T, f *tenancyFixture, id string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), `
		UPDATE ibex_core.tokens
		SET is_revoked = true, revoked_at = NOW(), revoke_reason = 'test'
		WHERE id = $1::uuid`, id); err != nil {
		t.Fatalf("revoke token: %v", err)
	}
}

func TestTenancyBootstrapAgentServiceTokenMissingOrg(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "missing-org")
	missing := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: uuid.NewString(), agentID: tenant.agentID, hash: "h", prefix: "p-missing",
	})
	assertOutcomeNoID(t, missing, "org_missing")
}

func TestTenancyBootstrapAgentServiceTokenArchivedAgent(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "archived-outcome")
	archived := seedArchivedAgent(t, f, archiveAgentSeed{
		orgID: tenant.orgID, ownerID: tenant.ownerID, slug: "archived-agent",
	})
	invalid := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: archived, hash: "h", prefix: "p-archived",
	})
	assertOutcomeNoID(t, invalid, "agent_invalid")
}

func TestTenancyBootstrapAgentServiceTokenInputGuards(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "input-guards")
	_, err := callAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "h", prefix: "p-mask",
	}, 7)
	f.requireGuardError(err, sqlState{code: "23514"}, "memory-agent-service grant")
	_, err = callAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "", prefix: "p-empty-hash",
	}, agentServiceTokenMask)
	f.requireGuardError(err, sqlState{code: "22023"}, "hash and prefix must be non-empty")
}

func TestTenancyBootstrapAgentServiceTokenDuplicateSweep(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "duplicate-sweep")
	target := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-a1", prefix: "ibex_pat_a1",
	})
	duplicate := seedExtraAgentToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-dup", prefix: "ibex_pat_dup",
	})
	legacy := seedLegacyMemoryServiceRow(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-legacy", prefix: "ibex_pat_legacy",
	})
	agentC := f.seedAgent(t.Context(), tenant.orgID, "agent-c",
		sql.NullString{String: tenant.ownerID, Valid: true})
	agentCResult := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: agentC, hash: "hash-c", prefix: "ibex_pat_c",
	})
	if !agentCResult.tokenID.Valid {
		t.Fatalf("agent c insert = %+v", agentCResult)
	}
	swept := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-a5", prefix: "ibex_pat_a5",
	})
	assertOutcomeID(t, swept, "updated", target.tokenID.String)

	dupState := readAgentTokenState(t, f, duplicate)
	assertDuplicateSwept(t, dupState)
	assertLegacyRowUntouched(t, readAgentTokenState(t, f, legacy))
	assertOtherAgentUntouched(t, readAgentTokenState(t, f, agentCResult.tokenID.String))
}

func assertDuplicateSwept(t *testing.T, state agentTokenState) {
	t.Helper()
	if !state.revoked {
		t.Fatalf("duplicate row not revoked: %+v", state)
	}
	if !state.reason.Valid {
		t.Fatalf("duplicate row reason missing: %+v", state)
	}
	if !strings.Contains(state.reason.String, "duplicate memory-agent-service row") {
		t.Fatalf("duplicate row reason = %q", state.reason.String)
	}
}

func assertLegacyRowUntouched(t *testing.T, state agentTokenState) {
	t.Helper()
	if state.revoked {
		t.Fatalf("legacy memory-service row revoked: %+v", state)
	}
	if state.hash != "hash-legacy" {
		t.Fatalf("legacy memory-service hash = %q", state.hash)
	}
}

func assertOtherAgentUntouched(t *testing.T, state agentTokenState) {
	t.Helper()
	if state.revoked {
		t.Fatalf("another agent's row revoked: %+v", state)
	}
	if state.hash != "hash-c" {
		t.Fatalf("another agent's hash = %q", state.hash)
	}
}

func TestTenancyBootstrapAgentServiceTokenRejectsNonActiveAgents(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "non-active")
	paused := f.seedAgent(t.Context(), tenant.orgID, "paused-agent",
		sql.NullString{String: tenant.ownerID, Valid: true})
	setAgentStatus(t, f, paused, "paused")
	softDeleted := f.seedAgent(t.Context(), tenant.orgID, "soft-deleted-agent",
		sql.NullString{String: tenant.ownerID, Valid: true})
	softDeleteAgentRow(t, f, softDeleted)
	otherOrg := f.seedEmptyOrg(t.Context(), "non-active-other-org")
	otherOwner := f.seedUser(t.Context(), otherOrg, "non-active-other-owner", "owner")
	foreign := f.seedAgent(t.Context(), otherOrg, "foreign-agent",
		sql.NullString{String: otherOwner, Valid: true})

	assertAgentInvalidToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: paused, hash: "h-paused", prefix: "p-paused",
	})
	assertAgentInvalidToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: softDeleted, hash: "h-soft", prefix: "p-soft",
	})
	assertAgentInvalidToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: foreign, hash: "h-foreign", prefix: "p-foreign",
	})
	assertAgentServiceRowCount(t, f, tenant.orgID, 0)
}

func assertAgentInvalidToken(
	t *testing.T,
	f *tenancyFixture,
	call agentTokenCall,
) {
	t.Helper()
	assertOutcomeNoID(t, mustCallAgentServiceToken(t, f, call), "agent_invalid")
}

func TestTenancyBootstrapAgentServiceTokenRejectsSoftDeletedOrganization(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "deleted-org")
	deletedOrg := f.seedEmptyOrg(t.Context(), "deleted-org-target")
	setOrganizationDeleted(t, f, deletedOrg)
	result := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: deletedOrg, agentID: tenant.agentID, hash: "h-del-org", prefix: "p-del-org",
	})
	assertOutcomeNoID(t, result, "org_missing")
	assertAgentServiceRowCount(t, f, deletedOrg, 0)
}

func setOrganizationDeleted(t *testing.T, f *tenancyFixture, orgID string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(),
		`UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`, orgID); err != nil {
		t.Fatalf("soft-delete organization: %v", err)
	}
}

func TestTenancyBootstrapAgentServiceTokenPrefixConflicts(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	tenant := seedAgentTenant(t, f, "prefix-conflict")
	agentB := f.seedAgent(ctx, tenant.orgID, "prefix-agent-b",
		sql.NullString{String: tenant.ownerID, Valid: true})
	otherOrg := f.seedEmptyOrg(ctx, "prefix-conflict-other")
	f.seedTokenFor(ctx, otherOrg, tokenSeed{prefix: "ibex_pat_cross_org", hash: "hash-cross-org"})

	assertPrefixConflict(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "h-cross", prefix: "ibex_pat_cross_org",
	})
	seedLegacyMemoryServiceRow(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID,
		hash: "hash-legacy-conflict", prefix: "ibex_pat_legacy_conflict",
	})
	assertPrefixConflict(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: agentB, hash: "h-legacy", prefix: "ibex_pat_legacy_conflict",
	})

	target := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "h-target", prefix: "ibex_pat_target",
	})
	if target.outcome != "inserted" {
		t.Fatalf("target insert = %+v", target)
	}
	assertPrefixConflict(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: agentB, hash: "h-managed", prefix: "ibex_pat_target",
	})
	before := readAgentTokenState(t, f, target.tokenID.String)
	assertPrefixConflict(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID,
		hash: "h-updated", prefix: "ibex_pat_legacy_conflict",
	})
	assertRowUnchanged(t, before, readAgentTokenState(t, f, target.tokenID.String))
}

func assertPrefixConflict(t *testing.T, f *tenancyFixture, call agentTokenCall) {
	t.Helper()
	result := mustCallAgentServiceToken(t, f, call)
	assertOutcomeNoID(t, result, "prefix_conflict")
}

func TestTenancyBootstrapAgentServiceTokenSelectsActiveManagedRow(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "active-row")
	olderRevoked := seedAgentManagedToken(t, f, tenant.orgID, agentManagedSeed{
		agentID: tenant.agentID, hash: "hash-old-revoked",
		prefix: "prefix-old-revoked", age: 2 * time.Hour, revoked: true,
	})
	newerActive := seedAgentManagedToken(t, f, tenant.orgID, agentManagedSeed{
		agentID: tenant.agentID, hash: "hash-new-active",
		prefix: "prefix-new-active", age: time.Hour,
	})
	revokedBefore := readAgentTokenState(t, f, olderRevoked)
	updated := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-latest", prefix: "prefix-latest",
	})
	assertOutcomeID(t, updated, "updated", newerActive)
	assertActiveRowState(t, readAgentTokenState(t, f, newerActive), "hash-latest", "prefix-latest")
	assertRevokedRowPreserved(t, revokedBefore, readAgentTokenState(t, f, olderRevoked))
}

func TestTenancyBootstrapAgentServiceTokenSelectsActiveManagedRowAllRevoked(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "all-revoked")
	onlyRevoked := seedAgentManagedToken(t, f, tenant.orgID, agentManagedSeed{
		agentID: tenant.agentID, hash: "hash-only-revoked",
		prefix: "prefix-only-revoked", age: time.Hour, revoked: true,
	})
	before := readAgentTokenState(t, f, onlyRevoked)
	refused := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-retry", prefix: "prefix-retry",
	})
	assertOutcomeID(t, refused, "revoked_refused", onlyRevoked)
	assertRevokedRowPreserved(t, before, readAgentTokenState(t, f, onlyRevoked))
}

func TestTenancyBootstrapAgentServiceTokenUpdateResetsFields(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "reset-fields")
	inserted := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-before", prefix: "prefix-before",
	})
	if inserted.outcome != "inserted" {
		t.Fatalf("insert = %+v", inserted)
	}
	tamperTokenFields(t, f, tenant, inserted.tokenID.String)
	updated := mustCallAgentServiceToken(t, f, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID, hash: "hash-after", prefix: "prefix-after",
	})
	assertOutcomeID(t, updated, "updated", inserted.tokenID.String)
	assertResetRowState(t, readAgentTokenState(t, f, inserted.tokenID.String), tenant)
}

func tamperTokenFields(t *testing.T, f *tenancyFixture, tenant seededAgentTenant, tokenID string) {
	t.Helper()
	if _, err := f.db.ExecContext(t.Context(), `
		UPDATE ibex_core.tokens
		SET user_id = $1::uuid, expires_at = NOW() + interval '1 day', permissions = 7
		WHERE id = $2::uuid`, tenant.ownerID, tokenID); err != nil {
		t.Fatalf("tamper row fields: %v", err)
	}
}

func assertResetRowState(t *testing.T, state agentTokenState, tenant seededAgentTenant) {
	t.Helper()
	if state.userID.Valid {
		t.Fatalf("user_id = %q, want NULL", state.userID.String)
	}
	if state.expiresAt.Valid {
		t.Fatalf("expires_at = %v, want NULL", state.expiresAt.Time)
	}
	if state.perms != agentServiceTokenMask {
		t.Fatalf("permissions = %d, want %d", state.perms, agentServiceTokenMask)
	}
	if state.agentID != tenant.agentID {
		t.Fatalf("agent_id = %s, want %s", state.agentID, tenant.agentID)
	}
	if state.tokenType != "service_token" {
		t.Fatalf("type = %q", state.tokenType)
	}
	if state.name != "memory-agent-service" {
		t.Fatalf("name = %q", state.name)
	}
	assertActiveRowState(t, state, "hash-after", "prefix-after")
}

func TestTenancyBootstrapAgentServiceTokenMigrationDownUp(t *testing.T) {
	f := newTenancyFixture(t)
	t.Cleanup(func() { resetSchema(t, f.db) })
	survivorID := seedSurvivorToken(t, f)
	assertLatestMigrationVersion(t, f)
	// Head moves as later migrations land; rewind to 88 so this exercises
	// 000088's down/up regardless of what sits above it.
	rewindTo(t, f, 88)
	runMigrationDownCheck(t, f, survivorID)
	runMigrationUpCheck(t, f, survivorID)
}

func seedSurvivorToken(t *testing.T, f *tenancyFixture) string {
	t.Helper()
	orgID := f.seedEmptyOrg(t.Context(), "migration-survivor-org")
	return f.seedTokenFor(t.Context(), orgID, tokenSeed{
		prefix: "ibex_pat_survivor", hash: "hash-survivor",
	})
}

func assertLatestMigrationVersion(t *testing.T, f *tenancyFixture) {
	t.Helper()
	version, dirty, err := Version(f.dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty {
		t.Fatal("migration state is dirty")
	}
	want := maxEmbeddedMigrationVersion(t)
	if version != want {
		t.Fatalf("version = %d, want %d", version, want)
	}
}

func runMigrationDownCheck(t *testing.T, f *tenancyFixture, survivorID string) {
	t.Helper()
	if err := Down(f.dsn); err != nil {
		t.Fatalf("down 000088: %v", err)
	}
	assertAgentTokenFunctionExists(t, f, false)
	assertSurvivorToken(t, f, survivorID)
}

func runMigrationUpCheck(t *testing.T, f *tenancyFixture, survivorID string) {
	t.Helper()
	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up 000088: %v", err)
	}
	assertAgentTokenFunctionExists(t, f, true)
	assertSurvivorToken(t, f, survivorID)
}

func assertSurvivorToken(t *testing.T, f *tenancyFixture, tokenID string) {
	t.Helper()
	var hash, prefix string
	if err := f.db.QueryRowContext(t.Context(), `
		SELECT hash, prefix FROM ibex_core.tokens WHERE id = $1::uuid`, tokenID).
		Scan(&hash, &prefix); err != nil {
		t.Fatalf("survivor token lookup: %v", err)
	}
	if hash != "hash-survivor" {
		t.Fatalf("survivor token hash = %q", hash)
	}
	if prefix != "ibex_pat_survivor" {
		t.Fatalf("survivor token prefix = %q", prefix)
	}
}

func assertAgentTokenFunctionExists(t *testing.T, f *tenancyFixture, want bool) {
	t.Helper()
	var exists bool
	if err := f.db.QueryRowContext(t.Context(), `
		SELECT to_regprocedure(
			'ibex_core.bootstrap_upsert_agent_service_token(uuid, uuid, text, text, bigint)'
		) IS NOT NULL`).Scan(&exists); err != nil {
		t.Fatalf("check function existence: %v", err)
	}
	if exists != want {
		t.Fatalf("function exists = %v, want %v", exists, want)
	}
}

type definerCallResult struct {
	outcome string
	tokenID sql.NullString
	err     error
}

func queryAgentServiceTokenInTx(ctx context.Context, tx *sql.Tx, call agentTokenCall) definerCallResult {
	var result definerCallResult
	result.err = tx.QueryRowContext(ctx, `
		SELECT outcome, token_id::text
		FROM ibex_core.bootstrap_upsert_agent_service_token(
			$1::uuid, $2::uuid, $3, $4, $5::bigint)`,
		call.orgID, call.agentID, call.hash, call.prefix, agentServiceTokenMask,
	).Scan(&result.outcome, &result.tokenID)
	return result
}

func runAgentServiceTokenAsync(
	ctx context.Context,
	db *sql.DB,
	call agentTokenCall,
) <-chan definerCallResult {
	done := make(chan definerCallResult, 1)
	go func() {
		done <- runAgentServiceTokenSync(ctx, db, call)
	}()
	return done
}

func runAgentServiceTokenSync(
	ctx context.Context,
	db *sql.DB,
	call agentTokenCall,
) definerCallResult {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return definerCallResult{err: err}
	}
	defer func() { _ = tx.Rollback() }()
	if err := setRole(ctx, tx, "ibex_bootstrap"); err != nil {
		return definerCallResult{err: err}
	}
	result := queryAgentServiceTokenInTx(ctx, tx, call)
	if result.err == nil {
		result.err = tx.Commit()
	}
	return result
}

func isBackendBlocked(t *testing.T, db *sql.DB, holderPID int) bool {
	t.Helper()
	var blocked int
	if err := db.QueryRowContext(t.Context(), `
		SELECT count(*) FROM pg_locks
		WHERE NOT granted AND $1::int = ANY(pg_blocking_pids(pid))`, holderPID).
		Scan(&blocked); err != nil {
		t.Fatalf("read pg_locks: %v", err)
	}
	return blocked > 0
}

func waitForBlockedBackend(t *testing.T, db *sql.DB, holderPID int) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	waitForBlockedUntil(t, db, holderPID, deadline)
}

func waitForBlockedUntil(t *testing.T, db *sql.DB, holderPID int, deadline time.Time) {
	t.Helper()
	if isBackendBlocked(t, db, holderPID) {
		return
	}
	if time.Now().After(deadline) {
		t.Fatal("concurrent statement never blocked on the held row lock")
	}
	time.Sleep(20 * time.Millisecond)
	waitForBlockedUntil(t, db, holderPID, deadline)
}

func archiveAgentAndRevokeTokens(ctx context.Context, db *sql.DB, orgID, agentID string) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if err := updateAgentArchivedTx(ctx, tx, orgID, agentID); err != nil {
		return err
	}
	if err := revokeAgentTokensTx(ctx, tx, orgID, agentID); err != nil {
		return err
	}
	return tx.Commit()
}

func updateAgentArchivedTx(ctx context.Context, tx *sql.Tx, orgID, agentID string) error {
	_, err := tx.ExecContext(ctx, `
		UPDATE ibex_core.agents SET status = 'archived'
		WHERE id = $1::uuid AND org_id = $2::uuid`, agentID, orgID)
	return err
}

func revokeAgentTokensTx(ctx context.Context, tx *sql.Tx, orgID, agentID string) error {
	_, err := tx.ExecContext(ctx, `
		UPDATE ibex_core.tokens
		SET is_revoked = true, revoked_at = NOW(), revoke_reason = 'agent archived'
		WHERE org_id = $1::uuid AND agent_id = $2::uuid
		  AND type = 'service_token' AND name = 'memory-agent-service'
		  AND NOT is_revoked`, orgID, agentID)
	return err
}

func beginArchiveUpdate(
	t *testing.T,
	f *tenancyFixture,
	orgID, agentID string,
) (*sql.Tx, int) {
	t.Helper()
	tx, err := f.db.BeginTx(t.Context(), nil)
	if err != nil {
		t.Fatalf("begin archive tx: %v", err)
	}
	if err := updateAgentArchivedTx(t.Context(), tx, orgID, agentID); err != nil {
		_ = tx.Rollback()
		t.Fatalf("archive update: %v", err)
	}
	pid, err := backendPID(t, tx)
	if err != nil {
		_ = tx.Rollback()
		t.Fatalf("archive pid: %v", err)
	}
	return tx, pid
}

func backendPID(t *testing.T, tx *sql.Tx) (int, error) {
	t.Helper()
	var pid int
	err := tx.QueryRowContext(t.Context(), `SELECT pg_backend_pid()`).Scan(&pid)
	return pid, err
}

func beginBootstrapDefinerTx(
	t *testing.T,
	f *tenancyFixture,
	ctx context.Context,
) *sql.Tx {
	t.Helper()
	tx, err := f.db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin definer tx: %v", err)
	}
	if err := setRole(ctx, tx, "ibex_bootstrap"); err != nil {
		_ = tx.Rollback()
		t.Fatalf("set bootstrap role: %v", err)
	}
	return tx
}

func assertDefinerInserted(t *testing.T, result definerCallResult) {
	t.Helper()
	if result.err != nil {
		t.Fatalf("definer insert error: %v", result.err)
	}
	if result.outcome != "inserted" {
		t.Fatalf("definer insert outcome = %q", result.outcome)
	}
	if !result.tokenID.Valid {
		t.Fatal("definer insert returned NULL token id")
	}
}

func assertDefinerOutcome(t *testing.T, result definerCallResult, want string) {
	t.Helper()
	if result.err != nil {
		t.Fatalf("definer error: %v", result.err)
	}
	if result.outcome != want {
		t.Fatalf("definer outcome = %q, want %q", result.outcome, want)
	}
	if result.tokenID.Valid {
		t.Fatalf("definer token id = %q, want NULL", result.tokenID.String)
	}
}

func TestTenancyBootstrapAgentServiceTokenWaitsForAgentArchive(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "agent-race-archive")
	archiveTx, archivePID := beginArchiveUpdate(t, f, tenant.orgID, tenant.agentID)
	callCtx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancel()
	done := runAgentServiceTokenAsync(callCtx, f.db, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID,
		hash: "hash-race-archive", prefix: "prefix-race-archive",
	})
	waitForBlockedBackend(t, f.db, archivePID)
	if err := archiveTx.Commit(); err != nil {
		t.Fatalf("commit archive: %v", err)
	}
	assertDefinerOutcome(t, <-done, "agent_invalid")
	assertAgentServiceRowCount(t, f, tenant.orgID, 0)
}

func TestTenancyBootstrapAgentServiceTokenShareLockBlocksArchive(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "agent-race-share")
	lockCtx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	lockTx := beginBootstrapDefinerTx(t, f, lockCtx)
	inserted := queryAgentServiceTokenInTx(lockCtx, lockTx, agentTokenCall{
		orgID: tenant.orgID, agentID: tenant.agentID,
		hash: "hash-race-share", prefix: "prefix-race-share",
	})
	assertDefinerInserted(t, inserted)
	holderPID, err := backendPID(t, lockTx)
	if err != nil {
		_ = lockTx.Rollback()
		t.Fatalf("definer pid: %v", err)
	}
	archiveCtx, cancelArchive := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancelArchive()
	archiveDone := make(chan error, 1)
	go func() {
		archiveDone <- archiveAgentAndRevokeTokens(archiveCtx, f.db, tenant.orgID, tenant.agentID)
	}()
	waitForBlockedBackend(t, f.db, holderPID)
	if err := lockTx.Commit(); err != nil {
		t.Fatalf("commit definer tx: %v", err)
	}
	waitForArchiveDone(t, archiveDone)
	assertManagedTokenRevokedAndAgentArchived(t, f, inserted.tokenID.String, tenant.agentID)
	assertAgentServiceRowCount(t, f, tenant.orgID, 1)
}

func waitForArchiveDone(t *testing.T, done <-chan error) {
	t.Helper()
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("archive after definer commit: %v", err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("archive did not proceed after the definer transaction committed")
	}
}

func assertManagedTokenRevokedAndAgentArchived(
	t *testing.T,
	f *tenancyFixture,
	tokenID, agentID string,
) {
	t.Helper()
	state := readAgentTokenState(t, f, tokenID)
	if !state.revoked {
		t.Fatalf("managed token for archived agent is still active: %+v", state)
	}
	var status string
	if err := f.db.QueryRowContext(t.Context(),
		`SELECT status FROM ibex_core.agents WHERE id = $1::uuid`, agentID).Scan(&status); err != nil {
		t.Fatalf("read agent status: %v", err)
	}
	if status != "archived" {
		t.Fatalf("agent status = %q, want archived", status)
	}
}
