//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

type workerEnqueuePruneFixture struct {
	e                      *workerEnqueueEnv
	orgUnheld, agentUnheld string
	orgHeld, agentHeld     string
	now                    time.Time
}

type workerEnqueuePruneRows struct {
	pruneOld, pruneRecent, failedOld string
	pruneHeld, prune45, prune61      string
}

type workerEnqueueRowLabel struct {
	label, id string
}

type workerEnqueueSurvivorSet struct {
	step   string
	labels []workerEnqueueRowLabel
}

func (fx workerEnqueuePruneFixture) daysAgo(days int) sql.NullTime {
	return sql.NullTime{Time: fx.now.Add(-time.Duration(days) * 24 * time.Hour), Valid: true}
}

func TestWorkerEnqueueOutbox_PrunePoison(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgUnheld, agentUnheld := workerEnqueueSeedOrg(e, "prune-unheld")
	orgHeld, agentHeld := workerEnqueueSeedOrg(e, "prune-held")
	workerEnqueueInsertHold(e, orgHeld)
	fx := workerEnqueuePruneFixture{
		e: e, orgUnheld: orgUnheld, agentUnheld: agentUnheld,
		orgHeld: orgHeld, agentHeld: agentHeld, now: workerEnqueueNow(e),
	}
	rows := seedWorkerEnqueuePruneRows(fx)
	requireWorkerEnqueueStrictCutoffPrune(t, fx, rows)
	requireWorkerEnqueueFloorClampedPrune(t, fx, rows)
	requireWorkerEnqueuePostHoldPrune(t, fx, rows)
	requireWorkerEnqueuePruneReleasesDedupeKey(t, fx)
	lockTask := requireWorkerEnqueuePruneSweepLock(t, fx)
	requireWorkerEnqueuePruneAfterLockRelease(t, fx, lockTask)
}

func seedWorkerEnqueuePruneRows(fx workerEnqueuePruneFixture) workerEnqueuePruneRows {
	e := fx.e
	return workerEnqueuePruneRows{
		pruneOld: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-old",
			status: "poison", attempts: 8, updatedAt: fx.daysAgo(31),
		}),
		pruneRecent: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-recent",
			status: "poison", attempts: 8, updatedAt: fx.daysAgo(29),
		}),
		failedOld: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-failed",
			status: "failed", attempts: 2, updatedAt: fx.daysAgo(31),
		}),
		pruneHeld: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgHeld, agentID: fx.agentHeld, dedupeKey: "prune-held",
			status: "poison", attempts: 8, updatedAt: fx.daysAgo(31),
		}),
		prune45: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-45",
			status: "poison", attempts: 8, updatedAt: fx.daysAgo(45),
		}),
		prune61: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-61",
			status: "poison", attempts: 8, updatedAt: fx.daysAgo(61),
		}),
	}
}

func requireWorkerEnqueueStrictCutoffPrune(
	t *testing.T, fx workerEnqueuePruneFixture, rows workerEnqueuePruneRows,
) {
	t.Helper()
	// A cutoff 60 days ago is stricter than the 30-day floor: only the 61-day
	// row is older than it.
	if got := fx.e.callInt(workerEnqueuePruneSQL, fx.now.Add(-60*24*time.Hour)); got != 1 {
		t.Fatalf("strict-cutoff prune deleted %d rows, want 1", got)
	}
	requireWorkerEnqueueRowAbsent(t, fx.e, workerEnqueueRowLabel{label: "61-day", id: rows.prune61})
	requireWorkerEnqueueRowsPresent(t, fx.e, workerEnqueueSurvivorSet{
		step: "strict-cutoff",
		labels: []workerEnqueueRowLabel{
			{label: "31-day", id: rows.pruneOld},
			{label: "29-day", id: rows.pruneRecent},
			{label: "failed", id: rows.failedOld},
			{label: "held", id: rows.pruneHeld},
			{label: "45-day", id: rows.prune45},
		},
	})
}

