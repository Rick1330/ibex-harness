//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

type workerEnqueueEligibilityTimes struct {
	past, future, pastLease, futureLease sql.NullTime
}

type workerEnqueueEligibilityTenants struct {
	main, deleted, cancelled workerEnqueueTenant
}

type workerEnqueueEligibleRows struct {
	pendingPast, failedPast, expiredInFlight string
	pendingFuture, activeInFlight, poisonRow string
	maxAttemptsPending, expiredMaxInFlight   string
	deletedOrgRow, cancelledOrgRow           string
}

type workerEnqueueAttemptExpectation struct {
	id       string
	attempts int
}

type workerEnqueueSkippedRow struct {
	id       string
	status   string
	attempts int
}

type workerEnqueueLeaseWindow struct {
	before, after time.Time
}

type workerEnqueueClaimedCheck struct {
	tenant  workerEnqueueTenant
	claimed map[string]workerEnqueueClaimResult
	lease   workerEnqueueLeaseWindow
}

type workerEnqueueClaimedRowCheck struct {
	id     string
	result workerEnqueueClaimResult
	tenant workerEnqueueTenant
	lease  workerEnqueueLeaseWindow
}

type workerEnqueueOrderingWindow struct {
	t0, t1 sql.NullTime
}

type workerEnqueueOrderingSeed struct {
	tenant workerEnqueueTenant
	window workerEnqueueOrderingWindow
}

type workerEnqueueMaxClaim struct {
	tenant workerEnqueueTenant
	t0     sql.NullTime
}

type workerEnqueueTxClaim struct {
	want  []string
	label string
}

func (rows workerEnqueueEligibleRows) wantIDs() map[string]bool {
	return map[string]bool{
		rows.pendingPast:     true,
		rows.failedPast:      true,
		rows.expiredInFlight: true,
	}
}

func (rows workerEnqueueEligibleRows) attempts() []workerEnqueueAttemptExpectation {
	return []workerEnqueueAttemptExpectation{
		{id: rows.pendingPast, attempts: 1},
		{id: rows.failedPast, attempts: 3},
		{id: rows.expiredInFlight, attempts: 4},
	}
}

func (rows workerEnqueueEligibleRows) skipped() []workerEnqueueSkippedRow {
	return []workerEnqueueSkippedRow{
		{id: rows.pendingFuture, status: "pending", attempts: 0},
		{id: rows.activeInFlight, status: "in_flight", attempts: 1},
		{id: rows.poisonRow, status: "poison", attempts: 8},
		{id: rows.maxAttemptsPending, status: "pending", attempts: 8},
		{id: rows.deletedOrgRow, status: "pending", attempts: 0},
		{id: rows.cancelledOrgRow, status: "pending", attempts: 0},
	}
}

func TestWorkerEnqueueOutbox_ClaimEligibility(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	tenants := seedWorkerEnqueueEligibilityTenants(e)
	times := newWorkerEnqueueEligibilityTimes(e)
	rows := seedWorkerEnqueueEligibleRows(e, tenants, times)
	beforeClaim := workerEnqueueNow(e)
	claimed := e.claim(workerEnqueueClaimWindow{limit: 10, leaseSeconds: 60})
	afterClaim := workerEnqueueNow(e)
	byID := workerEnqueueClaimByTask(claimed)
	requireWorkerEnqueueClaimedSet(t, byID, rows.wantIDs())
	if _, ok := byID[rows.expiredMaxInFlight]; ok {
		t.Fatalf("claim returned attempt-ceiling row %s", rows.expiredMaxInFlight)
	}
	requireWorkerEnqueueClaimAttempts(t, byID, rows.attempts())
	requireWorkerEnqueueClaimedRows(t, e, workerEnqueueClaimedCheck{
		tenant:  tenants.main,
		claimed: byID,
		lease:   workerEnqueueLeaseWindow{before: beforeClaim, after: afterClaim},
	})
	requireWorkerEnqueueSweptRow(t, e, rows.expiredMaxInFlight)
	requireWorkerEnqueueSkippedRows(t, e, rows.skipped())
}

func seedWorkerEnqueueEligibilityTenants(e *workerEnqueueEnv) workerEnqueueEligibilityTenants {
	orgMain, agentMain := workerEnqueueSeedOrg(e, "claim-main")
	orgDeleted, agentDeleted := workerEnqueueSeedOrg(e, "claim-deleted")
	workerEnqueueMarkOrgDeleted(e, orgDeleted)
	orgCancelled, agentCancelled := workerEnqueueSeedOrg(e, "claim-cancelled")
	workerEnqueueMarkOrgCancelled(e, orgCancelled)
	return workerEnqueueEligibilityTenants{
		main:      workerEnqueueTenant{orgID: orgMain, agentID: agentMain},
		deleted:   workerEnqueueTenant{orgID: orgDeleted, agentID: agentDeleted},
		cancelled: workerEnqueueTenant{orgID: orgCancelled, agentID: agentCancelled},
	}
}

