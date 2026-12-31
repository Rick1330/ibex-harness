//go:build integration

package postgres

import (
	"database/sql"
	"strings"
	"testing"
)

const workerEnqueueFunctionCountSQL = `
	SELECT count(*) FROM pg_proc p
	JOIN pg_namespace n ON n.oid = p.pronamespace
	WHERE n.nspname = 'ibex_core'
	  AND p.proname IN (
	    'worker_enqueue_outbox_claim_pending',
	    'worker_enqueue_outbox_begin_delivery',
	    'worker_enqueue_outbox_ack_delivered',
	    'worker_enqueue_outbox_mark_failure',
	    'worker_enqueue_outbox_prune_poison',
	    'worker_enqueue_outbox_requeue',
	    'worker_enqueue_outbox_lookup'
	  )`

func TestWorkerEnqueueOutbox_MigrationDownRefusesWhileRowsExist(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	registerWorkerEnqueueRestore(t, e)
	orgID, agentID := workerEnqueueSeedOrg(e, "down-refusal")
	workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "down-guard",
	})
	rewindToVersion(t, e.dsn, workerEnqueueOutboxVersion)
	requireWorkerEnqueueDownRefused(t, Down(e.dsn))
}

func TestWorkerEnqueueOutbox_EmptyDownRemovesObjects(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	registerWorkerEnqueueRestore(t, e)
	rewindToVersion(t, e.dsn, workerEnqueueOutboxVersion)
	if err := Down(e.dsn); err != nil {
		t.Fatalf("Down() on empty outbox: %v", err)
	}
	requireWorkerEnqueueObjectsRemoved(t, e.db)
	requireWorkerEnqueueRoleRemoved(t, e.db)
	if err := Up(e.dsn); err != nil {
		t.Fatalf("up after empty 000102 down: %v", err)
	}
	requireWorkerEnqueueObjectsRestored(t, e)
}

func TestWorkerEnqueueOutbox_DownRetainsRoleWithExternalDependency(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	t.Cleanup(func() {
		dropWorkerEnqueueExternalDependency(e)
		resetSchema(t, e.db)
		if err := Up(e.dsn); err != nil {
			t.Errorf("restore migrated schema: %v", err)
		}
	})
	createWorkerEnqueueExternalDependency(t, e)
	rewindToVersion(t, e.dsn, workerEnqueueOutboxVersion)
	if err := Down(e.dsn); err != nil {
		t.Fatalf("Down() with external role dependency: %v", err)
	}
	requireWorkerEnqueueObjectsRemoved(t, e.db)
	requireWorkerEnqueueRoleRetained(t, e.db)
	requireWorkerEnqueueDispatchPrivilegesRevoked(t, e)
	if err := Up(e.dsn); err != nil {
		t.Fatalf("up after retained-role 000102 down: %v", err)
	}
	requireWorkerEnqueueObjectsRestored(t, e)
	requireWorkerEnqueueDispatchPrivilegesRestored(t, e)
}

func createWorkerEnqueueExternalDependency(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	for _, statement := range []string{
		`CREATE SCHEMA worker_enqueue_shared`,
		`CREATE TABLE worker_enqueue_shared.dispatch_marker (id integer)`,
		`GRANT SELECT ON worker_enqueue_shared.dispatch_marker TO ibex_enqueue_dispatch`,
	} {
		// nosemgrep: go_sql_rule-concat-sqli -- static literal statements; no concatenation or formatting.
		if _, err := e.db.ExecContext(e.ctx, statement); err != nil {
			t.Fatalf("create external dependency: %v", err)
		}
	}
}

func dropWorkerEnqueueExternalDependency(e *workerEnqueueEnv) {
	// nosemgrep: go_sql_rule-concat-sqli -- static literal statement; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx,
		`DROP SCHEMA IF EXISTS worker_enqueue_shared CASCADE`); err != nil {
		e.t.Errorf("drop external dependency: %v", err)
	}
}

