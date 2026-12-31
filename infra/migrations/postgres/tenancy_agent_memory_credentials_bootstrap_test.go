//go:build integration

package postgres

import (
	"database/sql"
	"testing"

	"github.com/google/uuid"
)

func TestAgentMemoryCredentialBootstrapLifecycle(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "mem-lifecycle")
	first := assertLifecycleFirstToken(t, f, tenant)
	tokenID := first.tokenID.String
	ctx := lifecycleContext{f: f, tenant: tenant, tokenID: tokenID}
	assertLifecycleCredential(t, ctx, lifecycleCredentialSpec{
		outcome: "inserted", keyID: "key-life-1", prefix: "ibex_pat_life_1",
		wrapped: memWrapped(0x11), cipher: memCipher(0x22), sealedRows: 1, login: "ibex_context",
	})
	assertLifecycleTokenUpdated(t, f, tenant, tokenID)
	assertLifecycleCredential(t, ctx, lifecycleCredentialSpec{
		outcome: "updated", keyID: "key-life-2", prefix: "ibex_pat_life_2",
		wrapped: memWrapped(0x33), cipher: memCipher(0x44), sealedRows: 1, login: "ibex_worker",
	})
	assertLifecycleDuplicateSwept(t, f, tenant, tokenID)
}

func assertLifecycleFirstToken(
	t *testing.T,
	f *tenancyFixture,
	tenant seededAgentTenant,
) memTokenResult {
	t.Helper()
	first := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-life-1", "ibex_pat_life_1"))
	if first.outcome != "inserted" {
		t.Fatalf("first token outcome = %q, want inserted", first.outcome)
	}
	if !first.tokenID.Valid {
		t.Fatal("first token id is not valid")
	}
	assertMemSealedForToken(t, f, first.tokenID.String, 0)
	assertMemLookupMissing(t, f, "ibex_context", tenant)
	return first
}

func assertLifecycleTokenUpdated(
	t *testing.T,
	f *tenancyFixture,
	tenant seededAgentTenant,
	tokenID string,
) {
	t.Helper()
	second := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-life-2", "ibex_pat_life_2"))
	assertMemOutcome(t, second, "updated", tokenID)
	state := readAgentTokenState(t, f, tokenID)
	assertUpdatedLifecycleTokenIdentity(t, state, tenant)
	assertUpdatedLifecycleTokenGrants(t, state)
}

func assertUpdatedLifecycleTokenIdentity(
	t *testing.T,
	state agentTokenState,
	tenant seededAgentTenant,
) {
	t.Helper()
	if state.agentID != tenant.agentID {
		t.Fatalf("token agent = %q, want %q", state.agentID, tenant.agentID)
	}
	if state.tokenType != "service_token" {
		t.Fatalf("token type = %q, want service_token", state.tokenType)
	}
	if state.name != "memory-agent-service" {
		t.Fatalf("token name = %q, want memory-agent-service", state.name)
	}
	if state.perms != 3 {
		t.Fatalf("token perms = %d, want 3", state.perms)
	}
	if state.hash != "hash-life-2" {
		t.Fatalf("token hash = %q, want hash-life-2", state.hash)
	}
	if state.prefix != "ibex_pat_life_2" {
		t.Fatalf("token prefix = %q, want ibex_pat_life_2", state.prefix)
	}
}

func assertUpdatedLifecycleTokenGrants(t *testing.T, state agentTokenState) {
	t.Helper()
	assertTokenNotRevoked(t, state, "updated token")
	if state.userID.Valid {
		t.Fatalf("updated token user_id = %q, want NULL", state.userID.String)
	}
	if state.expiresAt.Valid {
		t.Fatalf("updated token expires_at set: %+v", state.expiresAt)
	}
}

type lifecycleCredentialSpec struct {
	outcome    string
	keyID      string
	prefix     string
	wrapped    []byte
	cipher     []byte
	sealedRows int
	login      string
}

