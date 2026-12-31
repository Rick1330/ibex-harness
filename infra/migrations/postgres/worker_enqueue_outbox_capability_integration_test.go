//go:build integration

package postgres

import (
	"database/sql"
	"fmt"
	"testing"
	"time"
)

const (
	workerEnqueueClaimSQL = `SELECT task_id::text, org_id::text, agent_id::text, session_id::text, payload::text, attempts
		FROM ibex_core.worker_enqueue_outbox_claim_pending($1::integer, $2::double precision)`
	workerEnqueueBeginDeliverySQL = `SELECT ibex_core.worker_enqueue_outbox_begin_delivery($1::uuid, $2::uuid, $3::integer)`
	workerEnqueueAckSQL           = `SELECT ibex_core.worker_enqueue_outbox_ack_delivered($1::uuid, $2::uuid, $3::integer)`
	workerEnqueueMarkFailureSQL   = `SELECT ibex_core.worker_enqueue_outbox_mark_failure($1::uuid, $2::uuid, $3::integer, $4::double precision, $5::text)`
	workerEnqueueRequeueSQL       = `SELECT ibex_core.worker_enqueue_outbox_requeue($1::uuid, $2::uuid)`
	workerEnqueuePruneSQL         = `SELECT ibex_core.worker_enqueue_outbox_prune_poison($1::timestamptz)`
)

type workerEnqueueClaimWindow struct {
	limit        int
	leaseSeconds float64
}

type workerEnqueueFence struct {
	name     string
	taskID   string
	orgID    string
	attempts int
}

type workerEnqueueNearTime struct {
	label     string
	got       time.Time
	reference time.Time
	slack     time.Duration
}

type workerEnqueueRoleQuery struct {
	role  string
	query string
}

type workerEnqueueDispatchSQLState struct {
	code  string
	query string
}

type workerEnqueueClaimLookup struct {
	results []workerEnqueueClaimResult
	taskID  string
}

type workerEnqueueAdvisoryProbe struct {
	holderQuery string
	holderArgs  []any
	label       string
	callQuery   string
	callArgs    []any
}

func workerEnqueueSetCapabilityRoles(e *workerEnqueueEnv, tx *sql.Tx) error {
	for _, statement := range []string{
		`SET LOCAL ROLE ibex_worker`,
		`SET LOCAL ROLE ibex_enqueue_dispatch`,
	} {
		// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
		if _, err := tx.ExecContext(e.ctx, statement); err != nil {
			return fmt.Errorf("set role (%s): %w", statement, err)
		}
	}
	return nil
}

// withCapability runs fn in a transaction pinned to ibex_worker then
// ibex_enqueue_dispatch (no org GUC; the definers reach rows as ibex_service).
func (e *workerEnqueueEnv) withCapability(fn func(*sql.Tx) error) error {
	tx, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if err := workerEnqueueSetCapabilityRoles(e, tx); err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

func (e *workerEnqueueEnv) beginCapabilityTx() (*sql.Tx, error) {
	tx, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		return nil, err
	}
	if err := workerEnqueueSetCapabilityRoles(e, tx); err != nil {
		_ = tx.Rollback()
		return nil, err
	}
	return tx, nil
}

func (e *workerEnqueueEnv) requireDispatchSQLState(check workerEnqueueDispatchSQLState) {
	e.t.Helper()
	err := e.withCapability(func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- check.query is a fixed literal supplied by the test.
		_, execErr := tx.ExecContext(e.ctx, check.query)
		return execErr
	})
	requireSQLState(e.t, err, check.code, check.query)
}

func workerEnqueueCallScalar[T any](e *workerEnqueueEnv, label, query string, args ...any) T {
	e.t.Helper()
	var got T
	err := e.withCapability(func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- query is a fixed literal supplied by the test; args are bound with $N.
		return tx.QueryRowContext(e.ctx, query, args...).Scan(&got)
	})
	if err != nil {
		e.t.Fatalf("worker-enqueue %s call: %v", label, err)
	}
	return got
}

func (e *workerEnqueueEnv) callBool(query string, args ...any) bool {
	e.t.Helper()
	return workerEnqueueCallScalar[bool](e, "boolean", query, args...)
}

func (e *workerEnqueueEnv) callInt(query string, args ...any) int {
	e.t.Helper()
	return workerEnqueueCallScalar[int](e, "integer", query, args...)
}

