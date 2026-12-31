//go:build integration

package postgres

import (
	"database/sql"
	"testing"
	"time"
)

const (
	workerEnqueueOrderTaskA = "00000000-0000-0000-0000-000000000001"
	workerEnqueueOrderTaskB = "00000000-0000-0000-0000-000000000002"
	workerEnqueueOrderTaskC = "00000000-0000-0000-0000-000000000000"
	workerEnqueueOrderTaskD = "00000000-0000-0000-0000-000000000003"
)

func TestWorkerEnqueueOutbox_ClaimOrderingAndLimit(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgID, agentID := workerEnqueueSeedOrg(e, "claim-order")
	now := workerEnqueueNow(e)
	window := workerEnqueueOrderingWindow{
		t0: sql.NullTime{Time: now.Add(-10 * time.Minute), Valid: true},
		t1: sql.NullTime{Time: now.Add(-9 * time.Minute), Valid: true},
	}
	tenant := workerEnqueueTenant{orgID: orgID, agentID: agentID}
	seedWorkerEnqueueOrderingRows(e, workerEnqueueOrderingSeed{tenant: tenant, window: window})
	requireWorkerEnqueueOrderedClaims(t, e)
	requireWorkerEnqueueMaxBoundaryClaim(t, e, workerEnqueueMaxClaim{tenant: tenant, t0: window.t0})
}

func seedWorkerEnqueueOrderingRows(e *workerEnqueueEnv, ordering workerEnqueueOrderingSeed) {
	seeds := []workerEnqueueSeed{
		{taskID: workerEnqueueOrderTaskA, orgID: ordering.tenant.orgID, agentID: ordering.tenant.agentID,
			dedupeKey: "order-a", availableAt: ordering.window.t0, createdAt: ordering.window.t0},
		{taskID: workerEnqueueOrderTaskB, orgID: ordering.tenant.orgID, agentID: ordering.tenant.agentID,
			dedupeKey: "order-b", availableAt: ordering.window.t0, createdAt: ordering.window.t0},
		{taskID: workerEnqueueOrderTaskC, orgID: ordering.tenant.orgID, agentID: ordering.tenant.agentID,
			dedupeKey: "order-c", availableAt: ordering.window.t0, createdAt: ordering.window.t1},
		{taskID: workerEnqueueOrderTaskD, orgID: ordering.tenant.orgID, agentID: ordering.tenant.agentID,
			dedupeKey: "order-d", availableAt: ordering.window.t1, createdAt: ordering.window.t0},
	}
	for _, seed := range seeds {
		workerEnqueueMustInsert(e, seed)
	}
}

func requireWorkerEnqueueOrderedClaims(t *testing.T, e *workerEnqueueEnv) {
	t.Helper()
	first := e.claim(workerEnqueueClaimWindow{limit: 2, leaseSeconds: 60})
	requireWorkerEnqueueClaimOrder(t, first, []string{workerEnqueueOrderTaskA, workerEnqueueOrderTaskB},
		"first limited claim")
	second := e.claim(workerEnqueueClaimWindow{limit: 2, leaseSeconds: 60})
	requireWorkerEnqueueClaimOrder(t, second, []string{workerEnqueueOrderTaskC, workerEnqueueOrderTaskD},
		"second limited claim")
}

func requireWorkerEnqueueMaxBoundaryClaim(
	t *testing.T, e *workerEnqueueEnv, claim workerEnqueueMaxClaim,
) {
	t.Helper()
	leaseTask := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: claim.tenant.orgID, agentID: claim.tenant.agentID, dedupeKey: "lease-max",
		availableAt: claim.t0, createdAt: claim.t0,
	})
	beforeLease := workerEnqueueNow(e)
	maxClaimed := e.claim(workerEnqueueClaimWindow{limit: 64, leaseSeconds: 3600})
	requireWorkerEnqueueClaimOrder(t, maxClaimed, []string{leaseTask}, "max-boundary claim")
	row := workerEnqueueRead(e, leaseTask)
	if !row.lockedUntil.Valid {
		t.Fatal("max-boundary claim left locked_until NULL")
	}
	requireWorkerEnqueueNearTime(t, workerEnqueueNearTime{
		label: "max-boundary lease", got: row.lockedUntil.Time,
		reference: beforeLease.Add(3600 * time.Second), slack: 15 * time.Second,
	})
}
