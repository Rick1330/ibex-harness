//go:build integration

package postgres

import (
	"database/sql"
	"strings"
	"testing"
	"time"
)

type workerEnqueueFailureFixture struct {
	e                         *workerEnqueueEnv
	orgID, agentID            string
	futureLease, oldAvailable sql.NullTime
}

func TestWorkerEnqueueOutbox_MarkFailure(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "failure")
	now := workerEnqueueNow(e)
	fx := workerEnqueueFailureFixture{
		e: e, orgID: orgID, agentID: agentID,
		futureLease:  sql.NullTime{Time: now.Add(5 * time.Minute), Valid: true},
		oldAvailable: sql.NullTime{Time: now.Add(-time.Hour), Valid: true},
	}
	retryTask := requireWorkerEnqueueFailureRetry(t, fx)
	requireWorkerEnqueueFailureZeroDelay(t, fx)
	requireWorkerEnqueueFailureAttemptSeven(t, fx)
	poisonTask := requireWorkerEnqueueFailurePoison(t, fx)
	requireWorkerEnqueueFailureStale(t, fx, retryTask, poisonTask)
	requireWorkerEnqueueFailureNullError(t, fx)
	requireWorkerEnqueuePoisonNotClaimed(t, fx, poisonTask)
}

func workerEnqueueFailureSeed(fx workerEnqueueFailureFixture, dedupeKey string, attempts int) workerEnqueueSeed {
	return workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: dedupeKey,
		status: "in_flight", attempts: attempts,
		availableAt: fx.oldAvailable, lockedUntil: fx.futureLease,
	}
}

func requireWorkerEnqueueFailureRetry(t *testing.T, fx workerEnqueueFailureFixture) string {
	t.Helper()
	e := fx.e
	retryTask := workerEnqueueMustInsert(e, workerEnqueueFailureSeed(fx, "retry-failure", 1))
	before := workerEnqueueNow(e)
	longError := "   " + strings.Repeat("x", 300) + "   "
	if !e.callBool(workerEnqueueMarkFailureSQL, retryTask, fx.orgID, 1, 30.0, longError) {
		t.Fatal("mark_failure attempts 1 returned false, want true")
	}
	row := workerEnqueueRead(e, retryTask)
	requireWorkerEnqueueRetryShape(t, row)
	requireWorkerEnqueueRetryError(t, row)
	requireWorkerEnqueueRetryAvailable(t, row, before)
	return retryTask
}

func requireWorkerEnqueueRetryShape(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if row.status.String != "failed" {
		t.Fatalf("attempts 1 failure status = %q, want failed", row.status.String)
	}
	if row.attempts != 1 {
		t.Fatalf("attempts 1 failure attempts = %d, want 1", row.attempts)
	}
	if row.lockedUntil.Valid {
		t.Fatalf("attempts 1 failure locked_until = %v, want NULL", row.lockedUntil.Time)
	}
}

func requireWorkerEnqueueRetryError(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if row.lastError.String != strings.Repeat("x", 256) {
		t.Fatalf("attempts 1 failure last_error length = %d, want 256",
			len(row.lastError.String))
	}
}

func requireWorkerEnqueueRetryAvailable(t *testing.T, row workerEnqueueObserved, before time.Time) {
	t.Helper()
	if !row.availableAt.Valid {
		t.Fatal("attempts 1 failure available_at is NULL")
	}
	requireWorkerEnqueueNearTime(t, workerEnqueueNearTime{
		label: "attempts 1 delay", got: row.availableAt.Time,
		reference: before.Add(30 * time.Second), slack: 10 * time.Second,
	})
}

func requireWorkerEnqueueFailureZeroDelay(t *testing.T, fx workerEnqueueFailureFixture) {
	t.Helper()
	e := fx.e
	zeroDelay := workerEnqueueMustInsert(e, workerEnqueueFailureSeed(fx, "zero-delay", 2))
	beforeZero := workerEnqueueNow(e)
	if !e.callBool(workerEnqueueMarkFailureSQL, zeroDelay, fx.orgID, 2, 0.0, "   ") {
		t.Fatal("mark_failure zero delay returned false, want true")
	}
	zeroRow := workerEnqueueRead(e, zeroDelay)
	if zeroRow.status.String != "failed" {
		t.Fatalf("zero-delay status = %q, want failed", zeroRow.status.String)
	}
	if !zeroRow.lastError.Valid || zeroRow.lastError.String != "" {
		t.Fatalf("blank error last_error = %+v, want empty string", zeroRow.lastError)
	}
	requireWorkerEnqueueNearTime(t, workerEnqueueNearTime{
		label: "zero-delay available_at", got: zeroRow.availableAt.Time,
		reference: beforeZero, slack: 10 * time.Second,
	})
}

func requireWorkerEnqueueFailureAttemptSeven(t *testing.T, fx workerEnqueueFailureFixture) {
	t.Helper()
	e := fx.e
	attemptSeven := workerEnqueueMustInsert(e, workerEnqueueFailureSeed(fx, "attempt-seven", 7))
	if !e.callBool(workerEnqueueMarkFailureSQL, attemptSeven, fx.orgID, 7, 10.0, "retry") {
		t.Fatal("mark_failure attempts 7 returned false, want true")
	}
	if row := workerEnqueueRead(e, attemptSeven); row.status.String != "failed" {
		t.Fatalf("attempts 7 failure status = %q, want failed", row.status.String)
	}
}
