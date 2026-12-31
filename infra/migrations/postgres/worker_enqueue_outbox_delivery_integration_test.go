//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"

	"github.com/google/uuid"
)

type workerEnqueueDeliveryTimes struct {
	futureLease, past sql.NullTime
}

type workerEnqueueDeliveryFixture struct {
	e              *workerEnqueueEnv
	orgID, agentID string
	times          workerEnqueueDeliveryTimes
}

func TestWorkerEnqueueOutbox_BeginDeliveryAckAndInactiveCleanup(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "delivery")
	now := workerEnqueueNow(e)
	fx := workerEnqueueDeliveryFixture{
		e: e, orgID: orgID, agentID: agentID,
		times: workerEnqueueDeliveryTimes{
			futureLease: sql.NullTime{Time: now.Add(5 * time.Minute), Valid: true},
			past:        sql.NullTime{Time: now.Add(-time.Minute), Valid: true},
		},
	}
	inFlight := requireWorkerEnqueueBeginDeliveryFence(t, fx)
	requireWorkerEnqueueBeginDeliveryAdvisoryLock(t, fx, inFlight)
	requireWorkerEnqueueAckFence(t, fx)
	requireWorkerEnqueueAckUnderHold(t, fx)
	requireWorkerEnqueueInactiveOrgCleanup(t, fx)
	requireWorkerEnqueueHeldInactiveCleanup(t, fx)
}

func requireWorkerEnqueueBeginDeliveryFence(t *testing.T, fx workerEnqueueDeliveryFixture) string {
	t.Helper()
	e := fx.e
	inFlight := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "in-flight",
		status: "in_flight", attempts: 1, availableAt: fx.times.past, lockedUntil: fx.times.futureLease,
	})
	if !e.callBool(workerEnqueueBeginDeliverySQL, inFlight, fx.orgID, 1) {
		t.Fatal("begin_delivery correct fence returned false, want true")
	}
	for _, call := range []workerEnqueueFence{
		{name: "wrong attempts", taskID: inFlight, orgID: fx.orgID, attempts: 2},
		{name: "wrong org", taskID: inFlight, orgID: uuid.NewString(), attempts: 1},
		{name: "wrong task", taskID: uuid.NewString(), orgID: fx.orgID, attempts: 1},
	} {
		if e.callBool(workerEnqueueBeginDeliverySQL, call.taskID, call.orgID, call.attempts) {
			t.Fatalf("begin_delivery %s returned true, want false", call.name)
		}
	}
	pending := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "pending-begin",
		attempts: 1, availableAt: fx.times.past,
	})
	if e.callBool(workerEnqueueBeginDeliverySQL, pending, fx.orgID, 1) {
		t.Fatal("begin_delivery on pending row returned true")
	}
	return inFlight
}

func requireWorkerEnqueueBeginDeliveryAdvisoryLock(
	t *testing.T, fx workerEnqueueDeliveryFixture, taskID string,
) {
	t.Helper()
	// Advisory org lock serializes against org deletion: an exclusive holder
	// blocks begin_delivery with 55P03 under lock_timeout.
	fx.e.requireAdvisoryLockBlocked(workerEnqueueAdvisoryProbe{
		holderQuery: `SELECT pg_advisory_xact_lock(hashtext($1::text))`,
		holderArgs:  []any{fx.orgID},
		label:       "begin_delivery advisory lock",
		callQuery:   workerEnqueueBeginDeliverySQL,
		callArgs:    []any{taskID, fx.orgID, 1},
	})
}

func requireWorkerEnqueueAckFence(t *testing.T, fx workerEnqueueDeliveryFixture) {
	t.Helper()
	e := fx.e
	ackRow := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "ack-row",
		status: "in_flight", attempts: 2, availableAt: fx.times.past, lockedUntil: fx.times.futureLease,
	})
	requireWorkerEnqueueAckRejections(t, fx, ackRow)
	if !e.callBool(workerEnqueueAckSQL, ackRow, fx.orgID, 2) {
		t.Fatal("ack correct fence returned false, want true")
	}
	if row := workerEnqueueRead(e, ackRow); row.exists {
		t.Fatalf("acked row still exists: %+v", row)
	}
	requireWorkerEnqueueAckInactiveRejected(t, fx)
}

