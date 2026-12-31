//go:build integration

package postgres

import (
	"database/sql"
	"strings"
	"testing"
)

type memLookupCase struct {
	name     string
	mutate   func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any)
	wantRows bool
}

func runMemLookupCases(t *testing.T, f *tenancyFixture, cases []memLookupCase) {
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			slug := "mem-pred-" + strings.ReplaceAll(tc.name, " ", "-")
			tenant := seedAgentTenant(t, f, slug)
			seedActiveMemCredential(t, f, tenant, slug)
			orgArg, agentArg := tc.mutate(t, f, tenant)
			_, found, err := callMemLookupAs(t, f, memLookupAsCall{
				login: "ibex_context", orgID: orgArg, agentID: agentArg,
			})
			if err != nil {
				t.Fatalf("lookup: %v", err)
			}
			if found != tc.wantRows {
				t.Fatalf("lookup found = %v, want %v", found, tc.wantRows)
			}
		})
	}
}

func tenantLookupArgs(tenant seededAgentTenant) (any, any) {
	return tenant.orgID, tenant.agentID
}

func TestAgentMemoryCredentialLookupActiveAndNullInputs(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "mem-lookup-active")
	active := seedActiveMemCredential(t, f, tenant, "mem-lookup-active")
	prefix := "ibex_pat_mem-lookup-active"

	for _, login := range []string{"ibex_context", "ibex_worker"} {
		row := mustMemLookup(t, f, login, tenant)
		assertMemLookupMatches(t, row, active.want(prefix))
	}

	for _, args := range [][2]any{
		{nil, tenant.agentID},
		{tenant.orgID, nil},
		{nil, nil},
	} {
		_, found, err := callMemLookupAs(t, f, memLookupAsCall{
			login: "ibex_context", orgID: args[0], agentID: args[1],
		})
		if err != nil {
			t.Fatalf("null lookup: %v", err)
		}
		if found {
			t.Fatal("null lookup returned a row, want zero rows")
		}
	}
}

func TestAgentMemoryCredentialLookupPredicatesAllowed(t *testing.T) {
	f := newTenancyFixture(t)
	runMemLookupCases(t, f, []memLookupCase{
		{
			name: "active",
			mutate: func(_ *testing.T, _ *tenancyFixture, tenant seededAgentTenant) (any, any) {
				return tenantLookupArgs(tenant)
			},
			wantRows: true,
		},
		{
			name: "future expiry allowed",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET expires_at = NOW() + interval '1 hour' WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
			wantRows: true,
		},
	})
}