func requireWorkerEnqueueFloorClampedPrune(
	t *testing.T, fx workerEnqueuePruneFixture, rows workerEnqueuePruneRows,
) {
	t.Helper()
	// A caller passing a recent cutoff cannot beat the 30-day floor: the 31-day
	// and 45-day unheld poison rows go, the 29-day and held rows stay.
	if got := fx.e.callInt(workerEnqueuePruneSQL, fx.now.Add(-time.Hour)); got != 2 {
		t.Fatalf("floor-clamped prune deleted %d rows, want 2", got)
	}
	requireWorkerEnqueueRowAbsent(t, fx.e, workerEnqueueRowLabel{label: "31-day", id: rows.pruneOld})
	requireWorkerEnqueueRowAbsent(t, fx.e, workerEnqueueRowLabel{label: "45-day", id: rows.prune45})
	requireWorkerEnqueueRowsPresent(t, fx.e, workerEnqueueSurvivorSet{
		step: "floor-clamped",
		labels: []workerEnqueueRowLabel{
			{label: "29-day", id: rows.pruneRecent},
			{label: "failed", id: rows.failedOld},
			{label: "held", id: rows.pruneHeld},
		},
	})
}

func requireWorkerEnqueuePostHoldPrune(
	t *testing.T, fx workerEnqueuePruneFixture, rows workerEnqueuePruneRows,
) {
	t.Helper()
	// Clearing the hold makes the held poison row eligible on the next sweep.
	workerEnqueueClearHold(fx.e, fx.orgHeld)
	if got := fx.e.callInt(workerEnqueuePruneSQL, fx.now); got != 1 {
		t.Fatalf("post-hold-clear prune deleted %d rows, want 1", got)
	}
	requireWorkerEnqueueRowAbsent(t, fx.e, workerEnqueueRowLabel{label: "held", id: rows.pruneHeld})
}

func requireWorkerEnqueueRowAbsent(t *testing.T, e *workerEnqueueEnv, row workerEnqueueRowLabel) {
	t.Helper()
	if got := workerEnqueueRead(e, row.id); got.exists {
		t.Fatalf("%s row %s survived prune", row.label, row.id)
	}
}

func requireWorkerEnqueueRowsPresent(
	t *testing.T, e *workerEnqueueEnv, survivors workerEnqueueSurvivorSet,
) {
	t.Helper()
	for _, row := range survivors.labels {
		if got := workerEnqueueRead(e, row.id); !got.exists {
			t.Fatalf("%s row %s was deleted by %s prune", row.label, row.id, survivors.step)
		}
	}
}

func requireWorkerEnqueuePruneReleasesDedupeKey(t *testing.T, fx workerEnqueuePruneFixture) {
	t.Helper()
	// Prune deletes the row, which releases the replay key.
	_, err := workerEnqueueInsert(fx.e, workerEnqueueSeed{
		orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-old",
		status: "pending", attempts: 0,
	})
	if err != nil {
		t.Fatalf("insert after prune with released dedupe key: %v", err)
	}
}

func requireWorkerEnqueuePruneSweepLock(
	t *testing.T, fx workerEnqueuePruneFixture,
) string {
	t.Helper()
	lockTask := workerEnqueueMustInsert(fx.e, workerEnqueueSeed{
		orgID: fx.orgUnheld, agentID: fx.agentUnheld, dedupeKey: "prune-lock",
		status: "poison", attempts: 8, updatedAt: fx.daysAgo(31),
	})
	// Retention shares the legal-hold creation advisory lock.
	fx.e.requireAdvisoryLockBlocked(workerEnqueueAdvisoryProbe{
		holderQuery: `SELECT pg_advisory_xact_lock(hashtext('ibex_core.retention_sweep'))`,
		label:       "prune_poison shared lock vs exclusive hold lock",
		callQuery:   workerEnqueuePruneSQL,
		callArgs:    []any{fx.now},
	})
	return lockTask
}

func requireWorkerEnqueuePruneAfterLockRelease(
	t *testing.T, fx workerEnqueuePruneFixture, lockTask string,
) {
	t.Helper()
	if got := fx.e.callInt(workerEnqueuePruneSQL, fx.now); got != 1 {
		t.Fatalf("prune after lock release deleted %d rows, want 1", got)
	}
	requireWorkerEnqueueRowAbsent(t, fx.e, workerEnqueueRowLabel{label: "lock-target", id: lockTask})
}
