//go:build integration

package postgres

import (
	"database/sql"
	"testing"

	"github.com/google/uuid"
)

func TestWorkerEnqueueOutbox_OrgPurgeAndInactiveCleanup(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgA, agentA := workerEnqueueSeedOrg(e, "purge-a")
	orgB, agentB := workerEnqueueSeedOrg(e, "purge-b")
	tenantA := workerEnqueueTenant{orgID: orgA, agentID: agentA}
	tenantB := workerEnqueueTenant{orgID: orgB, agentID: agentB}
	seedWorkerEnqueuePurgeRows(e, tenantA, tenantB)
	requireWorkerEnqueueOwnOrgPurge(t, e, tenantA, tenantB.orgID)
	requireWorkerEnqueueCrossOrgPurgeDenied(t, e, tenantA, tenantB.orgID)
	requireWorkerEnqueueInactiveCleanup(t, e, tenantB.orgID)
}

func seedWorkerEnqueuePurgeRows(
	e *workerEnqueueEnv, tenantA, tenantB workerEnqueueTenant,
) {
	for i := 0; i < 2; i++ {
		workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: tenantA.orgID, agentID: tenantA.agentID,
			dedupeKey: "purge-a-" + uuid.NewString(),
		})
		workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: tenantB.orgID, agentID: tenantB.agentID,
			dedupeKey: "purge-b-" + uuid.NewString(),
		})
	}
}

func workerEnqueuePurgeDelete(
	e *workerEnqueueEnv, roleOrgID, targetOrgID string,
) (int64, error) {
	var affected int64
	err := withOrgRoleContext(e.ctx, e.db, "ibex_purge", roleOrgID, func(tx *sql.Tx) error {
		result, err := tx.ExecContext(e.ctx, `
			DELETE FROM ibex_core.worker_enqueue_outbox
			 WHERE org_id = CAST($1 AS uuid)`, targetOrgID)
		if err != nil {
			return err
		}
		affected, err = result.RowsAffected()
		return err
	})
	return affected, err
}

func requireWorkerEnqueueOwnOrgPurge(
	t *testing.T, e *workerEnqueueEnv, tenant workerEnqueueTenant, otherOrgID string,
) {
	t.Helper()
	affected, err := workerEnqueuePurgeDelete(e, tenant.orgID, tenant.orgID)
	if err != nil {
		t.Fatalf("purge org A outbox rows: %v", err)
	}
	if affected != 2 {
		t.Fatalf("org A purge deleted %d rows, want 2", affected)
	}
	if got := workerEnqueueCountOrgRows(e, tenant.orgID); got != 0 {
		t.Fatalf("org A outbox rows after purge = %d, want 0", got)
	}
	if got := workerEnqueueCountOrgRows(e, otherOrgID); got != 2 {
		t.Fatalf("org B outbox rows after org A purge = %d, want 2", got)
	}
}

func requireWorkerEnqueueCrossOrgPurgeDenied(
	t *testing.T, e *workerEnqueueEnv, tenant workerEnqueueTenant, otherOrgID string,
) {
	t.Helper()
	// A purge scoped to org A cannot delete org B's rows even when it names them.
	affected, err := workerEnqueuePurgeDelete(e, tenant.orgID, otherOrgID)
	if err != nil {
		t.Fatalf("purge cross-tenant delete: %v", err)
	}
	if affected != 0 {
		t.Fatalf("cross-tenant purge deleted %d rows, want 0", affected)
	}
	if got := workerEnqueueCountOrgRows(e, otherOrgID); got != 2 {
		t.Fatalf("org B rows after cross-tenant delete = %d, want 2", got)
	}
}

func requireWorkerEnqueueInactiveCleanup(t *testing.T, e *workerEnqueueEnv, otherOrgID string) {
	t.Helper()
	requireWorkerEnqueueInactiveOrgCleaned(t, e)
	if got := workerEnqueueCountOrgRows(e, otherOrgID); got != 2 {
		t.Fatalf("org B rows after inactive cleanup = %d, want 2", got)
	}
	// A wholly missing org deletes nothing and returns FALSE.
	if e.callBool(workerEnqueueBeginDeliverySQL, uuid.NewString(), uuid.NewString(), 1) {
		t.Fatal("begin_delivery missing org returned true")
	}
}

func requireWorkerEnqueueInactiveOrgCleaned(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	for _, state := range workerEnqueueOrgStates {
		orgID, agentID := workerEnqueueSeedOrg(e, "purge-"+state.name)
		state.mark(e, orgID)
		workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: orgID, agentID: agentID, dedupeKey: state.name + "-row",
		})
		if e.callBool(workerEnqueueBeginDeliverySQL, uuid.NewString(), orgID, 1) {
			t.Fatalf("begin_delivery %s org returned true", state.name)
		}
		if got := workerEnqueueCountOrgRows(e, orgID); got != 0 {
			t.Fatalf("%s-org outbox rows = %d, want 0 after begin_delivery", state.name, got)
		}
	}
}

func workerEnqueueCountOrgRows(e *workerEnqueueEnv, orgID string) int {
	e.t.Helper()
	var count int
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx, `
		SELECT count(*) FROM ibex_core.worker_enqueue_outbox WHERE org_id = $1::uuid`,
		orgID).Scan(&count); err != nil {
		e.t.Fatalf("count outbox rows for org %s: %v", orgID, err)
	}
	return count
}