type lifecycleContext struct {
	f       *tenancyFixture
	tenant  seededAgentTenant
	tokenID string
}

func assertLifecycleCredential(
	t *testing.T,
	ctx lifecycleContext,
	spec lifecycleCredentialSpec,
) {
	t.Helper()
	cred := mustMemCredential(t, ctx.f, memCredentialCall{
		tokenID: ctx.tokenID, orgID: ctx.tenant.orgID, agentID: ctx.tenant.agentID,
		keyID: spec.keyID, wrapped: spec.wrapped, cipher: spec.cipher,
	}, spec.outcome)
	if cred.tokenID.String != ctx.tokenID {
		t.Fatalf("credential token id = %q, want %q", cred.tokenID.String, ctx.tokenID)
	}
	assertMemSealedForToken(t, ctx.f, ctx.tokenID, spec.sealedRows)
	row := mustMemLookup(t, ctx.f, spec.login, ctx.tenant)
	assertMemLookupMatches(t, row, memLookupWant{
		tokenID: ctx.tokenID, prefix: spec.prefix, keyID: spec.keyID,
		wrapped: spec.wrapped, cipher: spec.cipher,
	})
}

func assertLifecycleDuplicateSwept(
	t *testing.T,
	f *tenancyFixture,
	tenant seededAgentTenant,
	tokenID string,
) {
	t.Helper()
	// A later duplicate managed row for the same agent is revoked by an update.
	duplicate := seedMemTokenRow(t, f, memTokenSeed{
		orgID: tenant.orgID, agentID: sql.NullString{String: tenant.agentID, Valid: true},
		hash: "hash-life-dup", prefix: "ibex_pat_life_dup", perms: 3,
	})
	err := execMemCredSQL(f,
		`UPDATE ibex_core.tokens SET created_at = NOW() + interval '1 minute' WHERE id = $1::uuid`,
		duplicate)
	if err != nil {
		t.Fatalf("age duplicate token: %v", err)
	}
	third := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-life-3", "ibex_pat_life_3"))
	assertMemOutcome(t, third, "updated", tokenID)
	dupState := readAgentTokenState(t, f, duplicate)
	assertTokenRevokedReason(t, dupState, "duplicate memory-agent-service row")
}

func TestAgentMemoryCredentialBootstrapInactiveAndRevoked(t *testing.T) {
	f := newTenancyFixture(t)

	t.Run("archived agent revokes and deletes sealed row", func(t *testing.T) {
		assertBootstrapArchivedAgentRevokes(t, f)
	})
	t.Run("paused and suspended agents keep token and sealed row", func(t *testing.T) {
		assertBootstrapPausedAndSuspendedRetain(t, f)
	})
	t.Run("soft-deleted agent with no managed token", func(t *testing.T) {
		assertBootstrapDeletedAgentNoToken(t, f)
	})
	t.Run("relational agent outcomes", func(t *testing.T) {
		assertBootstrapRelationalAgentOutcomes(t, f)
	})
	t.Run("suspended org refuses token and credential", func(t *testing.T) {
		assertBootstrapSuspendedOrgRefuses(t, f)
	})
	t.Run("revoked refused deletes sealed row", func(t *testing.T) {
		assertBootstrapRevokedRefusedDeletes(t, f)
	})
	t.Run("prefix conflict", func(t *testing.T) {
		assertBootstrapPrefixConflict(t, f)
	})
}

func assertBootstrapArchivedAgentRevokes(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-inactive-agent")
	active := seedActiveMemCredential(t, f, tenant, "mem-inactive-agent")
	setAgentStatus(t, f, tenant.agentID, "archived")
	result := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-inactive-new", "ibex_pat_inactive_new"))
	assertMemOutcome(t, result, "agent_inactive", active.tokenID)
	state := readAgentTokenState(t, f, active.tokenID)
	assertTokenRevokedReason(t, state, "agent inactive at bootstrap reconcile")
	assertMemSealedForToken(t, f, active.tokenID, 0)
}