func TestAgentMemoryCredentialLookupPredicatesScope(t *testing.T) {
	f := newTenancyFixture(t)
	runMemLookupCases(t, f, []memLookupCase{
		{
			name: "wrong agent",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				other := f.seedAgent(t.Context(), tenant.orgID, "mem-lookup-other-agent", sql.NullString{String: tenant.ownerID, Valid: true})
				return tenant.orgID, other
			},
		},
		{
			name: "wrong org",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				other := f.seedEmptyOrg(t.Context(), "mem-lookup-other-org")
				return other, tenant.agentID
			},
		},
		{
			name: "org suspended",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				if err := execMemCredSQL(f, `UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`, tenant.orgID); err != nil {
					t.Fatalf("suspend organization: %v", err)
				}
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "org deleted",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				setOrganizationDeleted(t, f, tenant.orgID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "agent paused",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				setAgentStatus(t, f, tenant.agentID, "paused")
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "agent suspended",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				setAgentStatus(t, f, tenant.agentID, "suspended")
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "agent archived",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				setAgentStatus(t, f, tenant.agentID, "archived")
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "agent deleted",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				softDeleteAgentRow(t, f, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
	})
}

func TestAgentMemoryCredentialLookupPredicatesToken(t *testing.T) {
	f := newTenancyFixture(t)
	runMemLookupCases(t, f, []memLookupCase{
		{
			name: "token revoked",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				revokeTokenID(t, f, memTokenIDForAgent(t, f, tenant.agentID))
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "token expired",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET expires_at = NOW() - interval '1 minute' WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "wrong type",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET type = 'pat' WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "wrong name",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET name = 'memory-service' WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "wrong mask",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET permissions = 7 WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "non-null user",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET user_id = $2::uuid WHERE agent_id = $1::uuid`, tenant.agentID, tenant.ownerID)
				return tenantLookupArgs(tenant)
			},
		},
		{
			name: "null agent id",
			mutate: func(t *testing.T, f *tenancyFixture, tenant seededAgentTenant) (any, any) {
				updateMemToken(t, f, `UPDATE ibex_core.tokens SET agent_id = NULL WHERE agent_id = $1::uuid`, tenant.agentID)
				return tenantLookupArgs(tenant)
			},
		},
	})
}

type memAmbiguousFixture struct {
	f      *tenancyFixture
	tx     *sql.Tx
	tenant seededAgentTenant
	active activeMemCredential
}

func TestAgentMemoryCredentialLookupAmbiguous(t *testing.T) {
	f := newTenancyFixture(t)
	tenant := seedAgentTenant(t, f, "mem-ambiguous")
	active := seedActiveMemCredential(t, f, tenant, "mem-ambiguous")
	ctx := t.Context()
	tx, err := f.db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin ambiguous tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()
	fixture := memAmbiguousFixture{f: f, tx: tx, tenant: tenant, active: active}
	secondToken := prepareAmbiguousCredential(t, fixture)
	err = lookupAmbiguousCredential(t, tx, tenant)
	f.requireGuardError(err, sqlState{code: "21000"}, "lookup_agent_memory_credential: ambiguous credential row")
	if strings.Contains(err.Error(), active.tokenID) || strings.Contains(err.Error(), secondToken) {
		t.Fatal("ambiguity error named a token id")
	}
}

func prepareAmbiguousCredential(t *testing.T, fx memAmbiguousFixture) string {
	t.Helper()
	ctx := t.Context()
	_, err := fx.tx.ExecContext(ctx,
		`ALTER TABLE ibex_core.agent_memory_credentials DROP CONSTRAINT agent_memory_credentials_org_agent_unique`)
	if err != nil {
		t.Fatalf("drop unique constraint in test tx: %v", err)
	}
	secondToken := seedMemTokenRow(t, fx.f, memTokenSeed{
		orgID: fx.tenant.orgID, agentID: sql.NullString{String: fx.tenant.agentID, Valid: true},
		hash: "hash-mem-ambiguous-2", prefix: "ibex_pat_mem-ambiguous-2", perms: 3,
	})
	_, err = fx.tx.ExecContext(ctx, `
		INSERT INTO ibex_core.agent_memory_credentials
			(token_id, org_id, agent_id, key_id, wrapped_dek, ciphertext)
		VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5::bytea, $6::bytea)`,
		secondToken, fx.tenant.orgID, fx.tenant.agentID,
		fx.active.keyID, fx.active.wrapped, fx.active.cipher)
	if err != nil {
		t.Fatalf("insert duplicate sealed row in test tx: %v", err)
	}
	if _, err := fx.tx.ExecContext(ctx, `SET LOCAL ROLE ibex_context`); err != nil {
		t.Fatalf("set role in ambiguous tx: %v", err)
	}
	return secondToken
}

func lookupAmbiguousCredential(
	t *testing.T,
	tx *sql.Tx,
	tenant seededAgentTenant,
) error {
	t.Helper()
	ctx := t.Context()
	var tokenID string
	return tx.QueryRowContext(ctx, `
		SELECT token_id::text FROM ibex_core.lookup_agent_memory_credential($1::uuid, $2::uuid)`,
		tenant.orgID, tenant.agentID).Scan(&tokenID)
}
