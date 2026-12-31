//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

func TestWorkerEnqueueOutbox_ClaimSkipsLockedRows(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "claim-concurrency")
	seedWorkerEnqueueConcurrencyRows(e, orgID, agentID)
	requireWorkerEnqueueLockedRowsSkipped(t, e)
}

func TestWorkerEnqueueOutbox_ClaimSweepSkipsLockedRow(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "claim-sweep-skip")
	now := workerEnqueueNow(e)
	past := sql.NullTime{Time: now.Add(-5 * time.Minute), Valid: true}
	lockedMax := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "sweep-locked-max",
		status: "in_flight", attempts: 8, availableAt: past, lockedUntil: past,
	})
	pending := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "sweep-pending",
		availableAt: past,
	})
	requireWorkerEnqueueSweepSkipsLocked(t, e, lockedMax, pending)
}

func requireWorkerEnqueueSweepSkipsLocked(
	t *testing.T, e *workerEnqueueEnv, lockedMax, pending string,
) {
	t.Helper()
	holder := lockWorkerEnqueueRow(t, e, lockedMax)
	defer func() { _ = holder.Rollback() }()
	tx := beginWorkerEnqueueClaimTx(t, e)
	defer func() { _ = tx.Rollback() }()
	// A blocked sweep would exceed this timeout and fail the claim with 55P03.
	// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
	if _, err := tx.ExecContext(e.ctx, `SET LOCAL lock_timeout = '500ms'`); err != nil {
		t.Fatalf("set claim lock_timeout: %v", err)
	}
	got, err := e.claimTx(tx, workerEnqueueClaimWindow{limit: 1, leaseSeconds: 60})
	if err != nil {
		t.Fatalf("claim while expired max-attempt row is locked: %v", err)
	}
	requireWorkerEnqueueClaimOrder(t, got, []string{pending}, "claim skips locked sweep row")
	if row := workerEnqueueRead(e, lockedMax); row.status.String != "in_flight" {
		t.Fatalf("locked sweep row status = %q, want in_flight", row.status.String)
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit first claim: %v", err)
	}
	if err := holder.Rollback(); err != nil {
		t.Fatalf("release sweep row lock: %v", err)
	}
	later := beginWorkerEnqueueClaimTx(t, e)
	defer func() { _ = later.Rollback() }()
	gotLater, err := e.claimTx(later, workerEnqueueClaimWindow{limit: 1, leaseSeconds: 60})
	if err != nil {
		t.Fatalf("later claim after lock release: %v", err)
	}
	requireWorkerEnqueueClaimOrder(t, gotLater, nil, "later claim sweeps unlocked row")
	if err := later.Commit(); err != nil {
		t.Fatalf("commit later claim: %v", err)
	}
	requireWorkerEnqueueSweptRow(t, e, lockedMax)
}

func lockWorkerEnqueueRow(t *testing.T, e *workerEnqueueEnv, taskID string) *sql.Tx {
	t.Helper()
	holder, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		t.Fatalf("begin sweep lock holder: %v", err)
	}
	var locked int
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := holder.QueryRowContext(e.ctx, `
		SELECT 1 FROM ibex_core.worker_enqueue_outbox
		 WHERE task_id = $1::uuid FOR UPDATE`, taskID).Scan(&locked); err != nil {
		_ = holder.Rollback()
		t.Fatalf("lock expired max-attempt row: %v", err)
	}
	return holder
}

func seedWorkerEnqueueConcurrencyRows(e *workerEnqueueEnv, orgID, agentID string) {
	now := workerEnqueueNow(e)
	t0 := sql.NullTime{Time: now.Add(-10 * time.Minute), Valid: true}
	t1 := sql.NullTime{Time: now.Add(-5 * time.Minute), Valid: true}
	workerEnqueueMustInsert(e, workerEnqueueSeed{
		taskID: workerEnqueueOrderTaskA, orgID: orgID, agentID: agentID, dedupeKey: "concurrency-a",
		availableAt: t0, createdAt: t0,
	})
	workerEnqueueMustInsert(e, workerEnqueueSeed{
		taskID: workerEnqueueOrderTaskB, orgID: orgID, agentID: agentID, dedupeKey: "concurrency-b",
		availableAt: t1, createdAt: t1,
	})
}

func requireWorkerEnqueueLockedRowsSkipped(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	tx1 := beginWorkerEnqueueClaimTx(t, e)
	defer func() { _ = tx1.Rollback() }()
	e.requireClaimTx(t, tx1, workerEnqueueTxClaim{
		want:  []string{workerEnqueueOrderTaskA},
		label: "first claim",
	})
	tx2 := beginWorkerEnqueueClaimTx(t, e)
	defer func() { _ = tx2.Rollback() }()
	e.requireClaimTx(t, tx2, workerEnqueueTxClaim{
		want:  []string{workerEnqueueOrderTaskB},
		label: "second claim while " + workerEnqueueOrderTaskA + " is locked",
	})
}

func beginWorkerEnqueueClaimTx(t *testing.T, e *workerEnqueueEnv) *sql.Tx {
	t.Helper()
	tx, err := e.beginCapabilityTx()
	if err != nil {
		t.Fatalf("begin claim tx: %v", err)
	}
	return tx
}

func (e *workerEnqueueEnv) requireClaimTx(
	t *testing.T, tx *sql.Tx, check workerEnqueueTxClaim,
) {
	t.Helper()
	got, err := e.claimTx(tx, workerEnqueueClaimWindow{limit: 1, leaseSeconds: 60})
	if err != nil {
		t.Fatalf("%s: %v", check.label, err)
	}
	requireWorkerEnqueueClaimOrder(t, got, check.want, check.label)
}
