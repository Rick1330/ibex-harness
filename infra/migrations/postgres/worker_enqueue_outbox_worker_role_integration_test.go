//go:build integration

package postgres

import (
	"database/sql"
	"slices"
	"testing"
)

var workerEnqueueNonReachingRoles = []string{
	"ibex_app", "ibex_runtime", "ibex_bootstrap", "ibex_auth",
	"ibex_erasure", "ibex_evidence_relay", "ibex_usage_export",
	"ibex_idempotency_reconcile", "ibex_service", "ibex_purge",
}

var workerEnqueueProhibitedTargetRoles = []string{"ibex_service", "ibex_purge", "ibex_app"}

var workerEnqueuePrivilegeTables = []string{
	"ibex_core.worker_enqueue_outbox",
	"ibex_core.organizations",
	"ibex_core.legal_holds",
}

var workerEnqueueTablePrivileges = []string{"SELECT", "INSERT", "UPDATE", "DELETE"}
var workerEnqueueColumnPrivileges = []string{"SELECT", "INSERT", "UPDATE"}

const (
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	workerEnqueueSchemaUsageSQL = `SELECT has_schema_privilege($1::name, 'ibex_core', 'USAGE')`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	workerEnqueueTablePrivilegeSQL = `SELECT has_table_privilege($1::name, $2, $3)`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	workerEnqueueColumnPrivilegeSQL = `SELECT has_any_column_privilege($1::name, $2, $3)`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	workerEnqueueRoleReachSQL = `SELECT pg_has_role($1::name, $2::name, 'MEMBER')`
)

type workerEnqueueRoleAttribute struct {
	name    string
	enabled bool
}

type workerEnqueueRoleReach struct {
	from, to string
}

type workerEnqueuePrivilegeSurface struct {
	table      string
	privileges []string
	query      string
	level      string
}

func TestWorkerEnqueueOutbox_WorkerSurface(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	requireWorkerEnqueueRoleAttributes(e)
	requireWorkerEnqueueRoleMembership(e)
	requireWorkerEnqueueRolePrivileges(e)
	requireWorkerEnqueueFunctionSurface(e)
}

func (e *workerEnqueueEnv) queryBool(query string, args ...any) bool {
	e.t.Helper()
	var result bool
	// nosemgrep: go_sql_rule-concat-sqli -- query is a static SQL literal supplied by the test; args are bound with $N.
	if err := e.db.QueryRowContext(e.ctx, query, args...).Scan(&result); err != nil {
		e.t.Fatalf("catalog query failed: %v", err)
	}
	return result
}

func requireWorkerEnqueueRoleAttributes(e *workerEnqueueEnv) {
	e.t.Helper()
	var login, super, bypass, createRole, createDB, inherit bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, `
		SELECT rolcanlogin, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolinherit
		  FROM pg_roles WHERE rolname = $1`, workerEnqueueDispatchRole).
		Scan(&login, &super, &bypass, &createRole, &createDB, &inherit); err != nil {
		e.t.Fatalf("read %s role attributes: %v", workerEnqueueDispatchRole, err)
	}
	attributes := []workerEnqueueRoleAttribute{
		{name: "login", enabled: login},
		{name: "super", enabled: super},
		{name: "bypass", enabled: bypass},
		{name: "createrole", enabled: createRole},
		{name: "createdb", enabled: createDB},
		{name: "inherit", enabled: inherit},
	}
	for _, attr := range attributes {
		requireWorkerEnqueueRoleAttributeDisabled(e, attr)
	}
}

func requireWorkerEnqueueRoleAttributeDisabled(
	e *workerEnqueueEnv, attr workerEnqueueRoleAttribute,
) {
	e.t.Helper()
	if attr.enabled {
		e.t.Fatalf("%s attribute %s = true, want false", workerEnqueueDispatchRole, attr.name)
	}
}

