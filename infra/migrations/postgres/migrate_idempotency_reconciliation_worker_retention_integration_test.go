//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

type retentionFixture struct {
	unheldOrg        string
	unheldAgent      string
	heldOrg          string
	heldAgent        string
	oldTerminalID    string
	recentTerminalID string
	heldTerminalID   string
	finalizedID      string
	claimedID        string
	reconcilingID    string
	cutoff           time.Time
}

func seedRetentionFixture(e *reconcileEnv) retentionFixture {
	e.t.Helper()
	unheldOrg, unheldAgent := e.seedOrg("retention-unheld")
	heldOrg, heldAgent := e.seedOrg("retention-held")
	e.insertHold(heldOrg)

	now := e.now()
	old := sql.NullTime{Time: now.Add(-48 * time.Hour), Valid: true}
	recent := sql.NullTime{Time: now.Add(-1 * time.Hour), Valid: true}
	cutoff := now.Add(-24 * time.Hour)
	memOp := sql.NullString{String: "memory.create", Valid: true}

	fx := retentionFixture{
		unheldOrg: unheldOrg, unheldAgent: unheldAgent,
		heldOrg: heldOrg, heldAgent: heldAgent, cutoff: cutoff,
	}
	fx.oldTerminalID = e.insert(reconcileLedgerSeed{
		orgID: unheldOrg, agentID: unheldAgent, state: "failed_terminal",
		operationScope: memOp, reconcileAttempts: 5, updatedAt: old,
	})
	fx.recentTerminalID = e.insert(reconcileLedgerSeed{
		orgID: unheldOrg, agentID: unheldAgent, state: "failed_terminal",
		operationScope: memOp, reconcileAttempts: 5, updatedAt: recent,
	})
	fx.heldTerminalID = e.insert(reconcileLedgerSeed{
		orgID: heldOrg, agentID: heldAgent, state: "failed_terminal",
		operationScope: memOp, reconcileAttempts: 5, updatedAt: old,
	})
	fx.finalizedID = e.insert(reconcileLedgerSeed{
		orgID: unheldOrg, agentID: unheldAgent, state: "finalized",
		statusCode:      sql.NullInt64{Int64: 200, Valid: true},
		responsePayload: []byte(`{"ok":true}`),
		operationScope:  memOp,
		updatedAt:       old,
	})
	fx.claimedID = e.insert(reconcileLedgerSeed{
		orgID: unheldOrg, agentID: unheldAgent, state: "claimed",
		operationScope: memOp,
		leaseExpiresAt: sql.NullTime{Time: now.Add(-48 * time.Hour), Valid: true},
		updatedAt:      old,
	})
	fx.reconcilingID = e.insert(reconcileLedgerSeed{
		orgID: unheldOrg, agentID: unheldAgent, state: "reconciling",
		operationScope:         memOp,
		reconcileNextAttemptAt: sql.NullTime{Time: now.Add(-48 * time.Hour), Valid: true},
		updatedAt:              old,
	})
	return fx
}

func TestIdempotencyReconciliationWorker_Retention(t *testing.T) {
	e := newReconcileEnv(t)
	fx := seedRetentionFixture(e)
	requireRetentionFirstSweep(e, fx)
	requireRetentionAfterHoldClear(e, fx)
	requireReconcileRetentionSharesLock(e, retentionLockTarget{
		orgID: fx.unheldOrg, agentID: fx.unheldAgent, cutoff: fx.cutoff,
	})
}

func requireRetentionFirstSweep(e *reconcileEnv, fx retentionFixture) {
	e.t.Helper()
	if got := e.callRetention(fx.cutoff); got != 1 {
		e.t.Fatalf("retention first sweep deleted %d rows, want 1", got)
	}
	if row := e.read(fx.oldTerminalID); row.exists {
		e.t.Fatalf("old terminal row still exists: %+v", row)
	}
	kept := map[string]string{
		"recent terminal": fx.recentTerminalID,
		"held terminal":   fx.heldTerminalID,
		"finalized":       fx.finalizedID,
		"claimed":         fx.claimedID,
		"reconciling":     fx.reconcilingID,
	}
	for label, id := range kept {
		requireRowStillExists(e, id, label)
	}
}

