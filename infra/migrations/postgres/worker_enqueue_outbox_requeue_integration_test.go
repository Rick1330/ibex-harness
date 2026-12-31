//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"

	"github.com/google/uuid"
)

type workerEnqueueRequeueFixture struct {
	e              *workerEnqueueEnv
	orgID, agentID string
	oldAvailable   sql.NullTime
}

func TestWorkerEnqueueOutbox_Requeue(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "requeue")
	now := workerEnqueueNow(e)
	fx := workerEnqueueRequeueFixture{
		e: e, orgID: orgID, agentID: agentID,
		oldAvailable: sql.NullTime{Time: now.Add(-time.Hour), Valid: true},
	}
	poisonTask := requireWorkerEnqueueRequeuePoison(t, fx)
	requireWorkerEnqueueRequeueRejections(t, fx, poisonTask)
	requireWorkerEnqueueRequeueCrossTenantDenied(t, fx)
	requireWorkerEnqueueRequeueInactiveOrgDenied(t, fx)
	requireWorkerEnqueueRequeueUnderHold(t, fx)
}

func requireWorkerEnqueueRequeuePoison(t *testing.T, fx workerEnqueueRequeueFixture) string {
	t.Helper()
	e := fx.e
	poisonTask := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "requeue-poison",
		status: "poison", attempts: 8, availableAt: fx.oldAvailable,
		lastError: sql.NullString{String: "boom", Valid: true},
	})
	before := workerEnqueueNow(e)
	if !e.callBool(workerEnqueueRequeueSQL, poisonTask, fx.orgID) {
		t.Fatal("requeue poison row returned false, want true")
	}
	row := workerEnqueueRead(e, poisonTask)
	requireWorkerEnqueueRequeuedShape(t, row)
	requireWorkerEnqueueRequeuedError(t, row)
	requireWorkerEnqueueNearTime(t, workerEnqueueNearTime{
		label: "requeued available_at", got: row.availableAt.Time,
		reference: before, slack: 10 * time.Second,
	})
	return poisonTask
}

func requireWorkerEnqueueRequeuedShape(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if row.status.String != "pending" {
		t.Fatalf("requeued status = %q, want pending", row.status.String)
	}
	if row.attempts != 0 {
		t.Fatalf("requeued attempts = %d, want 0", row.attempts)
	}
	if row.lockedUntil.Valid {
		t.Fatalf("requeued locked_until = %v, want NULL", row.lockedUntil.Time)
	}
}

func requireWorkerEnqueueRequeuedError(t *testing.T, row workerEnqueueObserved) {
	t.Helper()
	if !row.lastError.Valid {
		t.Fatalf("requeued last_error = %+v, want preserved boom", row.lastError)
	}
	if row.lastError.String != "boom" {
		t.Fatalf("requeued last_error = %+v, want preserved boom", row.lastError)
	}
}

func requireWorkerEnqueueRequeueRejections(
	t *testing.T, fx workerEnqueueRequeueFixture, poisonTask string,
) {
	t.Helper()
	if fx.e.callBool(workerEnqueueRequeueSQL, poisonTask, fx.orgID) {
		t.Fatal("requeue on pending row returned true")
	}
	if fx.e.callBool(workerEnqueueRequeueSQL, uuid.NewString(), fx.orgID) {
		t.Fatal("requeue wrong task returned true")
	}
	if fx.e.callBool(workerEnqueueRequeueSQL, poisonTask, uuid.NewString()) {
		t.Fatal("requeue wrong org returned true")
	}
}

func requireWorkerEnqueueRequeueCrossTenantDenied(
	t *testing.T, fx workerEnqueueRequeueFixture,
) {
	t.Helper()
	otherOrgID, _ := workerEnqueueSeedOrg(fx.e, "requeue-other-org")
	poisonTask := workerEnqueueMustInsert(fx.e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "requeue-cross-tenant",
		status: "poison", attempts: 8, availableAt: fx.oldAvailable,
		lastError: sql.NullString{String: "boom", Valid: true},
	})
	before := workerEnqueueRead(fx.e, poisonTask)
	if fx.e.callBool(workerEnqueueRequeueSQL, poisonTask, otherOrgID) {
		t.Fatal("requeue eligible poison row with active other org returned true")
	}
	requireWorkerEnqueuePoisonUnchanged(t, before, workerEnqueueRead(fx.e, poisonTask))
}

func requireWorkerEnqueuePoisonUnchanged(
	t *testing.T, before, after workerEnqueueObserved,
) {
	t.Helper()
	if after.status.String != "poison" {
		t.Fatalf("cross-tenant requeue status = %q, want poison", after.status.String)
	}
	if after.attempts != before.attempts {
		t.Fatalf("cross-tenant requeue attempts = %d, want %d", after.attempts, before.attempts)
	}
	if after.lockedUntil != before.lockedUntil {
		t.Fatalf("cross-tenant requeue locked_until = %+v, want %+v",
			after.lockedUntil, before.lockedUntil)
	}
	if after.lastError != before.lastError {
		t.Fatalf("cross-tenant requeue last_error = %+v, want %+v",
			after.lastError, before.lastError)
	}
	if !after.updatedAt.Equal(before.updatedAt) {
		t.Fatalf("cross-tenant requeue updated_at = %s, want %s", after.updatedAt, before.updatedAt)
	}
}

func requireWorkerEnqueueRequeueInactiveOrgDenied(t *testing.T, fx workerEnqueueRequeueFixture) {
	t.Helper()
	for _, state := range workerEnqueueOrgStates {
		orgID, agentID := workerEnqueueSeedOrg(fx.e, "requeue-"+state.name)
		state.mark(fx.e, orgID)
		rowID := workerEnqueueMustInsert(fx.e, workerEnqueueSeed{
			orgID: orgID, agentID: agentID, dedupeKey: "requeue-" + state.name,
			status: "poison", attempts: 8, availableAt: fx.oldAvailable,
		})
		if fx.e.callBool(workerEnqueueRequeueSQL, rowID, orgID) {
			t.Fatalf("requeue for %s org returned true", state.name)
		}
		if row := workerEnqueueRead(fx.e, rowID); !row.exists {
			t.Fatalf("requeue for %s org deleted the row, want preserved", state.name)
		}
	}
}

func requireWorkerEnqueueRequeueUnderHold(t *testing.T, fx workerEnqueueRequeueFixture) {
	t.Helper()
	orgID, agentID := workerEnqueueSeedOrg(fx.e, "requeue-held")
	workerEnqueueInsertHold(fx.e, orgID)
	heldPoison := workerEnqueueMustInsert(fx.e, workerEnqueueSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "requeue-held",
		status: "poison", attempts: 8, availableAt: fx.oldAvailable,
	})
	// Requeue is allowed under an active legal hold.
	if !fx.e.callBool(workerEnqueueRequeueSQL, heldPoison, orgID) {
		t.Fatal("requeue under legal hold returned false, want true")
	}
	if row := workerEnqueueRead(fx.e, heldPoison); row.status.String != "pending" {
		t.Fatalf("requeue under legal hold status = %q, want pending", row.status.String)
	}
}
