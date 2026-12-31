//go:build integration

package postgres

import (
	"testing"
)

const (
	workerEnqueueValidTaskUUID   = `'00000000-0000-0000-0000-000000000001'::uuid`
	workerEnqueueValidOrgUUID    = `'00000000-0000-0000-0000-000000000002'::uuid`
	workerEnqueueValidAgentUUID  = `'00000000-0000-0000-0000-000000000003'::uuid`
	workerEnqueueLookupGUC       = "00000000-0000-0000-0000-000000000010"
	workerEnqueueLookupOrgUUID   = `'` + workerEnqueueLookupGUC + `'::uuid`
	workerEnqueueLookupAgentUUID = `'00000000-0000-0000-0000-000000000011'::uuid`
)

type workerEnqueueSQLCase struct {
	name  string
	query string
}

type workerEnqueueLookupValidation struct {
	gucOrgID string
	query    string
}

func TestWorkerEnqueueOutbox_WorkerValidation(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	requireWorkerEnqueueDispatchValidation(t, e)
	requireWorkerEnqueueLookupValidation(t, e)
}

func requireWorkerEnqueueDispatchValidation(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	for _, tc := range workerEnqueueDispatchValidationCases() {
		t.Run(tc.name, func(t *testing.T) {
			e.requireDispatchSQLState(workerEnqueueDispatchSQLState{code: "22023", query: tc.query})
		})
	}
}

func requireWorkerEnqueueLookupValidation(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	for _, tc := range workerEnqueueLookupValidationCases() {
		t.Run(tc.name, func(t *testing.T) {
			e.requireLookupSQLState("22023", workerEnqueueLookupValidation{
				gucOrgID: workerEnqueueLookupGUC,
				query:    tc.query,
			})
		})
	}
}

func (e *workerEnqueueEnv) requireLookupSQLState(
	code string, check workerEnqueueLookupValidation,
) {
	e.t.Helper()
	tx, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		e.t.Fatalf("begin lookup validation tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()
	// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
	if _, err := tx.ExecContext(e.ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		e.t.Fatalf("set role ibex_app: %v", err)
	}
	if _, err := tx.ExecContext(e.ctx,
		`SELECT set_config('app.current_org_id', $1, true)`, check.gucOrgID); err != nil {
		e.t.Fatalf("set org guc: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- query is a fixed literal supplied by the test.
	_, execErr := tx.ExecContext(e.ctx, check.query)
	requireSQLState(e.t, execErr, code, check.query)
}

func workerEnqueueDispatchValidationCases() []workerEnqueueSQLCase {
	const (
		validTask = workerEnqueueValidTaskUUID
		validOrg  = workerEnqueueValidOrgUUID
	)
	return []workerEnqueueSQLCase{
		{"claim limit zero", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(0, 30)`},
		{"claim limit oversized", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(65, 30)`},
		{"claim limit null", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(NULL::integer, 30)`},
		{"claim lease zero", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(1, 0)`},
		{"claim lease negative", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(1, -1)`},
		{"claim lease oversized", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(1, 3600.1)`},
		{"claim lease null", `SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(1, NULL::double precision)`},
		{"begin null task", `SELECT ibex_core.worker_enqueue_outbox_begin_delivery(NULL::uuid, ` + validOrg + `, 1)`},
		{"begin null org", `SELECT ibex_core.worker_enqueue_outbox_begin_delivery(` + validTask + `, NULL::uuid, 1)`},
		{"begin null attempts", `SELECT ibex_core.worker_enqueue_outbox_begin_delivery(` + validTask + `, ` + validOrg + `, NULL::integer)`},
		{"begin attempts zero", `SELECT ibex_core.worker_enqueue_outbox_begin_delivery(` + validTask + `, ` + validOrg + `, 0)`},
		{"begin attempts nine", `SELECT ibex_core.worker_enqueue_outbox_begin_delivery(` + validTask + `, ` + validOrg + `, 9)`},
		{"ack null task", `SELECT ibex_core.worker_enqueue_outbox_ack_delivered(NULL::uuid, ` + validOrg + `, 1)`},
		{"ack null org", `SELECT ibex_core.worker_enqueue_outbox_ack_delivered(` + validTask + `, NULL::uuid, 1)`},
		{"ack null attempts", `SELECT ibex_core.worker_enqueue_outbox_ack_delivered(` + validTask + `, ` + validOrg + `, NULL::integer)`},
		{"ack attempts zero", `SELECT ibex_core.worker_enqueue_outbox_ack_delivered(` + validTask + `, ` + validOrg + `, 0)`},
		{"ack attempts nine", `SELECT ibex_core.worker_enqueue_outbox_ack_delivered(` + validTask + `, ` + validOrg + `, 9)`},
		{"mark null task", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(NULL::uuid, ` + validOrg + `, 1, 0, 'err')`},
		{"mark null org", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, NULL::uuid, 1, 0, 'err')`},
		{"mark null attempts", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, NULL::integer, 0, 'err')`},
		{"mark attempts zero", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, 0, 0, 'err')`},
		{"mark attempts nine", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, 9, 0, 'err')`},
		{"mark delay negative", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, 1, -1, 'err')`},
		{"mark delay oversized", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, 1, 3600.1, 'err')`},
		{"mark delay null", `SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + validTask + `, ` + validOrg + `, 1, NULL::double precision, 'err')`},
		{"requeue null task", `SELECT ibex_core.worker_enqueue_outbox_requeue(NULL::uuid, ` + validOrg + `)`},
		{"requeue null org", `SELECT ibex_core.worker_enqueue_outbox_requeue(` + validTask + `, NULL::uuid)`},
		{"prune null cutoff", `SELECT ibex_core.worker_enqueue_outbox_prune_poison(NULL::timestamptz)`},
		{"prune future cutoff", `SELECT ibex_core.worker_enqueue_outbox_prune_poison(NOW() + INTERVAL '1 hour')`},
	}
}

func workerEnqueueLookupValidationCases() []workerEnqueueSQLCase {
	const (
		lookupOrg   = workerEnqueueLookupOrgUUID
		lookupAgent = workerEnqueueLookupAgentUUID
	)
	return []workerEnqueueSQLCase{
		{"lookup null org", `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(NULL::uuid, ` + lookupAgent + `, 'key')`},
		{"lookup null agent", `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(` + lookupOrg + `, NULL::uuid, 'key')`},
		{"lookup null key", `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(` + lookupOrg + `, ` + lookupAgent + `, NULL::text)`},
		{"lookup empty key", `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(` + lookupOrg + `, ` + lookupAgent + `, '')`},
		{"lookup oversized key", `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(` + lookupOrg + `, ` + lookupAgent + `, repeat('k', 257))`},
	}
}