func assertBootstrapPausedAndSuspendedRetain(t *testing.T, f *tenancyFixture) {
	t.Helper()
	for _, status := range []string{"paused", "suspended"} {
		t.Run(status, func(t *testing.T) {
			slug := "mem-inactive-" + status
			tenant := seedAgentTenant(t, f, slug)
			active := seedActiveMemCredential(t, f, tenant, slug)
			setAgentStatus(t, f, tenant.agentID, status)
			result := mustMemToken(t, f, newMemTokenCall(
				tenant.orgID, tenant.agentID, "hash-"+slug, "ibex_pat_"+slug))
			assertMemOutcome(t, result, "agent_inactive", active.tokenID)
			assertTokenNotRevoked(t, readAgentTokenState(t, f, active.tokenID), status+" agent")
			assertMemSealedForToken(t, f, active.tokenID, 1)
			assertMemLookupMissing(t, f, "ibex_context", tenant)
		})
	}
}

func TestAgentMemoryCredentialPausedSweepThenReactivation(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "mem-paused-reactivate")
	active := seedActiveMemCredential(t, f, tenant, "mem-paused-reactivate")
	prefix := "ibex_pat_mem-paused-reactivate"

	setAgentStatus(t, f, tenant.agentID, "paused")

	// Bootstrap token reconcile while paused skips non-fatally and keeps rows.
	skipped := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-mem-paused-reactivate", prefix))
	assertMemOutcome(t, skipped, "agent_inactive", active.tokenID)

	// The org sweep also leaves the paused agent's managed token and sealed row.
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: tenant.orgID, revoked: 0, deleted: 0, label: "paused sweep",
	})
	assertTokenNotRevoked(t, readAgentTokenState(t, f, active.tokenID), "paused agent")
	assertMemSealedForToken(t, f, active.tokenID, 1)
	assertMemLookupMissing(t, f, "ibex_context", tenant)

	// Reactivating and rerunning bootstrap reconciles the same token and the
	// retained sealed credential resolves again.
	setAgentStatus(t, f, tenant.agentID, "active")
	reactivated := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-mem-paused-reactivate", prefix))
	assertMemOutcome(t, reactivated, "updated", active.tokenID)
	cred := mustMemCredential(t, f, memCredentialCall{
		tokenID: active.tokenID, orgID: tenant.orgID, agentID: tenant.agentID,
		keyID: active.keyID, wrapped: active.wrapped, cipher: active.cipher,
	}, "updated")
	if cred.tokenID.String != active.tokenID {
		t.Fatalf("credential token id = %q, want %q", cred.tokenID.String, active.tokenID)
	}
	row := mustMemLookup(t, f, "ibex_context", tenant)
	assertMemLookupMatches(t, row, active.want(prefix))

	// Archived and soft-deleted agents are still revoked and their sealed rows
	// deleted by the sweep.
	archived := seedAgentTenant(t, f, "mem-paused-reactivate-archived")
	archivedCred := seedActiveMemCredential(t, f, archived, "mem-paused-reactivate-archived")
	setAgentStatus(t, f, archived.agentID, "archived")
	deleted := seedAgentTenant(t, f, "mem-paused-reactivate-deleted")
	deletedCred := seedActiveMemCredential(t, f, deleted, "mem-paused-reactivate-deleted")
	softDeleteAgentRow(t, f, deleted.agentID)
	for _, gone := range []struct {
		tenant  seededAgentTenant
		tokenID string
	}{
		{archived, archivedCred.tokenID},
		{deleted, deletedCred.tokenID},
	} {
		assertMemReconcileCounts(t, f, memReconcileWant{
			orgID: gone.tenant.orgID, revoked: 1, deleted: 1, label: "archived/deleted sweep",
		})
		assertTokenRevokedReason(t, readAgentTokenState(t, f, gone.tokenID),
			"agent inactive at bootstrap reconcile")
		assertMemSealedForToken(t, f, gone.tokenID, 0)
		assertMemLookupMissing(t, f, "ibex_context", gone.tenant)
	}
}