func requireWorkerEnqueueAckRejections(
	t *testing.T, fx workerEnqueueDeliveryFixture, ackRow string,
) {
	t.Helper()
	e := fx.e
	if e.callBool(workerEnqueueAckSQL, ackRow, fx.orgID, 1) {
		t.Fatal("ack wrong attempts returned true")
	}
	if e.callBool(workerEnqueueAckSQL, ackRow, uuid.NewString(), 2) {
		t.Fatal("ack wrong org returned true")
	}
	if e.callBool(workerEnqueueAckSQL, uuid.NewString(), fx.orgID, 2) {
		t.Fatal("ack wrong task returned true")
	}
}

func requireWorkerEnqueueAckInactiveRejected(t *testing.T, fx workerEnqueueDeliveryFixture) {
	t.Helper()
	e := fx.e
	poisonRow := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "ack-poison",
		status: "poison", attempts: 8, availableAt: fx.times.past,
	})
	if e.callBool(workerEnqueueAckSQL, poisonRow, fx.orgID, 8) {
		t.Fatal("ack on poison row returned true")
	}
	pendingAck := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "ack-pending",
		status: "pending", attempts: 1, availableAt: fx.times.past,
	})
	if e.callBool(workerEnqueueAckSQL, pendingAck, fx.orgID, 1) {
		t.Fatal("ack on pending row returned true")
	}
}

func requireWorkerEnqueueAckUnderHold(t *testing.T, fx workerEnqueueDeliveryFixture) {
	t.Helper()
	e := fx.e
	heldAck := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: fx.orgID, agentID: fx.agentID, dedupeKey: "ack-held",
		status: "in_flight", attempts: 1, availableAt: fx.times.past, lockedUntil: fx.times.futureLease,
	})
	// An active legal hold does not defer ack.
	workerEnqueueInsertHold(e, fx.orgID)
	if !e.callBool(workerEnqueueAckSQL, heldAck, fx.orgID, 1) {
		t.Fatal("ack under legal hold returned false, want true")
	}
	if row := workerEnqueueRead(e, heldAck); row.exists {
		t.Fatalf("acked row under legal hold still exists: %+v", row)
	}
}

func requireWorkerEnqueueInactiveOrgCleanup(t *testing.T, fx workerEnqueueDeliveryFixture) {
	t.Helper()
	for _, state := range workerEnqueueOrgStates {
		orgID, agentID := workerEnqueueSeedOrg(fx.e, "delivery-"+state.name)
		state.mark(fx.e, orgID)
		rowID := workerEnqueueMustInsert(fx.e, workerEnqueueSeed{
			orgID: orgID, agentID: agentID, dedupeKey: state.name + "-cleanup",
		})
		if fx.e.callBool(workerEnqueueBeginDeliverySQL, uuid.NewString(), orgID, 1) {
			t.Fatalf("begin_delivery for %s org returned true", state.name)
		}
		if row := workerEnqueueRead(fx.e, rowID); row.exists {
			t.Fatalf("%s-org outbox row survived begin_delivery cleanup: %+v", state.name, row)
		}
	}
}

func requireWorkerEnqueueHeldInactiveCleanup(t *testing.T, fx workerEnqueueDeliveryFixture) {
	t.Helper()
	e := fx.e
	orgID, agentID := workerEnqueueSeedOrg(e, "delivery-held-deleted")
	workerEnqueueMarkOrgDeleted(e, orgID)
	workerEnqueueInsertHold(e, orgID)
	heldRow := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "held-inactive",
	})
	// An active legal hold defers inactive-org cleanup: begin_delivery returns
	// FALSE and leaves the rows in place until the hold clears.
	if e.callBool(workerEnqueueBeginDeliverySQL, uuid.NewString(), orgID, 1) {
		t.Fatal("begin_delivery for held inactive org returned true")
	}
	if row := workerEnqueueRead(e, heldRow); !row.exists {
		t.Fatal("held inactive-org outbox row was deleted under active legal hold")
	}
	workerEnqueueClearHold(e, orgID)
	if e.callBool(workerEnqueueBeginDeliverySQL, uuid.NewString(), orgID, 1) {
		t.Fatal("begin_delivery for cleared inactive org returned true")
	}
	if row := workerEnqueueRead(e, heldRow); row.exists {
		t.Fatalf("cleared inactive-org outbox row survived begin_delivery cleanup: %+v", row)
	}
}
