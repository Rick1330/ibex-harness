//go:build integration

package postgres

import (
	"database/sql"
	"slices"
	"strings"
	"testing"

	"github.com/lib/pq"
)

var reconcileNonReachingRoles = []string{
	"ibex_app", "ibex_runtime", "ibex_bootstrap", "ibex_auth",
	"ibex_erasure", "ibex_evidence_relay", "ibex_usage_export",
	"ibex_service", "ibex_purge",
}

var reconcileProhibitedTargetRoles = []string{"ibex_service", "ibex_purge", "ibex_app"}

var reconcilePrivilegeTables = []string{
	"ibex_core.idempotency_ledger",
	"ibex_core.organizations",
	"ibex_core.legal_holds",
}

var reconcileTablePrivileges = []string{"SELECT", "INSERT", "UPDATE", "DELETE"}

var reconcileColumnPrivileges = []string{"SELECT", "INSERT", "UPDATE"}

var reconcileOtherExecuteRoles = []string{
	"ibex_app", "ibex_runtime", "ibex_worker", "ibex_bootstrap", "ibex_purge",
	"ibex_auth", "ibex_erasure", "ibex_evidence_relay", "ibex_usage_export",
}

var reconcileClaimResultColumns = []string{
	"id", "organization_id", "agent_id", "dedupe_key", "request_hash",
	"operation_scope", "version", "reconcile_attempts",
}

const (
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	reconcileSchemaUsageSQL = `SELECT has_schema_privilege($1::name, 'ibex_core', 'USAGE')`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	reconcileTablePrivilegeSQL = `SELECT has_table_privilege($1::name, $2, $3)`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	reconcileColumnPrivilegeSQL = `SELECT has_any_column_privilege($1::name, $2, $3)`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	reconcileReachSQL = `SELECT pg_has_role($1::name, $2::name, 'MEMBER')`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	reconcileExecuteSQL = `SELECT has_function_privilege($1::name, $2::regprocedure, 'EXECUTE')`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	reconcilePublicExecuteSQL = `
		SELECT EXISTS (
			SELECT 1
			  FROM pg_proc p,
			       aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
			 WHERE p.oid = $1::regprocedure
			   AND acl.grantee = 0
			   AND acl.privilege_type = 'EXECUTE'
		)`
)

type roleReach struct {
	from string
	to   string
}

type privilegeSurface struct {
	table      string
	privileges []string
	query      string
	level      string
}

type executeCheck struct {
	role      string
	signature string
}

type catalogProbe struct {
	query string
	args  []any
	label string
}

func TestIdempotencyReconciliationWorker_Surface(t *testing.T) {
	e := newReconcileEnv(t)

	requireReconcileRoleAttributes(e)
	requireReconcileRoleMembership(e)
	requireReconcileRolePrivileges(e)
	requireReconcileFunctionSurface(e)
	requireReconcileNonCapabilityRoleDenied(e)
}

type roleAttribute struct {
	name    string
	enabled bool
}

func requireReconcileRoleAttributes(e *reconcileEnv) {
	e.t.Helper()
	var login, super, bypass, createRole, createDB, inherit bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, `
		SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolinherit
		  FROM pg_roles WHERE rolname = $1`, idempotencyReconcileRole).
		Scan(&login, &super, &bypass, &createRole, &createDB, &inherit); err != nil {
		e.t.Fatalf("read %s role attributes: %v", idempotencyReconcileRole, err)
	}
	attributes := []roleAttribute{
		{"login", login},
		{"super", super},
		{"bypass", bypass},
		{"createrole", createRole},
		{"createdb", createDB},
		{"inherit", inherit},
	}
	for _, attr := range attributes {
		requireRoleAttributeDisabled(e, attr)
	}
}

func requireRoleAttributeDisabled(e *reconcileEnv, attr roleAttribute) {
	e.t.Helper()
	if attr.enabled {
		e.t.Fatalf("%s attribute %s = true, want false", idempotencyReconcileRole, attr.name)
	}
}

