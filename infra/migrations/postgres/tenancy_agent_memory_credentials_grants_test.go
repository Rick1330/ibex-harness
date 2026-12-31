//go:build integration

package postgres

import (
	"database/sql"
	"testing"

	"github.com/google/uuid"
)

func TestAgentMemoryCredentialGrantsAndPurge(t *testing.T) {
	f := newTenancyFixture(t)
	assertMemCredentialTablePrivileges(t, f)
	assertMemCredentialColumnPrivileges(t, f)
	assertMemCredentialRLS(t, f)
	assertMemCredentialLookupDenied(t, f)
	assertMemCredentialPurgeScoped(t, f)
}

type tablePrivilege struct {
	login string
	priv  string
	want  bool
}

func assertMemCredentialTablePrivileges(t *testing.T, f *tenancyFixture) {
	t.Helper()
	const table = "ibex_core.agent_memory_credentials"
	privileges := []tablePrivilege{
		{"ibex_service", "SELECT", true},
		{"ibex_service", "INSERT", true},
		{"ibex_service", "UPDATE", true},
		{"ibex_service", "DELETE", true},
		{"ibex_purge", "DELETE", true},
		{"ibex_app", "SELECT", false},
		{"ibex_runtime", "SELECT", false},
		{"ibex_worker", "SELECT", false},
		{"ibex_auth", "SELECT", false},
		{"ibex_bootstrap", "SELECT", false},
		{"ibex_context", "SELECT", false},
	}
	for _, tc := range privileges {
		t.Run(tc.login+"/"+tc.priv, func(t *testing.T) {
			var allowed bool
			err := f.db.QueryRowContext(t.Context(),
				`SELECT has_table_privilege($1::name, $2::text, $3::text)`,
				tc.login, table, tc.priv).Scan(&allowed)
			if err != nil {
				t.Fatalf("has_table_privilege: %v", err)
			}
			if allowed != tc.want {
				t.Fatalf("%s has_table_privilege(%s) = %v, want %v", tc.login, tc.priv, allowed, tc.want)
			}
		})
	}
}

func assertMemCredentialColumnPrivileges(t *testing.T, f *tenancyFixture) {
	t.Helper()
	const table = "ibex_core.agent_memory_credentials"
	for _, column := range []string{"org_id", "wrapped_dek", "ciphertext", "key_id"} {
		want := column == "org_id"
		var allowed bool
		err := f.db.QueryRowContext(t.Context(),
			`SELECT has_column_privilege('ibex_purge'::name, $1::text, $2, 'SELECT')`,
			table, column).Scan(&allowed)
		if err != nil {
			t.Fatalf("has_column_privilege %s: %v", column, err)
		}
		if allowed != want {
			t.Fatalf("ibex_purge SELECT(%s) = %v, want %v", column, allowed, want)
		}
	}
}

func assertMemCredentialRLS(t *testing.T, f *tenancyFixture) {
	t.Helper()
	var rlsEnabled, rlsForced bool
	err := f.db.QueryRowContext(t.Context(), `
		SELECT c.relrowsecurity, c.relforcerowsecurity
		FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
		WHERE n.nspname = 'ibex_core' AND c.relname = 'agent_memory_credentials'`).
		Scan(&rlsEnabled, &rlsForced)
	if err != nil {
		t.Fatalf("read table RLS flags: %v", err)
	}
	if !rlsEnabled {
		t.Fatal("RLS is not enabled on agent_memory_credentials")
	}
	if !rlsForced {
		t.Fatal("RLS is not forced on agent_memory_credentials")
	}
}

func assertMemCredentialLookupDenied(t *testing.T, f *tenancyFixture) {
	t.Helper()
	ctx := t.Context()
	err := f.withRole(ctx, role("ibex_runtime"), func(tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx,
			`SELECT * FROM ibex_core.lookup_agent_memory_credential($1::uuid, $2::uuid)`,
			uuid.NewString(), uuid.NewString())
		return err
	})
	f.requireSQLSTATE(err, sqlState{code: "42501"})
}

