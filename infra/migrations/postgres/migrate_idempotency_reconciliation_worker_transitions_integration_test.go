//go:build integration

package postgres

import (
	"database/sql"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

const (
	reconcileRetrySQL = `SELECT ibex_core.idempotency_reconcile_retry($1::uuid, $2::uuid, $3::bigint, $4::timestamptz, $5::text)`

	reconcileFailTerminalSQL = `SELECT ibex_core.idempotency_reconcile_fail_terminal($1::uuid, $2::uuid, $3::bigint, $4::text, $5::text)`

	reconcileFinalizeSQL = `SELECT ibex_core.idempotency_reconcile_finalize($1::uuid, $2::uuid, $3::bigint, $4::integer, $5::bytea)`
)

func TestIdempotencyReconciliationWorker_ClaimTransitions(t *testing.T) {
	t.Run("eligibility", testClaimEligibility)
	t.Run("management scope", testClaimManagementScope)
	t.Run("held org becomes eligible", testClaimHeldOrgBecomesEligible)
	t.Run("deterministic ordering", testClaimOrdering)
}

type claimEligibilityFixture struct {
	expiredClaimedID    string
	dueReconcilingID    string
	maxAttemptsID       string
	managementID        string
	activeLeaseID       string
	futureReconcilingID string
	activeClaimedID     string
	unregisteredID      string
	legacyID            string
	heldID              string
	inactiveID          string
	cancelledID         string
	clearedID           string
	dueTime             time.Time
}

func seedClaimEligibleMainRows(e *reconcileEnv, fx *claimEligibilityFixture, orgID, agentID string) {
	e.t.Helper()
	memOp := sql.NullString{String: "memory.create", Valid: true}
	pastLease := sql.NullTime{Time: time.Now().Add(-5 * time.Minute), Valid: true}
	fx.dueTime = time.Now().Add(-2 * time.Minute)
	fx.expiredClaimedID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed", leaseExpiresAt: pastLease,
		operationScope: memOp, reconcileLastError: sql.NullString{String: "stale", Valid: true},
	})
	fx.dueReconcilingID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling", operationScope: memOp,
		reconcileAttempts: 2, reconcileReason: sql.NullString{String: "hook_retry", Valid: true},
		reconcileNextAttemptAt: sql.NullTime{Time: fx.dueTime, Valid: true},
		reconcileLastError:     sql.NullString{String: "timeout", Valid: true},
		version:                7,
	})
	fx.maxAttemptsID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling", operationScope: memOp,
		reconcileAttempts: 10, reconcileReason: sql.NullString{String: "max", Valid: true},
		reconcileNextAttemptAt: sql.NullTime{Time: time.Now().Add(-30 * time.Second), Valid: true},
		version:                2,
	})
}

func seedClaimIneligibleMainRows(e *reconcileEnv, fx *claimEligibilityFixture, orgID, agentID string) {
	e.t.Helper()
	memOp := sql.NullString{String: "memory.create", Valid: true}
	mgmtOp := sql.NullString{String: "management.agent.mutation", Valid: true}
	pastLease := sql.NullTime{Time: time.Now().Add(-5 * time.Minute), Valid: true}
	fx.managementID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling", operationScope: mgmtOp,
		reconcileAttempts:       1,
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		version:                 3,
	})
	fx.activeLeaseID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling", operationScope: memOp,
		reconcileAttempts:       1,
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(10 * time.Minute), Valid: true},
		version:                 4,
	})
	fx.futureReconcilingID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling", operationScope: memOp,
		reconcileAttempts:      1,
		reconcileNextAttemptAt: sql.NullTime{Time: time.Now().Add(10 * time.Minute), Valid: true},
		version:                5,
	})
	fx.activeClaimedID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed", operationScope: memOp,
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(10 * time.Minute), Valid: true},
		version:        6,
	})
	fx.unregisteredID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed", operationScope: sql.NullString{String: "chat.completion", Valid: true},
		leaseExpiresAt: pastLease, version: 7,
	})
	fx.legacyID = e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed", operationScope: sql.NullString{},
		leaseExpiresAt: pastLease, version: 8,
	})
}