func assertBootstrapDeletedAgentNoToken(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-inactive-none")
	softDeleteAgentRow(t, f, tenant.agentID)
	result := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-inactive-none", "ibex_pat_inactive_none"))
	assertMemOutcome(t, result, "agent_inactive", "")
}

func assertBootstrapRelationalAgentOutcomes(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-agent-shapes")
	other := seedAgentTenant(t, f, "mem-agent-foreign")
	missing := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, uuid.NewString(), "hash-missing", "ibex_pat_missing"))
	assertMemOutcome(t, missing, "agent_invalid", "")
	foreign := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, other.agentID, "hash-foreign", "ibex_pat_foreign"))
	assertMemOutcome(t, foreign, "agent_invalid", "")
	missingOrg := mustMemToken(t, f, newMemTokenCall(
		uuid.NewString(), tenant.agentID, "hash-org-missing", "ibex_pat_org_missing"))
	assertMemOutcome(t, missingOrg, "org_missing", "")
	setOrganizationDeleted(t, f, other.orgID)
	deletedOrg := mustMemToken(t, f, newMemTokenCall(
		other.orgID, other.agentID, "hash-org-deleted", "ibex_pat_org_deleted"))
	assertMemOutcome(t, deletedOrg, "org_missing", "")
}

func assertBootstrapSuspendedOrgRefuses(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-suspended-org")
	err := execMemCredSQL(f,
		`UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`,
		tenant.orgID)
	if err != nil {
		t.Fatalf("suspend organization: %v", err)
	}
	result := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-suspended-org", "ibex_pat_suspended_org"))
	assertMemOutcome(t, result, "org_missing", "")
	assertBootstrapSuspendedCredentialRefused(t, f)
}

func assertBootstrapSuspendedCredentialRefused(t *testing.T, f *tenancyFixture) {
	t.Helper()
	active := seedAgentTenant(t, f, "mem-suspended-cred")
	tok := mustMemToken(t, f, newMemTokenCall(
		active.orgID, active.agentID, "hash-suspended-cred", "ibex_pat_suspended_cred"))
	err := execMemCredSQL(f,
		`UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`,
		active.orgID)
	if err != nil {
		t.Fatalf("suspend credential organization: %v", err)
	}
	res, err := callMemCredential(t, f, memCredentialCall{
		tokenID: tok.tokenID.String, orgID: active.orgID, agentID: active.agentID,
		keyID: "key-suspended", wrapped: memWrapped(0x12), cipher: memCipher(0x34),
	})
	if err != nil {
		t.Fatalf("credential call on suspended org: %v", err)
	}
	assertMemOutcome(t, res, "org_missing", "")
	assertMemSealedForOrg(t, f, active.orgID, 0)
}

func assertBootstrapRevokedRefusedDeletes(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-revoked-refused")
	active := seedActiveMemCredential(t, f, tenant, "mem-revoked-refused")
	revokeTokenID(t, f, active.tokenID)
	refused := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-revoked-retry", "ibex_pat_revoked_retry"))
	assertMemOutcome(t, refused, "revoked_refused", active.tokenID)
	assertMemSealedForToken(t, f, active.tokenID, 0)
}

func assertBootstrapPrefixConflict(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenant := seedAgentTenant(t, f, "mem-prefix-take")
	holder := seedAgentTenant(t, f, "mem-prefix-hold")
	seedMemTokenRow(t, f, memTokenSeed{
		orgID: holder.orgID, agentID: sql.NullString{String: holder.agentID, Valid: true},
		hash: "hash-prefix-held", prefix: "ibex_pat_prefix_held",
	})
	res := mustMemToken(t, f, newMemTokenCall(
		tenant.orgID, tenant.agentID, "hash-prefix-taker", "ibex_pat_prefix_held"))
	assertMemOutcome(t, res, "prefix_conflict", "")
}
