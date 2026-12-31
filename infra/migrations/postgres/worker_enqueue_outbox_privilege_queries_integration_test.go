//go:build integration

package postgres

import (
	"testing"
)

const workerEnqueueOutboxTableName = "ibex_core.worker_enqueue_outbox"

type workerEnqueueTablePrivilegeCase struct {
	role      string
	privilege string
	want      bool
}

type workerEnqueueColumnPrivilegeCase struct {
	role      string
	column    string
	privilege string
	want      bool
}

func workerEnqueueTablePrivilegeCases() []workerEnqueueTablePrivilegeCase {
	return []workerEnqueueTablePrivilegeCase{
		{role: "ibex_app", privilege: "INSERT", want: true},
		{role: "ibex_app", privilege: "SELECT", want: false},
		{role: "ibex_app", privilege: "UPDATE", want: false},
		{role: "ibex_app", privilege: "DELETE", want: false},
		{role: "ibex_service", privilege: "INSERT", want: true},
		{role: "ibex_service", privilege: "SELECT", want: true},
		{role: "ibex_service", privilege: "UPDATE", want: true},
		{role: "ibex_service", privilege: "DELETE", want: true},
		{role: "ibex_purge", privilege: "INSERT", want: false},
		{role: "ibex_purge", privilege: "SELECT", want: false},
		{role: "ibex_purge", privilege: "UPDATE", want: false},
		{role: "ibex_purge", privilege: "DELETE", want: true},
		{role: "ibex_worker", privilege: "INSERT", want: false},
		{role: "ibex_worker", privilege: "SELECT", want: false},
		{role: "ibex_worker", privilege: "UPDATE", want: false},
		{role: "ibex_worker", privilege: "DELETE", want: false},
		{role: "ibex_enqueue_dispatch", privilege: "INSERT", want: false},
		{role: "ibex_enqueue_dispatch", privilege: "SELECT", want: false},
		{role: "ibex_enqueue_dispatch", privilege: "UPDATE", want: false},
		{role: "ibex_enqueue_dispatch", privilege: "DELETE", want: false},
	}
}

func requireWorkerEnqueueTablePrivileges(t *testing.T, fx workerEnqueueDB) {
	t.Helper()
	for _, check := range workerEnqueueTablePrivilegeCases() {
		got := workerEnqueueTablePrivilege(t, fx, check)
		if got != check.want {
			t.Fatalf("%s %s on outbox = %v, want %v",
				check.role, check.privilege, got, check.want)
		}
	}
}

func workerEnqueueTablePrivilege(
	t *testing.T, fx workerEnqueueDB, check workerEnqueueTablePrivilegeCase,
) bool {
	t.Helper()
	var allowed bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	if err := fx.db.QueryRowContext(fx.ctx,
		`SELECT has_table_privilege($1::name, $2, $3)`,
		check.role, workerEnqueueOutboxTableName, check.privilege).Scan(&allowed); err != nil {
		t.Fatalf("table privilege %s %s: %v", check.role, check.privilege, err)
	}
	return allowed
}

func workerEnqueueColumnPrivilegeCases() []workerEnqueueColumnPrivilegeCase {
	return []workerEnqueueColumnPrivilegeCase{
		{role: "ibex_purge", column: "org_id", privilege: "SELECT", want: true},
		{role: "ibex_purge", column: "agent_id", privilege: "SELECT", want: false},
		{role: "ibex_enqueue_dispatch", column: "org_id", privilege: "SELECT", want: false},
	}
}

func requireWorkerEnqueueColumnPrivileges(t *testing.T, fx workerEnqueueDB) {
	t.Helper()
	for _, check := range workerEnqueueColumnPrivilegeCases() {
		got := workerEnqueueColumnPrivilege(t, fx, check)
		if got != check.want {
			t.Fatalf("column privilege %s %s %s = %v, want %v",
				check.role, check.column, check.privilege, got, check.want)
		}
	}
}

func workerEnqueueColumnPrivilege(
	t *testing.T, fx workerEnqueueDB, check workerEnqueueColumnPrivilegeCase,
) bool {
	t.Helper()
	var allowed bool
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	if err := fx.db.QueryRowContext(fx.ctx, `
		SELECT has_column_privilege($1::name, $2, $3, $4)`,
		check.role, workerEnqueueOutboxTableName, check.column, check.privilege).Scan(&allowed); err != nil {
		t.Fatalf("column privilege %s %s %s: %v", check.role, check.column, check.privilege, err)
	}
	return allowed
}
