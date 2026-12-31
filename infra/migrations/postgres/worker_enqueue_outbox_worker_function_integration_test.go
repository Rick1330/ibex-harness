//go:build integration

package postgres

import (
	"slices"
	"strings"
	"testing"

	"github.com/lib/pq"
)

type workerEnqueueFunctionSpec struct {
	signature string
}

type workerEnqueueExecuteCheck struct {
	role      string
	signature string
	allowed   string
}

type workerEnqueueResultCase struct {
	fn   workerEnqueueFunctionSpec
	want string
}

var workerEnqueueClaimFunction = workerEnqueueFunctionSpec{
	signature: "ibex_core.worker_enqueue_outbox_claim_pending(integer, double precision)",
}

var workerEnqueueLookupFunction = workerEnqueueFunctionSpec{
	signature: "ibex_core.worker_enqueue_outbox_lookup(uuid, uuid, text)",
}

var workerEnqueueDispatchFunctions = []workerEnqueueFunctionSpec{
	workerEnqueueClaimFunction,
	{signature: "ibex_core.worker_enqueue_outbox_begin_delivery(uuid, uuid, integer)"},
	{signature: "ibex_core.worker_enqueue_outbox_ack_delivered(uuid, uuid, integer)"},
	{signature: "ibex_core.worker_enqueue_outbox_mark_failure(uuid, uuid, integer, double precision, text)"},
	{signature: "ibex_core.worker_enqueue_outbox_prune_poison(timestamptz)"},
	{signature: "ibex_core.worker_enqueue_outbox_requeue(uuid, uuid)"},
}

var workerEnqueueOtherDispatchExecuteRoles = []string{
	"ibex_app", "ibex_runtime", "ibex_worker", "ibex_bootstrap", "ibex_purge",
	"ibex_auth", "ibex_erasure", "ibex_evidence_relay", "ibex_usage_export",
	"ibex_idempotency_reconcile",
}

var workerEnqueueOtherLookupExecuteRoles = []string{
	"ibex_enqueue_dispatch", "ibex_runtime", "ibex_worker", "ibex_bootstrap",
	"ibex_purge", "ibex_auth", "ibex_erasure", "ibex_evidence_relay",
	"ibex_usage_export", "ibex_idempotency_reconcile",
}

const (
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	workerEnqueueExecuteSQL = `SELECT has_function_privilege($1::name, $2::regprocedure, 'EXECUTE')`

	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	workerEnqueuePublicExecuteSQL = `
		SELECT EXISTS (
			SELECT 1
			  FROM pg_proc p,
			       aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
			 WHERE p.oid = $1::regprocedure
			   AND acl.grantee = 0
			   AND acl.privilege_type = 'EXECUTE'
		)`
)

func workerEnqueueFunctionSignatures() []string {
	out := make([]string, 0, len(workerEnqueueDispatchFunctions)+1)
	for _, fn := range workerEnqueueDispatchFunctions {
		out = append(out, fn.signature)
	}
	return append(out, workerEnqueueLookupFunction.signature)
}

func requireWorkerEnqueueFunctionSurface(e *workerEnqueueEnv) {
	e.t.Helper()
	for _, fn := range workerEnqueueDispatchFunctions {
		e.t.Run(fn.signature, func(t *testing.T) {
			e.requireFunctionAttributes(fn)
			e.requireDispatchExecute(fn)
			e.requireDispatchExecuteMatrix(fn)
			e.requirePublicDenied(fn)
		})
	}
	e.t.Run(workerEnqueueLookupFunction.signature, func(t *testing.T) {
		e.requireFunctionAttributes(workerEnqueueLookupFunction)
		e.requireLookupExecuteMatrix(workerEnqueueLookupFunction)
		e.requirePublicDenied(workerEnqueueLookupFunction)
	})
	requireWorkerEnqueueFunctionResultColumns(e)
}