func requireWorkerEnqueueRoleRemoved(t *testing.T, db *sql.DB) {
	t.Helper()
	assertQueryZero(t, db,
		`SELECT count(*) FROM pg_roles WHERE rolname = 'ibex_enqueue_dispatch'`,
		"enqueue-dispatch role count")
}

func requireWorkerEnqueueRoleRetained(t *testing.T, db *sql.DB) {
	t.Helper()
	if !roleExists(t, db, workerEnqueueDispatchRole) {
		t.Fatal("ibex_enqueue_dispatch role was dropped despite an external dependency")
	}
}

func requireWorkerEnqueueDispatchPrivilegesRevoked(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	if e.queryBool(workerEnqueueSchemaUsageSQL, workerEnqueueDispatchRole) {
		t.Fatalf("%s still holds USAGE on ibex_core after down", workerEnqueueDispatchRole)
	}
}

func requireWorkerEnqueueDispatchPrivilegesRestored(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	if !e.queryBool(workerEnqueueSchemaUsageSQL, workerEnqueueDispatchRole) {
		t.Fatalf("%s lacks USAGE on ibex_core after re-up", workerEnqueueDispatchRole)
	}
	for _, fn := range workerEnqueueDispatchFunctions {
		if !e.canExecute(workerEnqueueExecuteCheck{
			role: workerEnqueueDispatchRole, signature: fn.signature,
		}) {
			t.Fatalf("%s cannot EXECUTE %s after re-up", workerEnqueueDispatchRole, fn.signature)
		}
	}
	if !e.canExecute(workerEnqueueExecuteCheck{
		role: "ibex_app", signature: workerEnqueueLookupFunction.signature,
	}) {
		t.Fatalf("ibex_app cannot EXECUTE %s after re-up", workerEnqueueLookupFunction.signature)
	}
}

func registerWorkerEnqueueRestore(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	t.Cleanup(func() {
		resetSchema(t, e.db)
		if err := Up(e.dsn); err != nil {
			t.Errorf("restore migrated schema: %v", err)
		}
	})
}

func requireWorkerEnqueueDownRefused(t *testing.T, err error) {
	t.Helper()
	if err == nil {
		t.Fatal("Down() succeeded, want refusing destructive 000102 rollback")
	}
	if !strings.Contains(err.Error(), "refusing destructive 000102 rollback") {
		t.Fatalf("Down() error = %v, want refusing destructive 000102 rollback", err)
	}
}

func requireWorkerEnqueueObjectsRemoved(t *testing.T, db *sql.DB) {
	t.Helper()
	assertQueryZero(t, db,
		`SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
		 WHERE n.nspname = 'ibex_core' AND c.relname = 'worker_enqueue_outbox'`,
		"outbox table count")
	assertQueryZero(t, db, workerEnqueueFunctionCountSQL, "outbox function count")
	assertQueryZero(t, db, `
		SELECT count(*) FROM pg_policies
		WHERE schemaname = 'ibex_core' AND tablename = 'worker_enqueue_outbox'`,
		"outbox policy count")
}

func requireWorkerEnqueueObjectsRestored(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	assertCoreTableExists(t, e.ctx, e.db, "worker_enqueue_outbox")
	requireWorkerEnqueueFunctionCount(t, e, 7)
	if !roleExists(t, e.db, workerEnqueueDispatchRole) {
		t.Fatal("ibex_enqueue_dispatch role was not re-created by 000102 up")
	}
}

func requireWorkerEnqueueFunctionCount(t *testing.T, e *workerEnqueueEnv, want int) {
	t.Helper()
	var functions int
	if err := e.db.QueryRowContext(e.ctx, workerEnqueueFunctionCountSQL).Scan(&functions); err != nil {
		t.Fatalf("count re-created functions: %v", err)
	}
	if functions != want {
		t.Fatalf("re-created function count = %d, want %d", functions, want)
	}
}