func seedClaimVariantOrgRows(e *reconcileEnv, fx *claimEligibilityFixture) {
	e.t.Helper()
	memOp := sql.NullString{String: "memory.create", Valid: true}
	pastLease := sql.NullTime{Time: time.Now().Add(-5 * time.Minute), Valid: true}
	heldOrgID, heldAgentID := e.seedOrg("claim-held")
	e.insertHold(heldOrgID)
	inactiveOrgID, inactiveAgentID := e.seedOrg("claim-inactive")
	e.markDeleted(inactiveOrgID)
	cancelledOrgID, cancelledAgentID := e.seedOrg("claim-cancelled")
	e.markCancelled(cancelledOrgID)
	clearedOrgID, clearedAgentID := e.seedOrg("claim-cleared")
	e.insertHold(clearedOrgID)
	e.clearHold(clearedOrgID)

	fx.heldID = e.insert(reconcileLedgerSeed{
		orgID: heldOrgID, agentID: heldAgentID, state: "claimed", leaseExpiresAt: pastLease,
		operationScope: memOp, version: 9,
	})
	fx.inactiveID = e.insert(reconcileLedgerSeed{
		orgID: inactiveOrgID, agentID: inactiveAgentID, state: "claimed", leaseExpiresAt: pastLease,
		operationScope: memOp, version: 10,
	})
	fx.cancelledID = e.insert(reconcileLedgerSeed{
		orgID: cancelledOrgID, agentID: cancelledAgentID, state: "claimed", leaseExpiresAt: pastLease,
		operationScope: memOp, version: 11,
	})
	fx.clearedID = e.insert(reconcileLedgerSeed{
		orgID: clearedOrgID, agentID: clearedAgentID, state: "claimed", leaseExpiresAt: pastLease,
		operationScope: memOp, version: 12,
	})
}

func testClaimEligibility(t *testing.T) {
	e := newReconcileEnv(t)
	var fx claimEligibilityFixture
	orgID, agentID := e.seedOrg("claim-main")
	seedClaimEligibleMainRows(e, &fx, orgID, agentID)
	seedClaimIneligibleMainRows(e, &fx, orgID, agentID)
	seedClaimVariantOrgRows(e, &fx)

	beforeClaim := e.now()
	claimed := e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	})
	afterClaim := e.now()

	gotIDs := claimResultsByID(claimed)
	wantIDs := map[string]bool{
		fx.expiredClaimedID: true,
		fx.dueReconcilingID: true,
		fx.maxAttemptsID:    true,
		fx.clearedID:        true,
	}
	requireClaimedIDSet(e, gotIDs, wantIDs)

	window := reconcileClaimWindow{before: beforeClaim, after: afterClaim}
	requireExpiredClaimTransitioned(e, fx.expiredClaimedID, window)
	requireDueReconcilingTransitioned(e, dueReconcilingExpectation{
		got: gotIDs[fx.dueReconcilingID], id: fx.dueReconcilingID,
		wantNext: fx.dueTime, window: window,
	})
	requireMaxAttemptsCapped(e, gotIDs[fx.maxAttemptsID], fx.maxAttemptsID)
	requireSkippedRowsUnchanged(e, skippedRowExpectations{ids: map[string]reconcileLedgerExpected{
		fx.managementID:        {state: "reconciling", version: 3, attempts: 1},
		fx.activeLeaseID:       {state: "reconciling", version: 4, attempts: 1},
		fx.futureReconcilingID: {state: "reconciling", version: 5, attempts: 1},
		fx.activeClaimedID:     {state: "claimed", version: 6, attempts: 0},
		fx.unregisteredID:      {state: "claimed", version: 7, attempts: 0},
		fx.legacyID:            {state: "claimed", version: 8, attempts: 0},
		fx.heldID:              {state: "claimed", version: 9, attempts: 0},
		fx.inactiveID:          {state: "claimed", version: 10, attempts: 0},
		fx.cancelledID:         {state: "claimed", version: 11, attempts: 0},
	}})
	requireClaimPresent(e, gotIDs, fx.clearedID)
}

func testClaimManagementScope(t *testing.T) {
	e := newReconcileEnv(t)
	orgID, agentID := e.seedOrg("claim-management")
	id := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:          sql.NullString{String: "management.agent.mutation", Valid: true},
		reconcileAttempts:       1,
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		version:                 3,
	})
	claimed := e.claim(reconcileClaimSpec{
		operations: []string{"management.agent.mutation"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	})
	requireClaimedOnly(e, claimed, id, "management-scope")
	if claimed[0].version != 4 {
		t.Fatalf("management-scope transition = %+v, want version 4", claimed[0])
	}
	if claimed[0].reconcileAttempts != 2 {
		t.Fatalf("management-scope transition = %+v, want attempts 2", claimed[0])
	}
}

func testClaimHeldOrgBecomesEligible(t *testing.T) {
	e := newReconcileEnv(t)
	orgID, agentID := e.seedOrg("claim-held")
	e.insertHold(orgID)
	id := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(-5 * time.Minute), Valid: true},
		operationScope: sql.NullString{String: "memory.create", Valid: true},
		version:        9,
	})
	claimed := e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	})
	requireNoClaimedRows(e, claimed, "held org")
	e.clearHold(orgID)
	afterClear := e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	})
	requireClaimedOnly(e, afterClear, id, "claim after hold clear")
}

func testClaimOrdering(t *testing.T) {
	e := newReconcileEnv(t)
	orgID, agentID := e.seedOrg("claim-order")
	memOp := sql.NullString{String: "memory.create", Valid: true}
	earlyID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "order-early", state: "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(-10 * time.Minute), Valid: true},
		operationScope: memOp,
	})
	lateID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, dedupeKey: "order-late", state: "claimed",
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(-time.Minute), Valid: true},
		operationScope: memOp,
	})
	first := e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 1, leaseSeconds: 60, maxAttempts: 5,
	})
	requireClaimedOnly(e, first, earlyID, "first limited")
	second := e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 1, leaseSeconds: 60, maxAttempts: 5,
	})
	requireClaimedOnly(e, second, lateID, "second limited")
}

