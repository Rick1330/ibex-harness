//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"testing"

	"github.com/lib/pq"
)

const (
	operatorAuditSignature      = "ibex_core.operator_agent_audit_append(uuid,uuid,text,uuid,text,text,boolean,text)"
	privacyAppendSignature      = "ibex_core.privacy_audit_append(uuid,uuid,text,text,text,text,text,text[],text,text,text,text,text,jsonb)"
	operatorAuditVersion   uint = 98
)

type operatorAuditFixture struct {
	db          *sql.DB
	dsn         string
	headVersion uint
	orgID       string
	userID      string
	agentID     string
}

func newOperatorAuditFixture(t *testing.T, ctx context.Context) *operatorAuditFixture {
	t.Helper()
	dsn := testDSN()
	db := openTestDB(t)
	t.Cleanup(func() { _ = db.Close() })
	resetSchema(t, db)
	if err := Up(dsn); err != nil {
		t.Fatalf("up: %v", err)
	}
	head := migrationStateAt(t, dsn)
	if head < operatorAuditVersion {
		t.Fatalf("head version = %d, want >= %d", head, operatorAuditVersion)
	}
	rollDownTo(t, dsn, operatorAuditVersion)
	requireVersion(t, dsn, operatorAuditVersion)
	f := &operatorAuditFixture{db: db, dsn: dsn, headVersion: head}
	f.seed(t, ctx)
	return f
}

func (f *operatorAuditFixture) seed(t *testing.T, ctx context.Context) {
	t.Helper()
	err := withServiceAccount(ctx, f.db, func(tx *sql.Tx) error {
		var err error
		f.orgID, err = insertOrg(ctx, tx, "Operator Audit Org", "operator-audit-org")
		if err != nil {
			return err
		}
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		if err := tx.QueryRowContext(ctx, `
			INSERT INTO ibex_core.users (org_id, email, name)
			VALUES ($1::uuid, $2, $3) RETURNING id::text`,
			f.orgID, "operator-audit@example.com", "Operator Audit User").Scan(&f.userID); err != nil {
			return err
		}
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		return tx.QueryRowContext(ctx, `
			INSERT INTO ibex_core.agents (org_id, created_by, name, slug)
			VALUES ($1::uuid, $2::uuid, $3, $4) RETURNING id::text`,
			f.orgID, f.userID, "Operator Audit Agent", "operator-audit-agent").Scan(&f.agentID)
	})
	if err != nil {
		t.Fatalf("seed: %v", err)
	}
}

func (f *operatorAuditFixture) assertDefinerAttributes(t *testing.T, ctx context.Context) {
	t.Helper()
	var owner string
	var securityDefiner bool
	var config []string
	err := f.db.QueryRowContext(ctx, `
		SELECT pg_get_userbyid(p.proowner), p.prosecdef,
		       COALESCE(p.proconfig, '{}'::text[])
		FROM pg_proc p
		WHERE p.oid = $1::regprocedure`, operatorAuditSignature).
		Scan(&owner, &securityDefiner, pq.Array(&config))
	if err != nil {
		t.Fatalf("read function definition: %v", err)
	}
	if owner != "ibex_service" {
		t.Fatalf("owner: got %q want ibex_service", owner)
	}
	if !securityDefiner {
		t.Fatal("function must be SECURITY DEFINER")
	}
	wantPath := "search_path=ibex_core, public, pg_temp"
	found := false
	for _, entry := range config {
		if entry == wantPath {
			found = true
		}
	}
	if !found {
		t.Fatalf("proconfig: got %v want entry %q", config, wantPath)
	}
}

func (f *operatorAuditFixture) assertGrants(t *testing.T, ctx context.Context) {
	t.Helper()
	var publicExecute bool
	if err := f.db.QueryRowContext(ctx, `
		SELECT EXISTS (
			SELECT 1
			FROM pg_proc p,
			     aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
			WHERE p.oid = $1::regprocedure
			  AND acl.grantee = 0
			  AND acl.privilege_type = 'EXECUTE'
		)`, operatorAuditSignature).Scan(&publicExecute); err != nil {
		t.Fatalf("PUBLIC privilege: %v", err)
	}
	if publicExecute {
		t.Fatal("PUBLIC must not execute operator_agent_audit_append")
	}
	for _, role := range capabilityRoles {
		want := role == "ibex_app"
		if !roleExists(t, f.db, role) {
			if want {
				t.Fatalf("capability role %s is missing", role)
			}
			continue
		}
		var allowed bool
		if err := f.db.QueryRowContext(ctx,
			`SELECT has_function_privilege($1, $2, 'EXECUTE')`,
			role, operatorAuditSignature).Scan(&allowed); err != nil {
			t.Fatalf("has_function_privilege(%s): %v", role, err)
		}
		if allowed != want {
			t.Fatalf("%s EXECUTE on %s = %v, want %v", role, operatorAuditSignature, allowed, want)
		}
	}
}

