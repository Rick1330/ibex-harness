//go:build integration

package postgres

import (
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

func requireWorkerEnqueueFailurePoison(t *testing.T, fx workerEnqueueFailureFixture) string {
	t.Helper()
	e := fx.e
	poisonTask := workerEnqueueMustInsert(e, workerEnqueueFailureSeed(fx, "attempt-eight", 8))
	poisonBefore := workerEnqueueRead(e, poisonTask).availableAt.Time
	longError := "   " + strings.Repeat("x", 300) + "   "
	if !e.callBool(workerEnqueueMarkFailureSQL, poisonTask, fx.orgID, 8, 30.0, longError) {
		t.Fatal("mark_failure attempts 8 returned false, want true")
	}
	poisonRow := workerEnqueueRead(e, poisonTask)
	requireWorkerEnqueuePoisonShape(t, poisonRow)
	requireWorkerEnqueuePoisonAvailable(t, poisonRow, poisonBefore)
	requireWorkerEnqueuePoisonError(t, poisonRow)
	return poisonTask
}

func requireWorkerEnqueuePoisonShape(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if row.status.String != "poison" {
		t.Fatalf("attempts 8 failure status = %q, want poison", row.status.String)
	}
	if row.attempts != 8 {
		t.Fatalf("attempts 8 failure attempts = %d, want 8", row.attempts)
	}
	if row.lockedUntil.Valid {
		t.Fatalf("attempts 8 failure locked_until = %v, want NULL", row.lockedUntil.Time)
	}
}

func requireWorkerEnqueuePoisonAvailable(
	t *testing.T, row workerEnqueueObserved, before time.Time,
) {
	t.Helper()
	if !row.availableAt.Time.Equal(before) {
		t.Fatalf("attempts 8 failure moved available_at from %s to %s, want unchanged",
			before, row.availableAt.Time)
	}
}

func requireWorkerEnqueuePoisonError(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if row.lastError.String != strings.Repeat("x", 256) {
		t.Fatalf("attempts 8 failure last_error length = %d, want 256",
			len(row.lastError.String))
	}
}

func requireWorkerEnqueueFailureStale(
	t *testing.T, fx workerEnqueueFailureFixture, retryTask, poisonTask string,
) {
	t.Helper()
	stale := workerEnqueueMustInsert(fx.e, workerEnqueueFailureSeed(fx, "stale-failure", 3))
	requireWorkerEnqueueFailureStaleFences(t, fx, stale)
	requireWorkerEnqueueStaleRowUnchanged(t, fx, stale)
	requireWorkerEnqueueTerminalRejected(t, fx, retryTask, poisonTask)
}

func requireWorkerEnqueueFailureStaleFences(
	t *testing.T, fx workerEnqueueFailureFixture, stale string,
) {
	t.Helper()
	for _, call := range []workerEnqueueFence{
		{name: "stale attempts", taskID: stale, orgID: fx.orgID, attempts: 2},
		{name: "wrong org", taskID: stale, orgID: uuid.NewString(), attempts: 3},
		{name: "wrong task", taskID: uuid.NewString(), orgID: fx.orgID, attempts: 3},
	} {
		if fx.e.callBool(workerEnqueueMarkFailureSQL, call.taskID, call.orgID, call.attempts, 5.0, "err") {
			t.Fatalf("mark_failure %s returned true, want false", call.name)
		}
	}
}

func requireWorkerEnqueueStaleRowUnchanged(
	t *testing.T, fx workerEnqueueFailureFixture, stale string,
) {
	t.Helper()
	staleRow := workerEnqueueRead(fx.e, stale)
	if staleRow.status.String != "in_flight" {
		t.Fatalf("stale mark_failure changed status: %+v", staleRow)
	}
	if staleRow.attempts != 3 {
		t.Fatalf("stale mark_failure changed attempts: %+v", staleRow)
	}
	if !staleRow.lockedUntil.Valid {
		t.Fatalf("stale mark_failure cleared locked_until: %+v", staleRow)
	}
}

func requireWorkerEnqueueTerminalRejected(
	t *testing.T, fx workerEnqueueFailureFixture, retryTask, poisonTask string,
) {
	t.Helper()
	if fx.e.callBool(workerEnqueueMarkFailureSQL, retryTask, fx.orgID, 1, 5.0, "err") {
		t.Fatal("mark_failure on failed row returned true")
	}
	if fx.e.callBool(workerEnqueueMarkFailureSQL, poisonTask, fx.orgID, 8, 5.0, "err") {
		t.Fatal("mark_failure on poison row returned true")
	}
}

func requireWorkerEnqueueFailureNullError(t *testing.T, fx workerEnqueueFailureFixture) {
	t.Helper()
	e := fx.e
	nullError := workerEnqueueMustInsert(e, workerEnqueueFailureSeed(fx, "null-error", 1))
	// p_error = NULL is accepted and stored as an empty string.
	if !e.callBool(workerEnqueueMarkFailureSQL, nullError, fx.orgID, 1, 5.0, nil) {
		t.Fatal("mark_failure with NULL error returned false, want true")
	}
	nullErrorRow := workerEnqueueRead(e, nullError)
	if nullErrorRow.status.String != "failed" {
		t.Fatalf("NULL-error mark_failure status = %q, want failed", nullErrorRow.status.String)
	}
	if !nullErrorRow.lastError.Valid || nullErrorRow.lastError.String != "" {
		t.Fatalf("NULL-error mark_failure last_error = %+v, want empty string", nullErrorRow.lastError)
	}
}

func requireWorkerEnqueuePoisonNotClaimed(
	t *testing.T, fx workerEnqueueFailureFixture, poisonTask string,
) {
	t.Helper()
	// Claim never picks a poison row.
	claimed := fx.e.claim(workerEnqueueClaimWindow{limit: 64, leaseSeconds: 60})
	if workerEnqueueContainTask(workerEnqueueClaimLookup{results: claimed, taskID: poisonTask}) {
		t.Fatalf("claim returned terminal poison row %s", poisonTask)
	}
}