func claimResultsByID(results []reconcileClaimResult) map[string]reconcileClaimResult {
	out := make(map[string]reconcileClaimResult, len(results))
	for _, row := range results {
		out[row.id] = row
	}
	return out
}

func requireClaimedIDSet(
	e *reconcileEnv, gotIDs map[string]reconcileClaimResult, wantIDs map[string]bool,
) {
	e.t.Helper()
	if len(gotIDs) != len(wantIDs) {
		e.t.Fatalf("claim returned %d rows, want %d: %v", len(gotIDs), len(wantIDs), gotIDs)
	}
	for id := range wantIDs {
		requireClaimPresent(e, gotIDs, id)
	}
	for id := range gotIDs {
		requireNoUnexpectedClaim(e, gotIDs, wantIDs, id)
	}
}

func requireClaimPresent(e *reconcileEnv, gotIDs map[string]reconcileClaimResult, id string) {
	e.t.Helper()
	if _, ok := gotIDs[id]; !ok {
		e.t.Fatalf("claim did not return expected row %s; got %v", id, gotIDs)
	}
}

func requireNoUnexpectedClaim(
	e *reconcileEnv, gotIDs map[string]reconcileClaimResult, wantIDs map[string]bool, id string,
) {
	e.t.Helper()
	if !wantIDs[id] {
		e.t.Fatalf("claim returned ineligible row %s", id)
	}
}

func requireClaimedOnly(
	e *reconcileEnv, claimed []reconcileClaimResult, wantID, label string,
) {
	e.t.Helper()
	if len(claimed) != 1 {
		e.t.Fatalf("%s claim = %v, want only %s", label, claimed, wantID)
	}
	if claimed[0].id != wantID {
		e.t.Fatalf("%s claim = %v, want only %s", label, claimed, wantID)
	}
}

func requireNoClaimedRows(e *reconcileEnv, claimed []reconcileClaimResult, label string) {
	e.t.Helper()
	if len(claimed) != 0 {
		e.t.Fatalf("%s claim = %v, want none", label, claimed)
	}
}

type reconcileClaimWindow struct {
	before time.Time
	after  time.Time
}

type ledgerRowExpectation struct {
	id      string
	state   string
	version int64
}

func requireRowStateVersion(e *reconcileEnv, row reconcileLedgerObserved, expect ledgerRowExpectation) {
	e.t.Helper()
	if !row.exists {
		e.t.Fatalf("%s row missing: %+v", expect.id, row)
	}
	if row.state != expect.state {
		e.t.Fatalf("%s row state = %s, want %s", expect.id, row.state, expect.state)
	}
	if row.version != expect.version {
		e.t.Fatalf("%s row version = %d, want %d", expect.id, row.version, expect.version)
	}
}

func requireNullStringEquals(e *reconcileEnv, label string, got sql.NullString, want string) {
	e.t.Helper()
	if !got.Valid {
		e.t.Fatalf("%s is NULL, want %s", label, want)
	}
	if got.String != want {
		e.t.Fatalf("%s = %q, want %s", label, got.String, want)
	}
}

func requireNullStringEmpty(e *reconcileEnv, label string, got sql.NullString) {
	e.t.Helper()
	if got.Valid {
		e.t.Fatalf("%s = %q, want NULL", label, got.String)
	}
}

func requireNullTimeEmpty(e *reconcileEnv, label string, got sql.NullTime) {
	e.t.Helper()
	if got.Valid {
		e.t.Fatalf("%s = %v, want NULL", label, got.Time)
	}
}

func requireIntValue(e *reconcileEnv, label string, got, want int) {
	e.t.Helper()
	if got != want {
		e.t.Fatalf("%s = %d, want %d", label, got, want)
	}
}

func requireLeaseExpiresAboutSixtySeconds(
	e *reconcileEnv, label string, row reconcileLedgerObserved, before time.Time,
) {
	e.t.Helper()
	if !row.reconcileLeaseExpiresAt.Valid {
		e.t.Fatalf("%s reconcile_lease_expires_at is NULL, want set", label)
	}
	delta := row.reconcileLeaseExpiresAt.Time.Sub(before)
	if delta < 45*time.Second {
		e.t.Fatalf("%s lease delta = %s, want about 60s", label, delta)
	}
	if delta > 75*time.Second {
		e.t.Fatalf("%s lease delta = %s, want about 60s", label, delta)
	}
}