func (f *operatorAuditFixture) appendViaWrapper(t *testing.T, ctx context.Context, requestID string) {
	t.Helper()
	err := withOrgRoleContext(ctx, f.db, "ibex_app", f.orgID, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		_, err := tx.ExecContext(ctx, `
			SELECT * FROM ibex_core.operator_agent_audit_append(
				$1::uuid, $2::uuid, 'operator.agent.pause', $3::uuid,
				'paused', 'jti-migration-test', false, $4
			)`, f.orgID, f.userID, f.agentID, requestID)
		return err
	})
	if err != nil {
		t.Fatalf("wrapper append: %v", err)
	}
}

func (f *operatorAuditFixture) ledgerCount(t *testing.T, ctx context.Context) int {
	t.Helper()
	var count int
	err := withOrgRoleContext(ctx, f.db, "ibex_app", f.orgID, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, `
			SELECT COUNT(*) FROM ibex_core.privacy_audit_ledger
			WHERE org_id = $1::uuid`, f.orgID).Scan(&count)
	})
	if err != nil {
		t.Fatalf("count privacy audit ledger: %v", err)
	}
	return count
}

func (f *operatorAuditFixture) requireLedgerRows(
	t *testing.T, ctx context.Context, want int, phase string,
) {
	t.Helper()
	if got := f.ledgerCount(t, ctx); got != want {
		t.Fatalf("ledger rows %s = %d, want %d", phase, got, want)
	}
}

type functionCheck struct {
	signature string
	want      bool
	phase     string
}

func (f *operatorAuditFixture) requireFunction(
	t *testing.T, ctx context.Context, check functionCheck,
) {
	t.Helper()
	var exists bool
	if err := f.db.QueryRowContext(ctx,
		`SELECT to_regprocedure($1) IS NOT NULL`, check.signature).Scan(&exists); err != nil {
		t.Fatalf("to_regprocedure %s after %s: %v", check.signature, check.phase, err)
	}
	if exists != check.want {
		t.Fatalf("function %s exists after %s = %v, want %v", check.signature, check.phase, exists, check.want)
	}
}

func requireFreshVersion(t *testing.T, dsn string, want uint) {
	t.Helper()
	version, dirty, err := Version(dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty {
		t.Fatalf("dirty at version %d", version)
	}
	if version != want {
		t.Fatalf("version = %d, want %d", version, want)
	}
}

func TestOperatorAgentAudit_DefinitionAndGrants(t *testing.T) {
	ctx := t.Context()
	f := newOperatorAuditFixture(t, ctx)
	f.assertDefinerAttributes(t, ctx)
	f.assertGrants(t, ctx)
}

func TestOperatorAgentAudit_DownPreservesLedgerAndUpRestores(t *testing.T) {
	ctx := t.Context()
	f := newOperatorAuditFixture(t, ctx)
	f.appendViaWrapper(t, ctx, "req-before-down")
	f.requireLedgerRows(t, ctx, 1, "after append")
	requireFreshVersion(t, f.dsn, operatorAuditVersion)

	if err := Down(f.dsn); err != nil {
		t.Fatalf("down: %v", err)
	}
	requireFreshVersion(t, f.dsn, operatorAuditVersion-1)
	f.requireFunction(t, ctx, functionCheck{signature: operatorAuditSignature, want: false, phase: "down"})
	f.requireFunction(t, ctx, functionCheck{signature: privacyAppendSignature, want: true, phase: "down"})
	f.requireLedgerRows(t, ctx, 1, "after down")

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up: %v", err)
	}
	requireFreshVersion(t, f.dsn, f.headVersion)
	f.requireFunction(t, ctx, functionCheck{signature: operatorAuditSignature, want: true, phase: "re-up"})
	f.assertDefinerAttributes(t, ctx)
	f.assertGrants(t, ctx)

	f.appendViaWrapper(t, ctx, "req-after-reup")
	f.requireLedgerRows(t, ctx, 2, "after re-up append")
}