func requireReconcileRoleMembership(e *reconcileEnv) {
	e.t.Helper()
	members := readReconcileDirectMembers(e)
	if !slices.Equal(members, []string{"ibex_worker"}) {
		e.t.Fatalf("%s direct members = %v, want [ibex_worker]", idempotencyReconcileRole, members)
	}

	for _, role := range reconcileNonReachingRoles {
		requireRoleCannotReach(e, roleReach{from: role, to: idempotencyReconcileRole})
	}
	requireRoleCanReach(e, roleReach{from: "ibex_worker", to: idempotencyReconcileRole})
	for _, prohibited := range reconcileProhibitedTargetRoles {
		requireRoleCannotReach(e, roleReach{from: idempotencyReconcileRole, to: prohibited})
	}
}

func readReconcileDirectMembers(e *reconcileEnv) []string {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	rows, err := e.db.QueryContext(e.ctx, `
		SELECT member.rolname, am.set_option
		  FROM pg_auth_members am
		  JOIN pg_roles granted ON granted.oid = am.roleid
		  JOIN pg_roles member ON member.oid = am.member
		 WHERE granted.rolname = $1
		 ORDER BY member.rolname`, idempotencyReconcileRole)
	if err != nil {
		e.t.Fatalf("read %s memberships: %v", idempotencyReconcileRole, err)
	}
	defer rows.Close()
	var members []string
	for rows.Next() {
		members = append(members, scanReconcileMember(e, rows))
	}
	if err := rows.Err(); err != nil {
		e.t.Fatalf("membership rows: %v", err)
	}
	return members
}

func scanReconcileMember(e *reconcileEnv, rows *sql.Rows) string {
	e.t.Helper()
	var name string
	var setOption bool
	if err := rows.Scan(&name, &setOption); err != nil {
		e.t.Fatalf("scan membership: %v", err)
	}
	if !setOption {
		e.t.Fatalf("membership of %s in %s is not SET-enabled", name, idempotencyReconcileRole)
	}
	return name
}

func queryCatalogBool(e *reconcileEnv, probe catalogProbe) bool {
	e.t.Helper()
	var result bool
	// nosemgrep: go_sql_rule-concat-sqli -- probe.query is a static SQL literal constant; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, probe.query, probe.args...).Scan(&result); err != nil {
		e.t.Fatalf("%s: %v", probe.label, err)
	}
	return result
}

func roleCanReach(e *reconcileEnv, check roleReach) bool {
	e.t.Helper()
	return queryCatalogBool(e, catalogProbe{
		query: reconcileReachSQL,
		args:  []any{check.from, check.to},
		label: "membership check " + check.from + " -> " + check.to,
	})
}

func requireRoleCannotReach(e *reconcileEnv, check roleReach) {
	e.t.Helper()
	if roleCanReach(e, check) {
		e.t.Fatalf("%s can reach %s, want explicit denial", check.from, check.to)
	}
}

func requireRoleCanReach(e *reconcileEnv, check roleReach) {
	e.t.Helper()
	if !roleCanReach(e, check) {
		e.t.Fatalf("%s cannot reach %s", check.from, check.to)
	}
}

func requireReconcileRolePrivileges(e *reconcileEnv) {
	e.t.Helper()
	requireReconcileSchemaUsage(e)
	for _, table := range reconcilePrivilegeTables {
		requireNoPrivileges(e, privilegeSurface{
			table: table, privileges: reconcileTablePrivileges,
			query: reconcileTablePrivilegeSQL, level: "table-level",
		})
		requireNoPrivileges(e, privilegeSurface{
			table: table, privileges: reconcileColumnPrivileges,
			query: reconcileColumnPrivilegeSQL, level: "column-level",
		})
	}
}

func requireReconcileSchemaUsage(e *reconcileEnv) {
	e.t.Helper()
	usage := queryCatalogBool(e, catalogProbe{
		query: reconcileSchemaUsageSQL,
		args:  []any{idempotencyReconcileRole},
		label: "schema usage check",
	})
	if !usage {
		e.t.Fatalf("%s lacks USAGE on ibex_core", idempotencyReconcileRole)
	}
}

func requireNoPrivileges(e *reconcileEnv, surface privilegeSurface) {
	e.t.Helper()
	for _, privilege := range surface.privileges {
		label := idempotencyReconcileRole + " holds " + surface.level + " " + privilege +
			" on " + surface.table
		probe := catalogProbe{
			query: surface.query,
			args:  []any{idempotencyReconcileRole, surface.table, privilege},
			label: label,
		}
		if queryCatalogBool(e, probe) {
			e.t.Fatalf("%s, want no direct table grants", label)
		}
	}
}