func requireExpiredClaimTransitioned(
	e *reconcileEnv, id string, window reconcileClaimWindow,
) {
	e.t.Helper()
	row := e.read(id)
	requireRowStateVersion(e, row, ledgerRowExpectation{id: id, state: "reconciling", version: 2})
	requireNullTimeEmpty(e, "expired claimed lease_expires_at", row.leaseExpiresAt)
	requireNullStringEquals(e, "expired claimed reconcile_reason", row.reconcileReason, "lease_expired")
	requireIntValue(e, "expired claimed reconcile_attempts", row.reconcileAttempts, 1)
	if !row.reconcileNextAttemptAt.Valid {
		e.t.Fatal("expired claimed reconcile_next_attempt_at is NULL, want set")
	}
	requireNearNow(e.t, nearNowExpectation{
		label: "expired claimed reconcile_next_attempt_at", got: row.reconcileNextAttemptAt.Time,
		reference: window.before, slack: 5 * time.Second,
	})
	if row.reconcileNextAttemptAt.Time.Before(window.before.Add(-time.Second)) {
		e.t.Fatalf("reconcile_next_attempt_at %s is before claim start %s",
			row.reconcileNextAttemptAt.Time, window.before)
	}
	if row.reconcileNextAttemptAt.Time.After(window.after.Add(5 * time.Second)) {
		e.t.Fatalf("reconcile_next_attempt_at %s is after claim end %s",
			row.reconcileNextAttemptAt.Time, window.after)
	}
	requireLeaseExpiresAboutSixtySeconds(e, "expired claimed", row, window.before)
	requireNullStringEmpty(e, "expired claimed reconcile_last_error", row.reconcileLastError)
}

type dueReconcilingExpectation struct {
	got      reconcileClaimResult
	id       string
	wantNext time.Time
	window   reconcileClaimWindow
}

func requireDueReconcilingTransitioned(e *reconcileEnv, expect dueReconcilingExpectation) {
	e.t.Helper()
	requireDueReconcilingClaimResult(e, expect.got)
	row := e.read(expect.id)
	requireDueReconcilingRow(e, row, expect)
	requireDueReconcilingLeaseWindow(e, row, expect.window)
}

func requireDueReconcilingClaimResult(e *reconcileEnv, got reconcileClaimResult) {
	e.t.Helper()
	if got.version != 8 {
		e.t.Fatalf("due reconciling claim result = %+v, want version 8", got)
	}
	if got.reconcileAttempts != 3 {
		e.t.Fatalf("due reconciling claim result = %+v, want attempts 3", got)
	}
}

func requireDueReconcilingRow(
	e *reconcileEnv, row reconcileLedgerObserved, expect dueReconcilingExpectation,
) {
	e.t.Helper()
	requireRowStateVersion(e, row, ledgerRowExpectation{id: expect.id, state: "reconciling", version: 8})
	requireIntValue(e, "due reconciling attempts", row.reconcileAttempts, 3)
	requireNullStringEquals(e, "due reconciling reason", row.reconcileReason, "hook_retry")
	requireDueReconcilingNextAttempt(e, row, expect.wantNext)
	requireNullStringEquals(e, "due reconciling last error", row.reconcileLastError, "timeout")
	requireLeaseExpiresAboutSixtySeconds(e, "due reconciling", row, expect.window.before)
}

func requireDueReconcilingNextAttempt(
	e *reconcileEnv, row reconcileLedgerObserved, wantNext time.Time,
) {
	e.t.Helper()
	if !row.reconcileNextAttemptAt.Valid {
		e.t.Fatal("due reconciling next attempt is NULL, want preserved timestamp")
	}
	delta := row.reconcileNextAttemptAt.Time.Sub(wantNext)
	if delta < -time.Millisecond {
		e.t.Fatalf("due reconciling next attempt = %s, want preserved %s (delta %s)",
			row.reconcileNextAttemptAt.Time, wantNext, delta)
	}
	if delta > time.Millisecond {
		e.t.Fatalf("due reconciling next attempt = %s, want preserved %s (delta %s)",
			row.reconcileNextAttemptAt.Time, wantNext, delta)
	}
}

func requireDueReconcilingLeaseWindow(
	e *reconcileEnv, row reconcileLedgerObserved, window reconcileClaimWindow,
) {
	e.t.Helper()
	if !row.reconcileLeaseExpiresAt.Valid {
		e.t.Fatal("due reconciling reconcile_lease_expires_at is NULL, want set")
	}
	if row.reconcileLeaseExpiresAt.Time.Before(window.before) {
		e.t.Fatalf("due reconciling lease %s outside claim window", row.reconcileLeaseExpiresAt.Time)
	}
	if row.reconcileLeaseExpiresAt.Time.After(window.after.Add(75 * time.Second)) {
		e.t.Fatalf("due reconciling lease %s outside claim window", row.reconcileLeaseExpiresAt.Time)
	}
}

func requireMaxAttemptsCapped(
	e *reconcileEnv, got reconcileClaimResult, id string,
) {
	e.t.Helper()
	if got.version != 3 {
		e.t.Fatalf("max-attempts claim result = %+v, want version 3", got)
	}
	if got.reconcileAttempts != 6 {
		e.t.Fatalf("max-attempts claim result = %+v, want attempts 6", got)
	}
	row := e.read(id)
	if row.reconcileAttempts != 6 {
		e.t.Fatalf("max-attempts row attempts = %d, want 6", row.reconcileAttempts)
	}
	if row.version != 3 {
		e.t.Fatalf("max-attempts row version = %d, want 3", row.version)
	}
}