func requireWorkerEnqueueRoleMembership(e *workerEnqueueEnv) {
	e.t.Helper()
	members := readWorkerEnqueueDirectMembers(e)
	if !slices.Equal(members, []string{"ibex_worker"}) {
		e.t.Fatalf("%s direct members = %v, want [ibex_worker]",
			workerEnqueueDispatchRole, members)
	}
	for _, role := range workerEnqueueNonReachingRoles {
		requireWorkerEnqueueRoleCannotReach(e, workerEnqueueRoleReach{
			from: role, to: workerEnqueueDispatchRole,
		})
	}
	requireWorkerEnqueueRoleCanReach(e, workerEnqueueRoleReach{
		from: "ibex_worker", to: workerEnqueueDispatchRole,
	})
	for _, prohibited := range workerEnqueueProhibitedTargetRoles {
		requireWorkerEnqueueRoleCannotReach(e, workerEnqueueRoleReach{
			from: workerEnqueueDispatchRole, to: prohibited,
		})
	}
}

func readWorkerEnqueueDirectMembers(e *workerEnqueueEnv) []string {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	rows, err := e.db.QueryContext(e.ctx, `
		SELECT member.rolname, am.set_option
		  FROM pg_auth_members am
		  JOIN pg_roles granted ON granted.oid = am.roleid
		  JOIN pg_roles member ON member.oid = am.member
		 WHERE granted.rolname = $1
		 ORDER BY member.rolname`, workerEnqueueDispatchRole)
	if err != nil {
		e.t.Fatalf("read %s memberships: %v", workerEnqueueDispatchRole, err)
	}
	defer rows.Close()
	var members []string
	for rows.Next() {
		members = append(members, scanWorkerEnqueueMember(e, rows))
	}
	if err := rows.Err(); err != nil {
		e.t.Fatalf("membership rows: %v", err)
	}
	return members
}

func scanWorkerEnqueueMember(e *workerEnqueueEnv, rows *sql.Rows) string {
	e.t.Helper()
	var name string
	var setOption bool
	if err := rows.Scan(&name, &setOption); err != nil {
		e.t.Fatalf("scan membership: %v", err)
	}
	if !setOption {
		e.t.Fatalf("membership of %s in %s is not SET-enabled", name, workerEnqueueDispatchRole)
	}
	return name
}

func workerEnqueueRoleCanReach(e *workerEnqueueEnv, check workerEnqueueRoleReach) bool {
	e.t.Helper()
	return e.queryBool(workerEnqueueRoleReachSQL, check.from, check.to)
}

func requireWorkerEnqueueRoleCannotReach(e *workerEnqueueEnv, check workerEnqueueRoleReach) {
	e.t.Helper()
	if workerEnqueueRoleCanReach(e, check) {
		e.t.Fatalf("%s can reach %s, want explicit denial", check.from, check.to)
	}
}

func requireWorkerEnqueueRoleCanReach(e *workerEnqueueEnv, check workerEnqueueRoleReach) {
	e.t.Helper()
	if !workerEnqueueRoleCanReach(e, check) {
		e.t.Fatalf("%s cannot reach %s", check.from, check.to)
	}
}

func requireWorkerEnqueueRolePrivileges(e *workerEnqueueEnv) {
	e.t.Helper()
	requireWorkerEnqueueSchemaUsage(e)
	for _, table := range workerEnqueuePrivilegeTables {
		requireWorkerEnqueueNoPrivileges(e, workerEnqueuePrivilegeSurface{
			table: table, privileges: workerEnqueueTablePrivileges,
			query: workerEnqueueTablePrivilegeSQL, level: "table-level",
		})
		requireWorkerEnqueueNoPrivileges(e, workerEnqueuePrivilegeSurface{
			table: table, privileges: workerEnqueueColumnPrivileges,
			query: workerEnqueueColumnPrivilegeSQL, level: "column-level",
		})
	}
}

func requireWorkerEnqueueSchemaUsage(e *workerEnqueueEnv) {
	e.t.Helper()
	if !e.queryBool(workerEnqueueSchemaUsageSQL, workerEnqueueDispatchRole) {
		e.t.Fatalf("%s lacks USAGE on ibex_core", workerEnqueueDispatchRole)
	}
}

func requireWorkerEnqueueNoPrivileges(
	e *workerEnqueueEnv, surface workerEnqueuePrivilegeSurface,
) {
	e.t.Helper()
	for _, privilege := range surface.privileges {
		if e.queryBool(surface.query, workerEnqueueDispatchRole, surface.table, privilege) {
			e.t.Fatalf("%s holds %s %s on %s, want no direct table grants",
				workerEnqueueDispatchRole, surface.level, privilege, surface.table)
		}
	}
}