func requireReconcileFunctionSurface(e *reconcileEnv) {
	e.t.Helper()
	for _, fn := range reconcileWorkerFunctions {
		e.t.Run(fn.signature, func(t *testing.T) {
			requireReconcileFunctionAttributes(e, fn)
			requireReconcileFunctionGrants(e, fn)
		})
	}
	requireReconcileClaimResultHasNoResponse(e)
}

func requireReconcileFunctionAttributes(e *reconcileEnv, fn reconcileFunctionSpec) {
	e.t.Helper()
	var owner string
	var definer bool
	var config []string
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, `
		SELECT pg_get_userbyid(p.proowner), p.prosecdef, COALESCE(p.proconfig, '{}'::text[])
		  FROM pg_proc p
		 WHERE p.oid = $1::regprocedure`, fn.signature).
		Scan(&owner, &definer, pq.Array(&config)); err != nil {
		e.t.Fatalf("read function attributes %s: %v", fn.signature, err)
	}
	if owner != "ibex_service" {
		e.t.Fatalf("%s owner = %q, want ibex_service", fn.signature, owner)
	}
	if !definer {
		e.t.Fatalf("%s is not SECURITY DEFINER", fn.signature)
	}
	if !slices.Contains(config, "search_path=ibex_core, pg_temp") {
		e.t.Fatalf("%s proconfig = %v, want search_path=ibex_core, pg_temp", fn.signature, config)
	}
}

func requireReconcileFunctionGrants(e *reconcileEnv, fn reconcileFunctionSpec) {
	e.t.Helper()
	if !roleCanExecute(e, executeCheck{role: idempotencyReconcileRole, signature: fn.signature}) {
		e.t.Fatalf("%s cannot EXECUTE %s", idempotencyReconcileRole, fn.signature)
	}
	for _, role := range reconcileOtherExecuteRoles {
		requireRoleCannotExecute(e, executeCheck{role: role, signature: fn.signature})
	}
	requireNoPublicExecute(e, fn)
}

func roleCanExecute(e *reconcileEnv, check executeCheck) bool {
	e.t.Helper()
	return queryCatalogBool(e, catalogProbe{
		query: reconcileExecuteSQL,
		args:  []any{check.role, check.signature},
		label: "execute privilege " + check.role + " on " + check.signature,
	})
}

func requireRoleCannotExecute(e *reconcileEnv, check executeCheck) {
	e.t.Helper()
	if roleCanExecute(e, check) {
		e.t.Fatalf("%s can EXECUTE %s, want only %s",
			check.role, check.signature, idempotencyReconcileRole)
	}
}

func requireNoPublicExecute(e *reconcileEnv, fn reconcileFunctionSpec) {
	e.t.Helper()
	publicExecute := queryCatalogBool(e, catalogProbe{
		query: reconcilePublicExecuteSQL,
		args:  []any{fn.signature},
		label: "PUBLIC execute privilege on " + fn.signature,
	})
	if publicExecute {
		e.t.Fatalf("PUBLIC can EXECUTE %s", fn.signature)
	}
}

func requireReconcileClaimResultHasNoResponse(e *reconcileEnv) {
	e.t.Helper()
	var result string
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, `
		SELECT pg_get_function_result($1::regprocedure)`,
		"ibex_core.idempotency_reconcile_claim(text[], integer, double precision, integer)").Scan(&result); err != nil {
		e.t.Fatalf("read claim function result: %v", err)
	}
	if strings.Contains(result, "response_payload") {
		e.t.Fatalf("claim function result %q exposes response_payload", result)
	}
	for _, column := range reconcileClaimResultColumns {
		if !strings.Contains(result, column) {
			e.t.Fatalf("claim function result %q missing %s", result, column)
		}
	}
}

func requireReconcileNonCapabilityRoleDenied(e *reconcileEnv) {
	e.t.Helper()
	const query = `SELECT * FROM ibex_core.idempotency_reconcile_claim(ARRAY['memory.create']::text[], 1, 30, 5)`
	for _, role := range []string{"ibex_app", "ibex_worker"} {
		e.t.Run(role, func(t *testing.T) {
			err := execAsFixedLoginRole(e.ctx, e.db, role, func(tx *sql.Tx) error {
				// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
				_, execErr := tx.ExecContext(e.ctx, query)
				return execErr
			})
			requireSQLState(t, err, "42501", role+" executes reconcile claim directly")
		})
	}
}
