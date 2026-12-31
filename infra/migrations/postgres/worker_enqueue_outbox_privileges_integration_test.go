//go:build integration

package postgres

import (
	"database/sql"
	"fmt"
	"testing"

	"github.com/google/uuid"
)

const workerEnqueueAppInsertSQL = `
	INSERT INTO ibex_core.worker_enqueue_outbox (
		task_id, org_id, agent_id, session_id, dedupe_key, request_hash, payload
	) VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, '{}'::jsonb)`

type workerEnqueueAppInsert struct {
	taskID, orgID, agentID, sessionID, dedupeKey string
}

func TestWorkerEnqueueOutbox_PrivilegesAndRLSInsert(t *testing.T) {
	ctx, db := setupBillingDB(t)
	fx := workerEnqueueDB{ctx: ctx, db: db}
	orgA, orgB := seedTwoOrgsWithAgents(t, ctx, db)
	agentA := lookupAgentID(t, ctx, agentLookup{db: db, orgID: orgA, slug: "agent-a"})
	requireWorkerEnqueueTablePrivileges(t, fx)
	requireWorkerEnqueueColumnPrivileges(t, fx)
	tenant := workerEnqueueDBTenant{
		fx:     fx,
		tenant: workerEnqueueTenant{orgID: orgA, agentID: agentA},
	}
	requireWorkerEnqueueAppInsertSurface(t, tenant, orgB)
}

func newWorkerEnqueueAppInsert(orgID, agentID, dedupeKey string) workerEnqueueAppInsert {
	return workerEnqueueAppInsert{
		taskID:    uuid.NewString(),
		orgID:     orgID,
		agentID:   agentID,
		sessionID: uuid.NewString(),
		dedupeKey: dedupeKey,
	}
}

func workerEnqueueAppInsertWithGUC(
	fx workerEnqueueDB, gucOrgID string, row workerEnqueueAppInsert,
) error {
	return withOrgRoleContext(fx.ctx, fx.db, "ibex_app", gucOrgID, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- workerEnqueueAppInsertSQL is a static literal with $N bind parameters.
		_, err := tx.ExecContext(fx.ctx, workerEnqueueAppInsertSQL,
			row.taskID, row.orgID, row.agentID, row.sessionID,
			row.dedupeKey, workerEnqueueRequestHash)
		return err
	})
}

func workerEnqueueAppInsertWithoutGUC(fx workerEnqueueDB, row workerEnqueueAppInsert) error {
	tx, err := fx.db.BeginTx(fx.ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
	if _, err := tx.ExecContext(fx.ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		return fmt.Errorf("set role ibex_app: %w", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- workerEnqueueAppInsertSQL is a static literal with $N bind parameters.
	_, err = tx.ExecContext(fx.ctx, workerEnqueueAppInsertSQL,
		row.taskID, row.orgID, row.agentID, row.sessionID,
		row.dedupeKey, workerEnqueueRequestHash)
	return err
}

func workerEnqueueSelectCount(fx workerEnqueueDB, role, orgID string) error {
	return withOrgRoleContext(fx.ctx, fx.db, role, orgID, func(tx *sql.Tx) error {
		var count int
		return tx.QueryRowContext(fx.ctx,
			`SELECT count(*) FROM ibex_core.worker_enqueue_outbox`).Scan(&count)
	})
}

func requireWorkerEnqueueAppInsertSurface(
	t *testing.T, tenant workerEnqueueDBTenant, otherOrgID string,
) {
	t.Helper()
	requireWorkerEnqueueAppOwnInsert(t, tenant)
	requireWorkerEnqueueAppCrossTenantDenied(t, tenant, otherOrgID)
	requireWorkerEnqueueAppNoGUCDenied(t, tenant)
	requireWorkerEnqueueRoleSelectDenied(t, tenant)
}

func requireWorkerEnqueueAppOwnInsert(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	row := newWorkerEnqueueAppInsert(
		tenant.tenant.orgID, tenant.tenant.agentID, "app-insert")
	if err := workerEnqueueAppInsertWithGUC(tenant.fx, tenant.tenant.orgID, row); err != nil {
		t.Fatalf("ibex_app own-tenant insert: %v", err)
	}
}

func requireWorkerEnqueueAppCrossTenantDenied(
	t *testing.T, tenant workerEnqueueDBTenant, otherOrgID string,
) {
	t.Helper()
	row := newWorkerEnqueueAppInsert(
		tenant.tenant.orgID, tenant.tenant.agentID, "cross-insert")
	row.orgID = otherOrgID
	err := workerEnqueueAppInsertWithGUC(tenant.fx, tenant.tenant.orgID, row)
	requireSQLState(t, err, "42501", "ibex_app cross-tenant insert under org A GUC")
}

func requireWorkerEnqueueAppNoGUCDenied(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	row := newWorkerEnqueueAppInsert(
		tenant.tenant.orgID, tenant.tenant.agentID, "no-guc-insert")
	err := workerEnqueueAppInsertWithoutGUC(tenant.fx, row)
	requireSQLState(t, err, "42501", "ibex_app insert without org GUC")
}

func requireWorkerEnqueueRoleSelectDenied(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	err := workerEnqueueSelectCount(tenant.fx, "ibex_app", tenant.tenant.orgID)
	requireSQLState(t, err, "42501", "ibex_app SELECT on outbox table")
	for _, role := range []string{"ibex_worker", "ibex_runtime"} {
		selectErr := workerEnqueueSelectCount(tenant.fx, role, tenant.tenant.orgID)
		requireSQLState(t, selectErr, "42501", role+" SELECT on outbox table")
	}
}
