//go:build integration

package postgres

import (
	"database/sql"
	"testing"

	"github.com/google/uuid"
)

type memSweepFixture struct {
	orgA            string
	activeToken     string
	pausedToken     string
	suspendedToken  string
	archivedToken   string
	deletedToken    string
	revokedToken    string
	nonManagedToken string
	legacyService   string
	wrongMaskToken  string
	expiredToken    string
	foreign         seededAgentTenant
	foreignToken    string
}

type memReconcileWant struct {
	orgID   any
	revoked int
	deleted int
	label   string
}

func assertMemReconcileCounts(t *testing.T, f *tenancyFixture, want memReconcileWant) {
	t.Helper()
	revoked, deleted, err := callMemReconcile(t, f, want.orgID)
	if err != nil {
		t.Fatalf("%s: reconcile: %v", want.label, err)
	}
	if revoked != want.revoked {
		t.Fatalf("%s: revoked = %d, want %d", want.label, revoked, want.revoked)
	}
	if deleted != want.deleted {
		t.Fatalf("%s: deleted = %d, want %d", want.label, deleted, want.deleted)
	}
}

func seedMemSweepFixture(t *testing.T, f *tenancyFixture) memSweepFixture {
	t.Helper()
	fx := seedMemSweepOrgTokens(t, f)
	fx.foreign, fx.foreignToken = seedMemSweepForeign(t, f)
	return fx
}

func seedMemSweepOrgTokens(t *testing.T, f *tenancyFixture) memSweepFixture {
	t.Helper()
	ctx := t.Context()
	orgA := f.seedEmptyOrg(ctx, "mem-sweep-org-a")
	ownerA := f.seedUser(ctx, orgA, "mem-sweep-owner-a", "owner")
	tenant := func(slug string) (seededAgentTenant, string) {
		agentID := f.seedAgent(ctx, orgA, slug, sql.NullString{String: ownerA, Valid: true})
		return seededAgentTenant{orgID: orgA, ownerID: ownerA, agentID: agentID}, agentID
	}

	active, _ := tenant("mem-sweep-active")
	activeToken := seedActiveMemCredential(t, f, active, "mem-sweep-active").tokenID

	paused, pausedAgent := tenant("mem-sweep-paused")
	pausedToken := seedActiveMemCredential(t, f, paused, "mem-sweep-paused").tokenID
	setAgentStatus(t, f, pausedAgent, "paused")

	suspended, suspendedAgent := tenant("mem-sweep-suspended")
	suspendedToken := seedActiveMemCredential(t, f, suspended, "mem-sweep-suspended").tokenID
	setAgentStatus(t, f, suspendedAgent, "suspended")

	archived, archivedAgent := tenant("mem-sweep-archived")
	archivedToken := seedActiveMemCredential(t, f, archived, "mem-sweep-archived").tokenID
	setAgentStatus(t, f, archivedAgent, "archived")

	deleted, deletedAgent := tenant("mem-sweep-deleted")
	deletedToken := seedActiveMemCredential(t, f, deleted, "mem-sweep-deleted").tokenID
	softDeleteAgentRow(t, f, deletedAgent)

	revoked, _ := tenant("mem-sweep-revoked")
	revokedToken := seedActiveMemCredential(t, f, revoked, "mem-sweep-revoked").tokenID
	revokeTokenID(t, f, revokedToken)

	_, nonManagedAgent := tenant("mem-sweep-nonmanaged")
	nonManagedToken := seedMemTokenRow(t, f, memTokenSeed{
		orgID: orgA, agentID: sql.NullString{String: nonManagedAgent, Valid: true},
		tokenType: "pat", name: "holder", hash: "hash-sweep-pat", prefix: "ibex_pat_sweep_pat", perms: 3,
	})
	legacyService := seedMemTokenRow(t, f, memTokenSeed{
		orgID: orgA, agentID: sql.NullString{String: nonManagedAgent, Valid: true},
		name: "memory-service", hash: "hash-sweep-legacy", prefix: "ibex_pat_sweep_legacy", perms: 3,
	})

	wrongMask, _ := tenant("mem-sweep-mask")
	wrongMaskToken := seedActiveMemCredential(t, f, wrongMask, "mem-sweep-mask").tokenID
	updateMemToken(t, f, `UPDATE ibex_core.tokens SET permissions = 7 WHERE id = $1::uuid`, wrongMaskToken)

	expired, _ := tenant("mem-sweep-expired")
	expiredToken := seedActiveMemCredential(t, f, expired, "mem-sweep-expired").tokenID
	updateMemToken(t, f, `UPDATE ibex_core.tokens SET expires_at = NOW() - interval '1 minute' WHERE id = $1::uuid`, expiredToken)

	return memSweepFixture{
		orgA: orgA, activeToken: activeToken, pausedToken: pausedToken,
		suspendedToken: suspendedToken, archivedToken: archivedToken,
		deletedToken: deletedToken, revokedToken: revokedToken,
		nonManagedToken: nonManagedToken, legacyService: legacyService,
		wrongMaskToken: wrongMaskToken, expiredToken: expiredToken,
	}
}

func seedMemSweepForeign(t *testing.T, f *tenancyFixture) (seededAgentTenant, string) {
	t.Helper()
	foreign := seedAgentTenant(t, f, "mem-sweep-foreign")
	foreignToken := seedActiveMemCredential(t, f, foreign, "mem-sweep-foreign").tokenID
	return foreign, foreignToken
}