type reconcileLedgerExpected struct {
	state    string
	version  int64
	attempts int
}

type skippedRowExpectations struct {
	ids map[string]reconcileLedgerExpected
}

func requireSkippedRowsUnchanged(e *reconcileEnv, expect skippedRowExpectations) {
	e.t.Helper()
	for id, want := range expect.ids {
		requireSkippedRowUnchanged(e, id, want)
	}
}

func requireSkippedRowUnchanged(e *reconcileEnv, id string, want reconcileLedgerExpected) {
	e.t.Helper()
	row := e.read(id)
	if !row.exists {
		e.t.Fatalf("skipped row %s disappeared", id)
	}
	if row.state != want.state {
		e.t.Fatalf("skipped row %s state = %s, want %s", id, row.state, want.state)
	}
	if row.version != want.version {
		e.t.Fatalf("skipped row %s version = %d, want %d", id, row.version, want.version)
	}
	if row.reconcileAttempts != want.attempts {
		e.t.Fatalf("skipped row %s attempts = %d, want %d", id, row.reconcileAttempts, want.attempts)
	}
}

func TestIdempotencyReconciliationWorker_Retry(t *testing.T) {
	e := newReconcileEnv(t)
	orgID, agentID := e.seedOrg("retry")
	id := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:          sql.NullString{String: "memory.create", Valid: true},
		reconcileAttempts:       2,
		reconcileReason:         sql.NullString{String: "lease_expired", Valid: true},
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(10 * time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(5 * time.Minute), Valid: true},
		reconcileLastError:      sql.NullString{String: "old", Valid: true},
		version:                 4,
	})
	requireRetryLowerClamp(e, id, orgID)
	requireRetryUpperClamp(e, id, orgID)
	requireRetryNullTimestamp(e, id, orgID)
	requireRetryRejectsIneligible(e, id, orgID, agentID)
}

func requireRetryLowerClamp(e *reconcileEnv, id, orgID string) {
	e.t.Helper()
	before := e.now()
	longError := "   " + strings.Repeat("x", 300) + "   "
	ok := e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		id, orgID, int64(4), time.Now().Add(-time.Hour), longError,
	}})
	if !ok {
		e.t.Fatal("retry past timestamp returned false, want true")
	}
	row := e.read(id)
	if row.state != "reconciling" {
		e.t.Fatalf("retry changed state to %s, want reconciling", row.state)
	}
	if row.version != 4 {
		e.t.Fatalf("retry changed version to %d, want 4", row.version)
	}
	requireNullTimeEmpty(e, "retry reconcile_lease_expires_at", row.reconcileLeaseExpiresAt)
	requireNearNow(e.t, nearNowExpectation{
		label: "retry lower clamp", got: row.reconcileNextAttemptAt.Time,
		reference: before, slack: 5 * time.Second,
	})
	if row.reconcileLastError.String != strings.Repeat("x", 256) {
		e.t.Fatalf("retry last_error length = %d, want 256 trimmed chars", len(row.reconcileLastError.String))
	}
}

func requireRetryUpperClamp(e *reconcileEnv, id, orgID string) {
	e.t.Helper()
	before := e.now()
	ok := e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		id, orgID, int64(4), time.Now().Add(5 * time.Hour), "   ",
	}})
	if !ok {
		e.t.Fatal("retry far-future timestamp returned false, want true")
	}
	row := e.read(id)
	requireNullStringEmpty(e, "retry blank error", row.reconcileLastError)
	upper := before.Add(time.Hour)
	if row.reconcileNextAttemptAt.Time.After(upper.Add(5 * time.Second)) {
		e.t.Fatalf("retry upper clamp = %s, want <= %s", row.reconcileNextAttemptAt.Time, upper)
	}
	if row.reconcileNextAttemptAt.Time.Before(before.Add(55 * time.Minute)) {
		e.t.Fatalf("retry upper clamp = %s, want about %s", row.reconcileNextAttemptAt.Time, upper)
	}
}

func requireRetryNullTimestamp(e *reconcileEnv, id, orgID string) {
	e.t.Helper()
	before := e.now()
	ok := e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		id, orgID, int64(4), nil, nil,
	}})
	if !ok {
		e.t.Fatal("retry NULL timestamp returned false, want true")
	}
	row := e.read(id)
	requireNearNow(e.t, nearNowExpectation{
		label: "retry NULL timestamp", got: row.reconcileNextAttemptAt.Time,
		reference: before, slack: 5 * time.Second,
	})
}