func purgeMemCredentials(
	t *testing.T,
	f *tenancyFixture,
	orgID string,
) int64 {
	t.Helper()
	ctx := t.Context()
	var deleted int64
	err := f.withRole(ctx, role("ibex_purge").withGUC(orgID), func(tx *sql.Tx) error {
		res, err := tx.ExecContext(ctx,
			`DELETE FROM ibex_core.agent_memory_credentials WHERE org_id = $1::uuid`, orgID)
		if err != nil {
			return err
		}
		deleted, err = res.RowsAffected()
		return err
	})
	if err != nil {
		t.Fatalf("purge delete: %v", err)
	}
	return deleted
}

func assertMemCredentialPurgeScoped(t *testing.T, f *tenancyFixture) {
	t.Helper()
	tenantA := seedAgentTenant(t, f, "mem-purge-a")
	_ = seedActiveMemCredential(t, f, tenantA, "mem-purge-a")
	tenantB := seedAgentTenant(t, f, "mem-purge-b")
	activeB := seedActiveMemCredential(t, f, tenantB, "mem-purge-b")
	deleted := purgeMemCredentials(t, f, tenantA.orgID)
	if deleted != 1 {
		t.Fatalf("purge deleted %d rows, want 1", deleted)
	}
	assertMemSealedForOrg(t, f, tenantA.orgID, 0)
	assertMemSealedForOrg(t, f, tenantB.orgID, 1)
	assertMemSealedForToken(t, f, activeB.tokenID, 1)
}

func TestAgentMemoryCredentialMigrationDownUp(t *testing.T) {
	f := newTenancyFixture(t)
	t.Cleanup(func() { resetSchema(t, f.db) })
	tenant := seedAgentTenant(t, f, "mem-migration")
	tokenID := seedActiveMemCredential(t, f, tenant, "mem-migration").tokenID
	rewindTo(t, f, 103)
	if err := Down(f.dsn); err != nil {
		t.Fatalf("down 000103: %v", err)
	}
	assertMemCredentialObjects(t, f, true)
	if state := readAgentTokenState(t, f, tokenID); state.hash == "" {
		t.Fatal("down migration removed the token row")
	}
	if err := Up(f.dsn); err != nil {
		t.Fatalf("up 000103: %v", err)
	}
	assertMemCredentialObjects(t, f, false)
	if state := readAgentTokenState(t, f, tokenID); state.hash == "" {
		t.Fatal("up migration removed the token row")
	}
	// The recreated function still resolves for the surviving token row.
	wrapped, cipher := memWrapped(0x55), memCipher(0x66)
	mustMemCredential(t, f, memCredentialCall{
		tokenID: tokenID, orgID: tenant.orgID, agentID: tenant.agentID,
		keyID: "key-mem-migration", wrapped: wrapped, cipher: cipher,
	}, "inserted")
	row := mustMemLookup(t, f, "ibex_context", tenant)
	assertMemLookupMatches(t, row, memLookupWant{
		tokenID: tokenID, prefix: "ibex_pat_mem-migration", keyID: "key-mem-migration",
		wrapped: wrapped, cipher: cipher,
	})
}

func assertMemCredentialObjects(t *testing.T, f *tenancyFixture, wantAbsent bool) {
	t.Helper()
	assertMemCredentialFunctionAbsent(t, f, wantAbsent)
	assertMemCredentialTableAbsent(t, f, wantAbsent)
}

func assertMemCredentialFunctionAbsent(t *testing.T, f *tenancyFixture, wantAbsent bool) {
	t.Helper()
	assertMemObjectAbsent(t, f, memObjectCheck{
		label:      "lookup function",
		query:      `SELECT to_regprocedure('ibex_core.lookup_agent_memory_credential(uuid, uuid)') IS NOT NULL`,
		wantAbsent: wantAbsent,
	})
}

func assertMemCredentialTableAbsent(t *testing.T, f *tenancyFixture, wantAbsent bool) {
	t.Helper()
	assertMemObjectAbsent(t, f, memObjectCheck{
		label:      "sealed table",
		query:      `SELECT to_regclass('ibex_core.agent_memory_credentials') IS NOT NULL`,
		wantAbsent: wantAbsent,
	})
}
