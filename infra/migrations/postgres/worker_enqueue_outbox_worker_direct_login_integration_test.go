//go:build integration

package postgres

import (
	"testing"
)

type workerEnqueueDirectCall struct {
	role  string
	query string
	name  string
	label string
}

func TestWorkerEnqueueOutbox_DirectLoginCallsDenied(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	requireWorkerEnqueueDirectCallsDenied(t, e, workerEnqueueDirectDispatchCalls())
	requireWorkerEnqueueDirectCallsDenied(t, e, workerEnqueueDirectLookupCalls())
}

func requireWorkerEnqueueDirectCallsDenied(
	t *testing.T, e *workerEnqueueEnv, calls []workerEnqueueDirectCall,
) {
	t.Helper()
	for _, call := range calls {
		t.Run(call.role+"/"+call.name, func(t *testing.T) {
			err := e.directRoleExec(workerEnqueueRoleQuery{role: call.role, query: call.query})
			requireSQLState(t, err, "42501", call.role+" "+call.label)
		})
	}
}

func workerEnqueueDirectDispatchQueries() []string {
	const (
		taskID = workerEnqueueValidTaskUUID
		orgID  = workerEnqueueValidOrgUUID
	)
	return []string{
		`SELECT * FROM ibex_core.worker_enqueue_outbox_claim_pending(1, 30)`,
		`SELECT ibex_core.worker_enqueue_outbox_begin_delivery(` + taskID + `, ` + orgID + `, 1)`,
		`SELECT ibex_core.worker_enqueue_outbox_ack_delivered(` + taskID + `, ` + orgID + `, 1)`,
		`SELECT ibex_core.worker_enqueue_outbox_mark_failure(` + taskID + `, ` + orgID + `, 1, 0, 'err')`,
		`SELECT ibex_core.worker_enqueue_outbox_prune_poison(NOW())`,
		`SELECT ibex_core.worker_enqueue_outbox_requeue(` + taskID + `, ` + orgID + `)`,
	}
}

func workerEnqueueDirectDispatchCalls() []workerEnqueueDirectCall {
	var calls []workerEnqueueDirectCall
	for _, query := range workerEnqueueDirectDispatchQueries() {
		calls = append(calls,
			workerEnqueueDirectCall{
				role: "ibex_app", query: query, name: query, label: "direct dispatch call",
			},
			workerEnqueueDirectCall{
				role: "ibex_worker", query: query, name: query, label: "direct dispatch call",
			},
		)
	}
	return calls
}

func workerEnqueueDirectLookupCalls() []workerEnqueueDirectCall {
	const query = `SELECT * FROM ibex_core.worker_enqueue_outbox_lookup(` +
		workerEnqueueValidOrgUUID + `, ` + workerEnqueueValidAgentUUID + `, 'key')`
	return []workerEnqueueDirectCall{
		{role: "ibex_worker", query: query, name: "lookup", label: "direct lookup call"},
		{role: "ibex_runtime", query: query, name: "lookup", label: "direct lookup call"},
	}
}