// directRoleExec runs query as one login identity without assuming a capability
// role, so a missing direct grant shows up as 42501.
func (e *workerEnqueueEnv) directRoleExec(check workerEnqueueRoleQuery) error {
	tx, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	statement, err := roleStatement(check.role)
	if err != nil {
		return err
	}
	if _, err := tx.ExecContext(e.ctx, statement); err != nil {
		return fmt.Errorf("set role %s: %w", check.role, err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- check.query is a fixed literal supplied by the test.
	_, execErr := tx.ExecContext(e.ctx, check.query)
	return execErr
}

func (e *workerEnqueueEnv) claim(window workerEnqueueClaimWindow) []workerEnqueueClaimResult {
	e.t.Helper()
	var out []workerEnqueueClaimResult
	err := e.withCapability(func(tx *sql.Tx) error {
		var claimErr error
		out, claimErr = e.claimTx(tx, window)
		return claimErr
	})
	if err != nil {
		e.t.Fatalf("claim worker-enqueue rows: %v", err)
	}
	return out
}

func (e *workerEnqueueEnv) claimTx(
	tx *sql.Tx, window workerEnqueueClaimWindow,
) ([]workerEnqueueClaimResult, error) {
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	rows, err := tx.QueryContext(e.ctx, workerEnqueueClaimSQL, window.limit, window.leaseSeconds)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []workerEnqueueClaimResult
	for rows.Next() {
		var row workerEnqueueClaimResult
		if err := rows.Scan(
			&row.taskID, &row.orgID, &row.agentID, &row.sessionID,
			&row.payload, &row.attempts,
		); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func workerEnqueueClaimByTask(results []workerEnqueueClaimResult) map[string]workerEnqueueClaimResult {
	out := make(map[string]workerEnqueueClaimResult, len(results))
	for _, row := range results {
		out[row.taskID] = row
	}
	return out
}

func workerEnqueueContainTask(check workerEnqueueClaimLookup) bool {
	for _, row := range check.results {
		if row.taskID == check.taskID {
			return true
		}
	}
	return false
}

func requireWorkerEnqueueNearTime(t *testing.T, check workerEnqueueNearTime) {
	t.Helper()
	earliest := check.reference.Add(-check.slack)
	latest := check.reference.Add(check.slack)
	if check.got.Before(earliest) {
		t.Fatalf("%s = %s, want within %s of %s",
			check.label, check.got.Format(time.RFC3339Nano), check.slack, check.reference.Format(time.RFC3339Nano))
	}
	if check.got.After(latest) {
		t.Fatalf("%s = %s, want within %s of %s",
			check.label, check.got.Format(time.RFC3339Nano), check.slack, check.reference.Format(time.RFC3339Nano))
	}
}

func (e *workerEnqueueEnv) requireAdvisoryLockBlocked(probe workerEnqueueAdvisoryProbe) {
	e.t.Helper()
	holder, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		e.t.Fatalf("begin advisory lock holder: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- probe.holderQuery is a static SQL literal supplied by the test.
	if _, err := holder.ExecContext(e.ctx, probe.holderQuery, probe.holderArgs...); err != nil {
		_ = holder.Rollback()
		e.t.Fatalf("take advisory lock: %v", err)
	}
	blocked, err := e.beginCapabilityTx()
	if err != nil {
		_ = holder.Rollback()
		e.t.Fatalf("begin blocked tx: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
	if _, err := blocked.ExecContext(e.ctx, `SET LOCAL lock_timeout = '150ms'`); err != nil {
		_ = blocked.Rollback()
		_ = holder.Rollback()
		e.t.Fatalf("set lock_timeout: %v", err)
	}
	var result any
	// nosemgrep: go_sql_rule-concat-sqli -- probe.callQuery is a static SQL literal supplied by the test.
	err = blocked.QueryRowContext(e.ctx, probe.callQuery, probe.callArgs...).Scan(&result)
	_ = blocked.Rollback()
	_ = holder.Rollback()
	requireSQLState(e.t, err, "55P03", probe.label)
}

func requireWorkerEnqueueClaimOrder(
	t *testing.T, results []workerEnqueueClaimResult, want []string, label string,
) {
	t.Helper()
	if len(results) != len(want) {
		t.Fatalf("%s = %+v, want %v", label, results, want)
	}
	for i, taskID := range want {
		if results[i].taskID != taskID {
			t.Fatalf("%s = %+v, want %v", label, results, want)
		}
	}
}