func (e *workerEnqueueEnv) requireFunctionAttributes(fn workerEnqueueFunctionSpec) {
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

func (e *workerEnqueueEnv) canExecute(check workerEnqueueExecuteCheck) bool {
	e.t.Helper()
	return e.queryBool(workerEnqueueExecuteSQL, check.role, check.signature)
}

func (e *workerEnqueueEnv) requireDispatchExecute(fn workerEnqueueFunctionSpec) {
	e.t.Helper()
	check := workerEnqueueExecuteCheck{
		role: workerEnqueueDispatchRole, signature: fn.signature,
	}
	if !e.canExecute(check) {
		e.t.Fatalf("%s cannot EXECUTE %s", workerEnqueueDispatchRole, fn.signature)
	}
}

func (e *workerEnqueueEnv) requireDispatchExecuteMatrix(fn workerEnqueueFunctionSpec) {
	e.t.Helper()
	for _, role := range workerEnqueueOtherDispatchExecuteRoles {
		requireWorkerEnqueueCannotExecute(e, workerEnqueueExecuteCheck{
			role: role, signature: fn.signature, allowed: workerEnqueueDispatchRole,
		})
	}
}

func (e *workerEnqueueEnv) requireLookupExecuteMatrix(fn workerEnqueueFunctionSpec) {
	e.t.Helper()
	if !e.canExecute(workerEnqueueExecuteCheck{role: "ibex_app", signature: fn.signature}) {
		e.t.Fatalf("ibex_app cannot EXECUTE %s", fn.signature)
	}
	for _, role := range workerEnqueueOtherLookupExecuteRoles {
		requireWorkerEnqueueCannotExecute(e, workerEnqueueExecuteCheck{
			role: role, signature: fn.signature, allowed: "ibex_app",
		})
	}
}

func requireWorkerEnqueueCannotExecute(e *workerEnqueueEnv, check workerEnqueueExecuteCheck) {
	e.t.Helper()
	if e.canExecute(check) {
		e.t.Fatalf("%s can EXECUTE %s, want only %s",
			check.role, check.signature, check.allowed)
	}
}

func (e *workerEnqueueEnv) requirePublicDenied(fn workerEnqueueFunctionSpec) {
	e.t.Helper()
	if e.queryBool(workerEnqueuePublicExecuteSQL, fn.signature) {
		e.t.Fatalf("PUBLIC can EXECUTE %s", fn.signature)
	}
}

func requireWorkerEnqueueFunctionResultColumns(e *workerEnqueueEnv) {
	e.t.Helper()
	cases := []workerEnqueueResultCase{
		{
			fn:   workerEnqueueClaimFunction,
			want: "TABLE(task_id uuid, org_id uuid, agent_id uuid, session_id uuid, payload jsonb, attempts integer)",
		},
		{
			fn:   workerEnqueueLookupFunction,
			want: "TABLE(task_id uuid, status text, request_hash text)",
		},
	}
	for _, tc := range cases {
		e.t.Run("result/"+tc.fn.signature, func(t *testing.T) {
			requireWorkerEnqueueFunctionResult(t, e, tc)
		})
	}
}

func requireWorkerEnqueueFunctionResult(
	t *testing.T, e *workerEnqueueEnv, tc workerEnqueueResultCase,
) {
	t.Helper()
	var got string
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := e.db.QueryRowContext(e.ctx,
		`SELECT pg_get_function_result($1::regprocedure)`, tc.fn.signature).Scan(&got); err != nil {
		t.Fatalf("read function result %s: %v", tc.fn.signature, err)
	}
	if got != tc.want {
		t.Fatalf("%s result = %q, want %q", tc.fn.signature, got, tc.want)
	}
}

// Sanity check that the signature list is not accidentally empty or duplicated,
// which would let the surface matrix pass while skipping a function.
func TestWorkerEnqueueOutbox_FunctionSignatureInventory(t *testing.T) {
	if len(workerEnqueueDispatchFunctions) != 6 {
		t.Fatalf("dispatch function signature count = %d, want 6",
			len(workerEnqueueDispatchFunctions))
	}
	signatures := workerEnqueueFunctionSignatures()
	if len(signatures) != 7 {
		t.Fatalf("all function signature count = %d, want 7", len(signatures))
	}
	seen := map[string]bool{}
	for _, signature := range signatures {
		requireWorkerEnqueueSignatureUnique(t, seen, signature)
	}
}

func requireWorkerEnqueueSignatureUnique(
	t *testing.T, seen map[string]bool, signature string,
) {
	t.Helper()
	if seen[signature] {
		t.Fatalf("duplicate function signature %s", signature)
	}
	seen[signature] = true
	if !strings.HasPrefix(signature, "ibex_core.worker_enqueue_outbox_") {
		t.Fatalf("unexpected function signature %s", signature)
	}
}