func TestAgentMemoryCredentialReconcileSweep(t *testing.T) {
	f := newTenancyFixture(t)
	fx := seedMemSweepFixture(t, f)
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: fx.orgA, revoked: 2, deleted: 5, label: "reconcile org A",
	})
	assertMemSweepState(t, f, fx)
	// Second sweep is idempotent.
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: fx.orgA, revoked: 0, deleted: 0, label: "idempotent sweep",
	})
}

func assertMemSweepState(t *testing.T, f *tenancyFixture, fx memSweepFixture) {
	t.Helper()
	assertMemSealedForOrg(t, f, fx.orgA, 3)
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.activeToken), "active agent")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.pausedToken), "paused agent")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.suspendedToken), "suspended agent")
	assertSweptRevoked(t, f, fx.archivedToken)
	assertSweptRevoked(t, f, fx.deletedToken)
	if state := readAgentTokenState(t, f, fx.revokedToken); state.reason.String != "test" {
		t.Fatalf("already-revoked token reason changed: %+v", state)
	}
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.wrongMaskToken), "wrong-mask token")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.expiredToken), "expired token")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.nonManagedToken), "non-managed PAT")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.legacyService), "legacy token")
	assertMemSealedForOrg(t, f, fx.foreign.orgID, 1)
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.foreignToken), "foreign org token")
}

func assertSweptRevoked(t *testing.T, f *tenancyFixture, tokenID string) {
	t.Helper()
	state := readAgentTokenState(t, f, tokenID)
	assertTokenRevokedReason(t, state, "agent inactive at bootstrap reconcile")
}

type memScopeFixture struct {
	orgA          string
	activeToken   string
	pausedToken   string
	archivedToken string
	orgB          seededAgentTenant
	foreignToken  string
}

func seedMemScopeFixture(t *testing.T, f *tenancyFixture) memScopeFixture {
	t.Helper()
	ctx := t.Context()
	orgA := f.seedEmptyOrg(ctx, "mem-scope-a")
	ownerA := f.seedUser(ctx, orgA, "mem-scope-owner-a", "owner")
	activeAgent := f.seedAgent(ctx, orgA, "mem-scope-active", sql.NullString{String: ownerA, Valid: true})
	active := seededAgentTenant{orgID: orgA, ownerID: ownerA, agentID: activeAgent}
	activeToken := seedActiveMemCredential(t, f, active, "mem-scope-active").tokenID

	pausedAgent := f.seedAgent(ctx, orgA, "mem-scope-paused", sql.NullString{String: ownerA, Valid: true})
	paused := seededAgentTenant{orgID: orgA, ownerID: ownerA, agentID: pausedAgent}
	pausedToken := seedActiveMemCredential(t, f, paused, "mem-scope-paused").tokenID
	setAgentStatus(t, f, pausedAgent, "paused")

	archivedAgent := f.seedAgent(ctx, orgA, "mem-scope-archived", sql.NullString{String: ownerA, Valid: true})
	archived := seededAgentTenant{orgID: orgA, ownerID: ownerA, agentID: archivedAgent}
	archivedToken := seedActiveMemCredential(t, f, archived, "mem-scope-archived").tokenID
	setAgentStatus(t, f, archivedAgent, "archived")

	orgB := seedAgentTenant(t, f, "mem-scope-b")
	foreignToken := seedActiveMemCredential(t, f, orgB, "mem-scope-b").tokenID
	return memScopeFixture{
		orgA: orgA, activeToken: activeToken, pausedToken: pausedToken,
		archivedToken: archivedToken, orgB: orgB, foreignToken: foreignToken,
	}
}

func TestAgentMemoryCredentialReconcileScopesAndIdempotence(t *testing.T) {
	f := newTenancyFixture(t)
	fx := seedMemScopeFixture(t, f)
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: fx.orgA, revoked: 1, deleted: 1, label: "reconcile A",
	})
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.activeToken), "active token")
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.pausedToken), "paused token")
	assertMemSealedForOrg(t, f, fx.orgA, 2)
	assertMemSealedForOrg(t, f, fx.orgB.orgID, 1)
	assertTokenNotRevoked(t, readAgentTokenState(t, f, fx.foreignToken), "other org token")
	assertTokenRevokedReason(t, readAgentTokenState(t, f, fx.archivedToken), "agent inactive at bootstrap reconcile")
	// Idempotent rerun.
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: fx.orgA, revoked: 0, deleted: 0, label: "idempotent reconcile",
	})
	assertMemReconcileCounts(t, f, memReconcileWant{orgID: uuid.NewString(), label: "missing org reconcile"})
	assertMemReconcileCounts(t, f, memReconcileWant{orgID: nil, label: "null org reconcile"})
	assertMemDeletedOrgReconcile(t, f)
}

func assertMemDeletedOrgReconcile(t *testing.T, f *tenancyFixture) {
	t.Helper()
	deletedOrg := seedAgentTenant(t, f, "mem-scope-deleted-org")
	deletedToken := seedActiveMemCredential(t, f, deletedOrg, "mem-scope-deleted-org").tokenID
	setOrganizationDeleted(t, f, deletedOrg.orgID)
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: deletedOrg.orgID, revoked: 0, deleted: 1, label: "deleted org reconcile",
	})
	assertTokenNotRevoked(t, readAgentTokenState(t, f, deletedToken), "deleted org active token")
	assertMemReconcileCounts(t, f, memReconcileWant{
		orgID: deletedOrg.orgID, revoked: 0, deleted: 0, label: "deleted org rerun",
	})
}