func newWorkerEnqueueEligibilityTimes(e *workerEnqueueEnv) workerEnqueueEligibilityTimes {
	now := workerEnqueueNow(e)
	return workerEnqueueEligibilityTimes{
		past:        sql.NullTime{Time: now.Add(-5 * time.Minute), Valid: true},
		future:      sql.NullTime{Time: now.Add(10 * time.Minute), Valid: true},
		pastLease:   sql.NullTime{Time: now.Add(-1 * time.Minute), Valid: true},
		futureLease: sql.NullTime{Time: now.Add(5 * time.Minute), Valid: true},
	}
}

func seedWorkerEnqueueEligibleRows(
	e *workerEnqueueEnv, tenants workerEnqueueEligibilityTenants, times workerEnqueueEligibilityTimes,
) workerEnqueueEligibleRows {
	main := tenants.main
	return workerEnqueueEligibleRows{
		pendingPast: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "pending-past",
			payload: `{"kind":"pending"}`, availableAt: times.past,
		}),
		failedPast: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "failed-past",
			status: "failed", attempts: 2, availableAt: times.past,
			lastError: sql.NullString{String: "previous", Valid: true},
		}),
		expiredInFlight: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "expired-in-flight",
			status: "in_flight", attempts: 3, availableAt: times.past, lockedUntil: times.pastLease,
		}),
		pendingFuture: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "pending-future",
			availableAt: times.future,
		}),
		activeInFlight: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "active-in-flight",
			status: "in_flight", attempts: 1, availableAt: times.past, lockedUntil: times.futureLease,
		}),
		poisonRow: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "poison-row",
			status: "poison", attempts: 8, availableAt: times.past,
		}),
		maxAttemptsPending: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "max-attempts-pending",
			status: "pending", attempts: 8, availableAt: times.past,
		}),
		expiredMaxInFlight: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: main.orgID, agentID: main.agentID, dedupeKey: "expired-max-in-flight",
			status: "in_flight", attempts: 8, availableAt: times.past, lockedUntil: times.pastLease,
		}),
		deletedOrgRow: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: tenants.deleted.orgID, agentID: tenants.deleted.agentID, dedupeKey: "deleted-org",
			availableAt: times.past,
		}),
		cancelledOrgRow: workerEnqueueMustInsert(e, workerEnqueueSeed{
			orgID: tenants.cancelled.orgID, agentID: tenants.cancelled.agentID, dedupeKey: "cancelled-org",
			availableAt: times.past,
		}),
	}
}

func requireWorkerEnqueueClaimedSet(
	t *testing.T, byID map[string]workerEnqueueClaimResult, wantIDs map[string]bool,
) {
	t.Helper()
	if len(byID) != len(wantIDs) {
		t.Fatalf("claim returned %d rows %v, want %d rows", len(byID), byID, len(wantIDs))
	}
	for id := range wantIDs {
		if _, ok := byID[id]; !ok {
			t.Fatalf("claim missing eligible row %s; got %v", id, byID)
		}
	}
}

func requireWorkerEnqueueClaimAttempts(
	t *testing.T, byID map[string]workerEnqueueClaimResult, wants []workerEnqueueAttemptExpectation,
) {
	t.Helper()
	for _, want := range wants {
		if got := byID[want.id].attempts; got != want.attempts {
			t.Fatalf("%s claim attempts = %d, want %d", want.id, got, want.attempts)
		}
	}
}

func requireWorkerEnqueueClaimedRows(
	t *testing.T, e *workerEnqueueEnv, check workerEnqueueClaimedCheck,
) {
	for id, result := range check.claimed {
		requireWorkerEnqueueClaimedRow(t, e, workerEnqueueClaimedRowCheck{
			id: id, result: result, tenant: check.tenant, lease: check.lease,
		})
	}
}

func requireWorkerEnqueueClaimedRow(
	t *testing.T, e *workerEnqueueEnv, check workerEnqueueClaimedRowCheck,
) {
	t.Helper()
	row := workerEnqueueRead(e, check.id)
	requireWorkerEnqueueClaimedState(t, check.id, row)
	requireWorkerEnqueueClaimedLease(t, check.id, row.lockedUntil, check.lease)
	requireWorkerEnqueueClaimedIdentity(t, check.id, check.result, check.tenant)
	requireWorkerEnqueueClaimedPayload(t, check.id, check.result, row)
}