func requireRetryRejectsIneligible(e *reconcileEnv, id, orgID, agentID string) {
	e.t.Helper()
	if e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		id, orgID, int64(999), time.Now(), "stale",
	}}) {
		e.t.Fatal("retry with wrong version returned true")
	}
	if e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		id, uuid.NewString(), int64(4), time.Now(), "stale",
	}}) {
		e.t.Fatal("retry with wrong org returned true")
	}
	finalizedID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "finalized",
		statusCode:      sql.NullInt64{Int64: 200, Valid: true},
		responsePayload: []byte(`{"ok":true}`),
		operationScope:  sql.NullString{String: "memory.create", Valid: true},
	})
	if e.callBool(reconcileCall{query: reconcileRetrySQL, args: []any{
		finalizedID, orgID, int64(1), time.Now(), "stale",
	}}) {
		e.t.Fatal("retry on finalized row returned true")
	}
}

type reconcileReleaseFixture struct {
	orgID     string
	agentID   string
	firstID   string
	secondID  string
	claimedID string
}

func seedReleaseFixture(e *reconcileEnv) reconcileReleaseFixture {
	e.t.Helper()
	orgID, agentID := e.seedOrg("release")
	seed := reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:          sql.NullString{String: "memory.create", Valid: true},
		reconcileAttempts:       2,
		reconcileReason:         sql.NullString{String: "lease_expired", Valid: true},
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLastError:      sql.NullString{String: "old", Valid: true},
		version:                 5,
	}
	firstID := e.insert(seed)
	secondID := e.insert(seed)
	claimedID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "claimed",
		operationScope: sql.NullString{String: "memory.create", Valid: true},
		leaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		version:        1,
	})
	return reconcileReleaseFixture{
		orgID: orgID, agentID: agentID,
		firstID: firstID, secondID: secondID, claimedID: claimedID,
	}
}

func TestIdempotencyReconciliationWorker_Release(t *testing.T) {
	e := newReconcileEnv(t)
	fx := seedReleaseFixture(e)
	requireReleaseDeletesTarget(e, fx)
	requireReleaseStaleRequests(e, fx)
	requireReleaseUnderLegalHold(e, fx)
}

func requireReleaseDeletesTarget(e *reconcileEnv, fx reconcileReleaseFixture) {
	e.t.Helper()
	if got := e.release(reconcileReleaseRequest{fx.firstID, fx.orgID, 5}); got != "deleted" {
		e.t.Fatalf("release deleted row = %q, want deleted", got)
	}
	if row := e.read(fx.firstID); row.exists {
		e.t.Fatalf("released row still exists: %+v", row)
	}
	if row := e.read(fx.secondID); !row.exists {
		e.t.Fatal("release removed an unrelated row")
	}
}

func requireReleaseStaleRequests(e *reconcileEnv, fx reconcileReleaseFixture) {
	e.t.Helper()
	if got := e.release(reconcileReleaseRequest{fx.firstID, fx.orgID, 5}); got != "stale" {
		e.t.Fatalf("release missing row = %q, want stale", got)
	}
	if got := e.release(reconcileReleaseRequest{fx.secondID, fx.orgID, 999}); got != "stale" {
		e.t.Fatalf("release wrong version = %q, want stale", got)
	}
	if got := e.release(reconcileReleaseRequest{fx.secondID, uuid.NewString(), 5}); got != "stale" {
		e.t.Fatalf("release wrong org = %q, want stale", got)
	}
	if got := e.release(reconcileReleaseRequest{fx.claimedID, fx.orgID, 1}); got != "stale" {
		e.t.Fatalf("release claimed row = %q, want stale", got)
	}
}

func requireReleaseUnderLegalHold(e *reconcileEnv, fx reconcileReleaseFixture) {
	e.t.Helper()
	e.insertHold(fx.orgID)
	before := e.now()
	if got := e.release(reconcileReleaseRequest{fx.secondID, fx.orgID, 5}); got != "held" {
		e.t.Fatalf("release under legal hold = %q, want held", got)
	}
	requireHeldReleaseRow(e, fx.secondID, before)
	e.clearHold(fx.orgID)
	if got := e.release(reconcileReleaseRequest{fx.secondID, fx.orgID, 5}); got != "deleted" {
		e.t.Fatalf("release after hold clear = %q, want deleted", got)
	}
	if row := e.read(fx.secondID); row.exists {
		e.t.Fatalf("row after held release clear still exists: %+v", row)
	}
}

func requireHeldReleaseRow(e *reconcileEnv, id string, before time.Time) {
	e.t.Helper()
	row := e.read(id)
	requireRowStateVersion(e, row, ledgerRowExpectation{id: id, state: "reconciling", version: 5})
	requireNullTimeEmpty(e, "held release reconcile_lease_expires_at", row.reconcileLeaseExpiresAt)
	if !row.reconcileNextAttemptAt.Valid {
		e.t.Fatal("held release reconcile_next_attempt_at is NULL, want now")
	}
	requireNearNow(e.t, nearNowExpectation{
		label: "held release next attempt", got: row.reconcileNextAttemptAt.Time,
		reference: before, slack: 5 * time.Second,
	})
}

type failTerminalFixture struct {
	id           string
	orgID        string
	agentID      string
	beforeUpdate time.Time
}

