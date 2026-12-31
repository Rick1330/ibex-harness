//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

func requireWorkerEnqueueClaimedState(t *testing.T, id string, row workerEnqueueObserved) {
	t.Helper()
	if row.status.String != "in_flight" {
		t.Fatalf("%s status after claim = %q, want in_flight", id, row.status.String)
	}
}

func requireWorkerEnqueueClaimedLease(
	t *testing.T, id string, lockedUntil sql.NullTime, lease workerEnqueueLeaseWindow,
) {
	t.Helper()
	if !lockedUntil.Valid {
		t.Fatalf("%s locked_until is NULL after claim", id)
	}
	requireWorkerEnqueueNearTime(t, workerEnqueueNearTime{
		label: id + " lease", got: lockedUntil.Time,
		reference: lease.before.Add(60 * time.Second), slack: 15 * time.Second,
	})
	if lockedUntil.Time.After(lease.after.Add(75 * time.Second)) {
		t.Fatalf("%s lease %s is outside the claim window", id, lockedUntil.Time)
	}
}

func requireWorkerEnqueueClaimedIdentity(
	t *testing.T, id string, result workerEnqueueClaimResult, tenant workerEnqueueTenant,
) {
	t.Helper()
	if result.orgID != tenant.orgID {
		t.Fatalf("%s claim result org = %s, want %s", id, result.orgID, tenant.orgID)
	}
	if result.agentID != tenant.agentID {
		t.Fatalf("%s claim result agent = %s, want %s", id, result.agentID, tenant.agentID)
	}
}

func requireWorkerEnqueueClaimedPayload(
	t *testing.T, id string, result workerEnqueueClaimResult, row workerEnqueueObserved,
) {
	t.Helper()
	if result.sessionID != row.sessionID {
		t.Fatalf("%s claim session_id = %s, want %s", id, result.sessionID, row.sessionID)
	}
	if result.payload != row.payload {
		t.Fatalf("%s claim payload = %s, want %s", id, result.payload, row.payload)
	}
}

func requireWorkerEnqueueSweptRow(t *testing.T, e *workerEnqueueEnv, taskID string) {
	t.Helper()
	row := workerEnqueueRead(e, taskID)
	if row.status.String != "poison" {
		t.Fatalf("expired max-attempt row status = %q, want poison", row.status.String)
	}
	if row.attempts != 8 {
		t.Fatalf("expired max-attempt row attempts = %d, want 8", row.attempts)
	}
	if row.lockedUntil.Valid {
		t.Fatalf("swept poison row locked_until = %v, want NULL", row.lockedUntil.Time)
	}
	requireWorkerEnqueueBoundedError(t, row.lastError)
}

func requireWorkerEnqueueBoundedError(t *testing.T, lastError sql.NullString) {
	t.Helper()
	if !lastError.Valid {
		t.Fatalf("swept poison row last_error = %+v, want bounded non-empty", lastError)
	}
	if len(lastError.String) == 0 {
		t.Fatalf("swept poison row last_error = %+v, want bounded non-empty", lastError)
	}
	if len(lastError.String) > 256 {
		t.Fatalf("swept poison row last_error = %+v, want bounded non-empty", lastError)
	}
}

func requireWorkerEnqueueSkippedRows(
	t *testing.T, e *workerEnqueueEnv, skipped []workerEnqueueSkippedRow,
) {
	t.Helper()
	for _, want := range skipped {
		requireWorkerEnqueueSkippedRow(t, want, workerEnqueueRead(e, want.id))
	}
}

func requireWorkerEnqueueSkippedRow(
	t *testing.T, want workerEnqueueSkippedRow, row workerEnqueueObserved,
) {
	t.Helper()
	if !row.exists {
		t.Fatalf("skipped row %s disappeared", want.id)
	}
	if row.status.String != want.status {
		t.Fatalf("skipped row %s status = %s, want %s",
			want.id, row.status.String, want.status)
	}
	if row.attempts != want.attempts {
		t.Fatalf("skipped row %s attempts = %d, want %d",
			want.id, row.attempts, want.attempts)
	}
}