func requireRowStillExists(e *reconcileEnv, id, label string) {
	e.t.Helper()
	if row := e.read(id); !row.exists {
		e.t.Fatalf("%s row %s was deleted by terminal retention", label, id)
	}
}

func requireRetentionAfterHoldClear(e *reconcileEnv, fx retentionFixture) {
	e.t.Helper()
	e.clearHold(fx.heldOrg)
	if got := e.callRetention(fx.cutoff); got != 1 {
		e.t.Fatalf("retention after hold clear deleted %d rows, want 1", got)
	}
	if row := e.read(fx.heldTerminalID); row.exists {
		e.t.Fatalf("held terminal row still exists after hold clear: %+v", row)
	}
}

type retentionLockTarget struct {
	orgID   string
	agentID string
	cutoff  time.Time
}

func requireReconcileRetentionSharesLock(e *reconcileEnv, target retentionLockTarget) {
	e.t.Helper()
	lockID := e.insert(reconcileLedgerSeed{
		orgID: target.orgID, agentID: target.agentID, state: "failed_terminal",
		operationScope:    sql.NullString{String: "memory.create", Valid: true},
		reconcileAttempts: 5,
		updatedAt:         sql.NullTime{Time: target.cutoff.Add(-time.Hour), Valid: true},
	})

	holder := takeRetentionSweepLock(e)
	requireRetentionBlockedByExclusiveLock(e, holder, target.cutoff)
	if err := holder.Rollback(); err != nil {
		e.t.Fatalf("release exclusive retention sweep lock: %v", err)
	}
	if got := e.callRetention(target.cutoff); got != 1 {
		e.t.Fatalf("retention after lock release deleted %d rows, want 1", got)
	}
	if row := e.read(lockID); row.exists {
		e.t.Fatalf("terminal row not deleted after lock release: %+v", row)
	}
}

func takeRetentionSweepLock(e *reconcileEnv) *sql.Tx {
	e.t.Helper()
	holder, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		e.t.Fatalf("begin advisory lock holder: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with no bind parameters or concatenation.
	if _, err := holder.ExecContext(e.ctx, `
		SELECT pg_advisory_xact_lock(hashtext('ibex_core.retention_sweep'))`); err != nil {
		_ = holder.Rollback()
		e.t.Fatalf("take exclusive retention sweep lock: %v", err)
	}
	return holder
}

func requireRetentionBlockedByExclusiveLock(e *reconcileEnv, holder *sql.Tx, cutoff time.Time) {
	e.t.Helper()
	blocked := configureBlockedRetentionCaller(e, holder)
	var count int64
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	err := blocked.QueryRowContext(e.ctx,
		`SELECT ibex_core.retention_delete_terminal_idempotency($1::timestamptz)`, cutoff).Scan(&count)
	_ = blocked.Rollback()
	requireSQLState(e.t, err, "55P03", "retention shared lock vs exclusive hold lock")
}

func configureBlockedRetentionCaller(e *reconcileEnv, holder *sql.Tx) *sql.Tx {
	e.t.Helper()
	blocked, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		_ = holder.Rollback()
		e.t.Fatalf("begin blocked retention caller: %v", err)
	}
	mustExecBlockedTx(e, holder, blocked, `SET LOCAL ROLE ibex_worker`)
	mustExecBlockedTx(e, holder, blocked, `SET LOCAL ROLE ibex_idempotency_reconcile`)
	mustExecBlockedTx(e, holder, blocked, `SET LOCAL lock_timeout = '150ms'`)
	return blocked
}

func mustExecBlockedTx(e *reconcileEnv, holder, blocked *sql.Tx, statement string) {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- statement is a fixed allowlisted SET statement; no concatenation or formatting.
	if _, err := blocked.ExecContext(e.ctx, statement); err != nil {
		_ = blocked.Rollback()
		_ = holder.Rollback()
		e.t.Fatalf("configure blocked retention caller: %v", err)
	}
}