func seedFailTerminalFixture(e *reconcileEnv) failTerminalFixture {
	e.t.Helper()
	orgID, agentID := e.seedOrg("terminal")
	id := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:          sql.NullString{String: "memory.create", Valid: true},
		reconcileAttempts:       3,
		reconcileReason:         sql.NullString{String: "lease_expired", Valid: true},
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLastError:      sql.NullString{String: "old", Valid: true},
		version:                 5,
	})
	return failTerminalFixture{
		id: id, orgID: orgID, agentID: agentID,
		beforeUpdate: e.read(id).updatedAt,
	}
}

func TestIdempotencyReconciliationWorker_FailTerminal(t *testing.T) {
	e := newReconcileEnv(t)
	fx := seedFailTerminalFixture(e)
	requireFailTerminalSuccess(e, fx)
	requireFailTerminalGuards(e, fx)
	requireFailTerminalBlankStrings(e, fx.orgID, fx.agentID)
}

func requireReconcileTimestampsCleared(
	e *reconcileEnv, row reconcileLedgerObserved, label string,
) {
	e.t.Helper()
	requireNullTimeEmpty(e, label+" lease_expires_at", row.leaseExpiresAt)
	requireNullTimeEmpty(e, label+" reconcile_next_attempt_at", row.reconcileNextAttemptAt)
	requireNullTimeEmpty(e, label+" reconcile_lease_expires_at", row.reconcileLeaseExpiresAt)
}

func requireFailTerminalSuccess(e *reconcileEnv, fx failTerminalFixture) {
	e.t.Helper()
	longReason := "   " + strings.Repeat("r", 200) + "   "
	longError := "   " + strings.Repeat("e", 300) + "   "
	ok := e.callBool(reconcileCall{query: reconcileFailTerminalSQL, args: []any{
		fx.id, fx.orgID, int64(5), longReason, longError,
	}})
	if !ok {
		e.t.Fatal("fail_terminal returned false, want true")
	}
	row := e.read(fx.id)
	requireRowStateVersion(e, row, ledgerRowExpectation{id: fx.id, state: "failed_terminal", version: 6})
	requireReconcileTimestampsCleared(e, row, "failed_terminal")
	if row.reconcileReason.String != strings.Repeat("r", 128) {
		e.t.Fatalf("failed_terminal reason length = %d, want 128", len(row.reconcileReason.String))
	}
	if row.reconcileLastError.String != strings.Repeat("e", 256) {
		e.t.Fatalf("failed_terminal error length = %d, want 256", len(row.reconcileLastError.String))
	}
	if row.updatedAt.Before(fx.beforeUpdate) {
		e.t.Fatalf("failed_terminal updated_at %s did not advance from %s", row.updatedAt, fx.beforeUpdate)
	}
}

func requireFailTerminalGuards(e *reconcileEnv, fx failTerminalFixture) {
	e.t.Helper()
	if e.callBool(reconcileCall{query: reconcileFailTerminalSQL, args: []any{
		fx.id, fx.orgID, int64(5), "stale", "stale",
	}}) {
		e.t.Fatal("fail_terminal stale version returned true")
	}
	if e.callBool(reconcileCall{query: reconcileFailTerminalSQL, args: []any{
		fx.id, fx.orgID, int64(6), "again", "again",
	}}) {
		e.t.Fatal("fail_terminal already-terminal row returned true")
	}
	if e.callBool(reconcileCall{query: reconcileFailTerminalSQL, args: []any{
		fx.id, uuid.NewString(), int64(6), "wrong", "org",
	}}) {
		e.t.Fatal("fail_terminal wrong org returned true")
	}
}

func requireFailTerminalBlankStrings(e *reconcileEnv, orgID, agentID string) {
	e.t.Helper()
	blankID := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:         sql.NullString{String: "memory.create", Valid: true},
		reconcileNextAttemptAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
	})
	ok := e.callBool(reconcileCall{query: reconcileFailTerminalSQL, args: []any{
		blankID, orgID, int64(1), "   ", "   ",
	}})
	if !ok {
		e.t.Fatal("fail_terminal blank strings returned false, want true")
	}
	blank := e.read(blankID)
	requireNullStringEmpty(e, "fail_terminal blank reason", blank.reconcileReason)
	requireNullStringEmpty(e, "fail_terminal blank error", blank.reconcileLastError)
	requireNoClaimedRows(e, e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	}), "fail_terminal")
}

type finalizeFixture struct {
	id           string
	orgID        string
	agentID      string
	beforeUpdate time.Time
}

func seedFinalizeFixture(e *reconcileEnv) finalizeFixture {
	e.t.Helper()
	orgID, agentID := e.seedOrg("finalize")
	id := e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:          sql.NullString{String: "memory.create", Valid: true},
		reconcileAttempts:       2,
		reconcileReason:         sql.NullString{String: "lease_expired", Valid: true},
		reconcileNextAttemptAt:  sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLeaseExpiresAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
		reconcileLastError:      sql.NullString{String: "old", Valid: true},
		version:                 3,
	})
	return finalizeFixture{
		id: id, orgID: orgID, agentID: agentID,
		beforeUpdate: e.read(id).updatedAt,
	}
}

func TestIdempotencyReconciliationWorker_Finalize(t *testing.T) {
	e := newReconcileEnv(t)
	fx := seedFinalizeFixture(e)
	requireFinalizeSuccess(e, fx)
	requireFinalizeGuards(e, fx)
	requireFinalizeLowerBoundary(e, fx.orgID, fx.agentID)
	requireFinalizeUpperBoundary(e, fx.orgID, fx.agentID)
	requireNoClaimedRows(e, e.claim(reconcileClaimSpec{
		operations: []string{"memory.create"}, limit: 10, leaseSeconds: 60, maxAttempts: 5,
	}), "finalize")
}

func requireFinalizeSuccess(e *reconcileEnv, fx finalizeFixture) {
	e.t.Helper()
	payload := []byte(`{"ok":true}`)
	ok := e.callBool(reconcileCall{query: reconcileFinalizeSQL, args: []any{
		fx.id, fx.orgID, int64(3), 201, payload,
	}})
	if !ok {
		e.t.Fatal("finalize returned false, want true")
	}
	row := e.read(fx.id)
	requireRowStateVersion(e, row, ledgerRowExpectation{id: fx.id, state: "finalized", version: 4})
	if !row.statusCode.Valid {
		e.t.Fatalf("finalized status_code = %+v, want 201", row.statusCode)
	}
	if row.statusCode.Int64 != 201 {
		e.t.Fatalf("finalized status_code = %+v, want 201", row.statusCode)
	}
	if string(row.responsePayload) != string(payload) {
		e.t.Fatalf("finalized response_payload = %q, want %q", row.responsePayload, payload)
	}
	requireReconcileTimestampsCleared(e, row, "finalized")
	if row.updatedAt.Before(fx.beforeUpdate) {
		e.t.Fatalf("finalized updated_at %s did not advance from %s", row.updatedAt, fx.beforeUpdate)
	}
}

func requireFinalizeGuards(e *reconcileEnv, fx finalizeFixture) {
	e.t.Helper()
	if e.callBool(reconcileCall{query: reconcileFinalizeSQL, args: []any{
		fx.id, fx.orgID, int64(3), 200, []byte(`{"stale":true}`),
	}}) {
		e.t.Fatal("finalize stale version returned true")
	}
	if e.callBool(reconcileCall{query: reconcileFinalizeSQL, args: []any{
		fx.id, uuid.NewString(), int64(4), 200, []byte(`{"wrong":true}`),
	}}) {
		e.t.Fatal("finalize wrong org returned true")
	}
}

func seedFinalizeBoundaryRow(e *reconcileEnv, orgID, agentID string) string {
	e.t.Helper()
	return e.insert(reconcileLedgerSeed{
		orgID: orgID, agentID: agentID, state: "reconciling",
		operationScope:         sql.NullString{String: "memory.create", Valid: true},
		reconcileNextAttemptAt: sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true},
	})
}

func requireFinalizeLowerBoundary(e *reconcileEnv, orgID, agentID string) {
	e.t.Helper()
	lowerID := seedFinalizeBoundaryRow(e, orgID, agentID)
	ok := e.callBool(reconcileCall{query: reconcileFinalizeSQL, args: []any{
		lowerID, orgID, int64(1), 100, []byte{},
	}})
	if !ok {
		e.t.Fatal("finalize status 100 with empty payload returned false")
	}
	lower := e.read(lowerID)
	if !lower.statusCode.Valid {
		e.t.Fatalf("finalize status 100 row = %+v", lower)
	}
	if lower.statusCode.Int64 != 100 {
		e.t.Fatalf("finalize status 100 row = %+v", lower)
	}
	if lower.responsePayload == nil {
		e.t.Fatalf("finalize status 100 row = %+v", lower)
	}
}

func requireFinalizeUpperBoundary(e *reconcileEnv, orgID, agentID string) {
	e.t.Helper()
	upperID := seedFinalizeBoundaryRow(e, orgID, agentID)
	largePayload := []byte(strings.Repeat("p", 300*1024))
	ok := e.callBool(reconcileCall{query: reconcileFinalizeSQL, args: []any{
		upperID, orgID, int64(1), 599, largePayload,
	}})
	if !ok {
		e.t.Fatal("finalize status 599 with large payload returned false")
	}
	upper := e.read(upperID)
	if !upper.statusCode.Valid {
		e.t.Fatalf("finalize status 599 row status=%+v payload_len=%d, want 599/%d",
			upper.statusCode, len(upper.responsePayload), len(largePayload))
	}
	if upper.statusCode.Int64 != 599 {
		e.t.Fatalf("finalize status 599 row status=%+v payload_len=%d, want 599/%d",
			upper.statusCode, len(upper.responsePayload), len(largePayload))
	}
	if len(upper.responsePayload) != len(largePayload) {
		e.t.Fatalf("finalize status 599 row status=%+v payload_len=%d, want 599/%d",
			upper.statusCode, len(upper.responsePayload), len(largePayload))
	}
}
