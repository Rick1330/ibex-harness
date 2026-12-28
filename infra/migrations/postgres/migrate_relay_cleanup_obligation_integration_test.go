//go:build integration

package postgres

import (
	"database/sql"
	"errors"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/lib/pq"
)

const (
	relayCleanupObligationVersion  = 89
	relayCleanupBaseVersion        = 88
	relayCleanupMarker             = "evidenceoutbox: projection cleanup pending"
	relayCleanupMarkFailure8       = "ibex_core.evidence_outbox_mark_failure(uuid,integer,text,text,integer,boolean,text[],text[])"
	relayCleanupLegacyFailureQuery = `
		SELECT ibex_core.evidence_outbox_mark_failure(
			$1::uuid, $2::integer, $3::text, $4::text, $5::integer, $6::text[], $7::text[]
		)`
)

var (
	relayCleanupBackupSignatures = []string{
		"ibex_core.evidence_outbox_claim_pending_v87_rollback(integer,text[],text[])",
		"ibex_core.evidence_outbox_recover_in_flight_v87_rollback(double precision,text[],text[])",
		"ibex_core.evidence_outbox_mark_delivered_v87_rollback(uuid,integer,text[],text[])",
		"ibex_core.evidence_outbox_mark_failure_v87_rollback(uuid,integer,text,text,integer,text[],text[])",
	}
	relayCleanupV87FilteredSignatures = []string{
		"ibex_core.evidence_outbox_claim_pending(integer,text[],text[])",
		"ibex_core.evidence_outbox_recover_in_flight(double precision,text[],text[])",
		"ibex_core.evidence_outbox_mark_delivered(uuid,integer,text[],text[])",
		relayAllowlistV87MarkFailureSignature,
	}
)

type relayCleanupColumn struct {
	dataType, nullable, defaultValue string
	exists                           bool
}

func (f *relayAllowlistFixture) cleanupColumnMetadata(t *testing.T) relayCleanupColumn {
	t.Helper()
	var info relayCleanupColumn
	err := f.db.QueryRowContext(f.ctx, `
		SELECT data_type, is_nullable, COALESCE(column_default, '')
		FROM information_schema.columns
		WHERE table_schema = 'ibex_core'
		  AND table_name = 'evidence_outbox'
		  AND column_name = 'projection_cleanup_pending'`,
	).Scan(&info.dataType, &info.nullable, &info.defaultValue)
	if errors.Is(err, sql.ErrNoRows) {
		return info
	}
	if err != nil {
		t.Fatalf("projection cleanup column metadata: %v", err)
	}
	info.exists = true
	return info
}

func (f *relayAllowlistFixture) requireCleanupColumn(t *testing.T, want bool) {
	t.Helper()
	info := f.cleanupColumnMetadata(t)
	if info.exists != want {
		t.Fatalf("projection_cleanup_pending exists = %v, want %v", info.exists, want)
	}
	if !want {
		return
	}
	if !info.hasBooleanFalseDefault() {
		t.Fatalf("projection_cleanup_pending metadata = %+v, want boolean NOT NULL DEFAULT FALSE", info)
	}
}

func (c relayCleanupColumn) hasBooleanFalseDefault() bool {
	return c.dataType == "boolean" && c.nullable == "NO" &&
		strings.Contains(c.defaultValue, "false")
}

func newRelayCleanupFixture(t *testing.T) *relayAllowlistFixture {
	t.Helper()
	f := newRelayAllowlistFixture(t)
	if f.head < relayCleanupObligationVersion {
		t.Fatalf("head version = %d, want >= %d", f.head, relayCleanupObligationVersion)
	}
	return f
}

func (f *relayAllowlistFixture) insertInFlight(
	t *testing.T, seed relayAllowlistRunSeed, attempts int,
) string {
	t.Helper()
	id := f.insertRunWithOutbox(t, seed)
	f.forceInFlight(t, relayAllowlistInFlight{id: id, attempts: attempts})
	return id
}

func (f *relayAllowlistFixture) requireMarkCount(
	t *testing.T, what string, got, want int64,
) {
	t.Helper()
	if got != want {
		t.Fatalf("%s = %d, want %d", what, got, want)
	}
}

func (f *relayAllowlistFixture) markFailureV87(
	t *testing.T, args relayAllowlistFailure,
) int64 {
	t.Helper()
	return f.probeInt64(t, relayAllowlistProbe{
		what:  "mark relay cleanup v87 failure",
		query: relayCleanupLegacyFailureQuery,
		args: []any{
			args.mark.id, args.mark.attempts, args.status, args.lastError, args.delaySecs,
			pq.Array(args.mark.ids.orgs), pq.Array(args.mark.ids.agents),
		},
	})
}

type relayCleanupDownRow struct {
	status    string
	attempts  int
	lastError sql.NullString
}

func (r relayCleanupDownRow) isFailedWithError(message string) bool {
	return r.status == "failed" && r.lastError.Valid &&
		r.lastError.String == message
}

func (f *relayAllowlistFixture) downRowState(
	t *testing.T, id string,
) relayCleanupDownRow {
	t.Helper()
	var state relayCleanupDownRow
	err := f.db.QueryRowContext(f.ctx, `
		SELECT delivery_status, attempts, last_error
		FROM ibex_core.evidence_outbox
		WHERE id = $1::uuid`, id,
	).Scan(&state.status, &state.attempts, &state.lastError)
	if err != nil {
		t.Fatalf("read down row state %s: %v", id, err)
	}
	return state
}

func requireDownMarker(t *testing.T, state relayCleanupDownRow, prefix string) {
	t.Helper()
	want := prefix + "\n" + relayCleanupMarker
	if !state.lastError.Valid || state.lastError.String != want {
		t.Fatalf("last_error = %+v, want %q", state.lastError, want)
	}
	if got := strings.Count(state.lastError.String, relayCleanupMarker); got != 1 {
		t.Fatalf("last_error marker count = %d, want 1: %q", got, state.lastError.String)
	}
}

func TestRelayCleanupObligation_HeadContract(t *testing.T) {
	f := newRelayCleanupFixture(t)

	f.requireCleanupColumn(t, true)
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistFilteredSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistHelperSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistUnfilteredSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistOriginalUnfilteredSignatures, want: false,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayAllowlistV87MarkFailureSignature}, want: false,
	})
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: []string{relayCleanupMarkFailure8}, owner: "ibex_service", definer: true,
	})
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures: []string{relayCleanupMarkFailure8}, definer: true, relayExecute: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupBackupSignatures, want: true,
	})
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: relayCleanupBackupSignatures, owner: "ibex_service", definer: true,
	})
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures: relayCleanupBackupSignatures, definer: true, relayExecute: false,
	})
	f.requireUnfilteredCallsDenied(t)
	f.requireDirectReadsDenied(t)
	f.requireClaimShape(t)
}

func TestRelayCleanupObligation_BackfillFromMarker(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants

	downToVersion(t, f.dsn, relayCleanupBaseVersion)
	idMarked := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-marker-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
	idClean := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-clean-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "seed marker last_error",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET last_error = $2
			WHERE id = $1::uuid`,
		args: []any{idMarked, "prior failure: " + relayCleanupMarker},
	})
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "hide clean row from claim",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET delivery_status = 'delivered', last_error = 'ordinary failure'
			WHERE id = $1::uuid`,
		args: []any{idClean},
	})

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up 000089: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	f.requireCleanupColumn(t, true)
	requireCleanupPending(t, f.outboxState(t, idMarked), true)
	requireCleanupPending(t, f.outboxState(t, idClean), false)

	claimed := f.claim(t, relayAllowlistClaimRequest{
		limit: 10, ids: allowlist(tns.orgA, tns.agentA),
	})
	f.requireClaimedRow(t, claimed, relayAllowlistClaimExpectation{
		id: idMarked, orgID: tns.orgA, status: "in_flight", attempts: 1,
	})
	if !claimed[0].cleanupPending {
		t.Fatal("claimed row projection_cleanup_pending = false, want true")
	}
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "reset marker fixture",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = FALSE, last_error = NULL
			WHERE id = $1::uuid`,
		args: []any{idMarked},
	})
}

func TestRelayCleanupObligation_FailedMarkPersistsAndRespectsInput(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	id := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-persist-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)
	requireCleanupPending(t, f.outboxState(t, id), false)

	f.requireMarkCount(t, "first failure mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 1, ids: idsA},
		status:         "failed",
		lastError:      "first",
		delaySecs:      1,
		cleanupPending: true,
	}), 1)
	state := f.outboxState(t, id)
	requireLastError(t, state, "first")
	requireCleanupPending(t, state, true)

	f.makeAvailable(t, id)
	claimed := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: idsA})
	f.requireClaimedRow(t, claimed, relayAllowlistClaimExpectation{
		id: id, orgID: tns.orgA, status: "in_flight", attempts: 2,
	})
	f.requireMarkCount(t, "second failure mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 2, ids: idsA},
		status:         "failed",
		lastError:      "second",
		delaySecs:      1,
		cleanupPending: true,
	}), 1)
	state = f.outboxState(t, id)
	requireLastError(t, state, "second")
	requireCleanupPending(t, state, true)

	f.makeAvailable(t, id)
	f.requireClaimedRow(t, f.claim(t, relayAllowlistClaimRequest{
		limit: 10, ids: idsA,
	}), relayAllowlistClaimExpectation{
		id: id, orgID: tns.orgA, status: "in_flight", attempts: 3,
	})
	f.requireMarkCount(t, "third failure mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 3, ids: idsA},
		status:         "failed",
		lastError:      "third",
		delaySecs:      1,
		cleanupPending: false,
	}), 1)
	state = f.outboxState(t, id)
	requireLastError(t, state, "third")
	requireCleanupPending(t, state, false)
}

func TestRelayCleanupObligation_DeliveredClearsAndStaleAttemptIgnored(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	id := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-delivered-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)

	f.requireMarkCount(t, "failure mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 1, ids: idsA},
		status:         "failed",
		lastError:      "retry",
		delaySecs:      1,
		cleanupPending: true,
	}), 1)
	f.makeAvailable(t, id)
	f.requireClaimedRow(t, f.claim(t, relayAllowlistClaimRequest{
		limit: 10, ids: idsA,
	}), relayAllowlistClaimExpectation{
		id: id, orgID: tns.orgA, status: "in_flight", attempts: 2,
	})

	f.requireMarkCount(t, "stale delivered", f.markDelivered(t, relayAllowlistMark{
		id: id, attempts: 1, ids: idsA,
	}), 0)
	state := f.requireRowState(t, id, relayAllowlistExpectedState{
		status: "in_flight", attempts: 2,
	})
	requireCleanupPending(t, state, true)

	f.requireMarkCount(t, "delivered", f.markDelivered(t, relayAllowlistMark{
		id: id, attempts: 2, ids: idsA,
	}), 1)
	state = f.requireRowState(t, id, relayAllowlistExpectedState{
		status: "delivered", attempts: 2,
	})
	requireCleanupPending(t, state, false)
	requireNoLastError(t, state)
	requireDeliveredAt(t, state)
}

func TestRelayCleanupObligation_PoisonClearsFlagWhenInputFalse(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	id := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-poison-clear-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)

	f.requireMarkCount(t, "prep failure mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 1, ids: idsA},
		status:         "failed",
		lastError:      "prep",
		delaySecs:      1,
		cleanupPending: true,
	}), 1)
	f.makeAvailable(t, id)
	f.requireClaimedRow(t, f.claim(t, relayAllowlistClaimRequest{
		limit: 10, ids: idsA,
	}), relayAllowlistClaimExpectation{
		id: id, orgID: tns.orgA, status: "in_flight", attempts: 2,
	})

	f.requireMarkCount(t, "poison clear mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 2, ids: idsA},
		status:         "poison",
		lastError:      "tombstone",
		delaySecs:      1,
		cleanupPending: false,
	}), 1)
	state := f.requireRowState(t, id, relayAllowlistExpectedState{
		status: "poison", attempts: 2,
	})
	requireLastError(t, state, "tombstone")
	requireCleanupPending(t, state, false)
}

func TestRelayCleanupObligation_PoisonRetainsFlagWhenInputTrue(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	id := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-poison-keep-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)

	f.requireMarkCount(t, "poison keep mark", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: id, attempts: 1, ids: idsA},
		status:         "poison",
		lastError:      "permanent",
		delaySecs:      1,
		cleanupPending: true,
	}), 1)
	state := f.requireRowState(t, id, relayAllowlistExpectedState{
		status: "poison", attempts: 1,
	})
	requireLastError(t, state, "permanent")
	requireCleanupPending(t, state, true)
}

func TestRelayCleanupObligation_NullFlagRejected(t *testing.T) {
	f := newRelayCleanupFixture(t)
	ids := allowlist(f.tenants.orgA, f.tenants.agentA)
	f.requireSQLState(t, allowlistInvalid("mark_failure null cleanup",
		relayAllowlistFailureProbeQuery,
		uuid.NewString(), 1, "failed", "err", 1, nil,
		pq.Array(ids.orgs), pq.Array(ids.agents)))
}

func TestRelayCleanupObligation_WrongAllowlistCannotMutateFlag(t *testing.T) {
	f := newRelayCleanupFixture(t)
	tns := f.tenants
	wrongTenant := allowlist(tns.orgB, tns.agentB)
	wrongAgent := allowlist(tns.orgA, tns.agentB)
	clearID := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-clear-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)
	setID := f.insertInFlight(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-cleanup-set-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	}, 1)
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "arm cleanup flag on clear row",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = TRUE, last_error = 'keep'
			WHERE id = $1::uuid`,
		args: []any{clearID},
	})

	f.requireMarkCount(t, "wrong tenant clear failure", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: clearID, attempts: 1, ids: wrongTenant},
		status:         "failed",
		lastError:      "evil",
		delaySecs:      1,
		cleanupPending: false,
	}), 0)
	f.requireMarkCount(t, "wrong agent clear delivered", f.markDelivered(t, relayAllowlistMark{
		id: clearID, attempts: 1, ids: wrongAgent,
	}), 0)
	state := f.requireRowState(t, clearID, relayAllowlistExpectedState{
		status: "in_flight", attempts: 1,
	})
	requireLastError(t, state, "keep")
	requireCleanupPending(t, state, true)

	f.requireMarkCount(t, "wrong tenant set failure", f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: setID, attempts: 1, ids: wrongTenant},
		status:         "failed",
		lastError:      "evil",
		delaySecs:      1,
		cleanupPending: true,
	}), 0)
	state = f.requireRowState(t, setID, relayAllowlistExpectedState{
		status: "in_flight", attempts: 1,
	})
	requireNoLastError(t, state)
	requireCleanupPending(t, state, false)
}

type relayCleanupRoundTripIDs struct {
	plain, already, old string
}

func (f *relayAllowlistFixture) insertCleanupOutbox(
	t *testing.T, requestPrefix string,
) string {
	t.Helper()
	tns := f.tenants
	return f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: requestPrefix + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
}

func (f *relayAllowlistFixture) seedDownRoundTripIDs(
	t *testing.T,
) relayCleanupRoundTripIDs {
	t.Helper()
	ids := relayCleanupRoundTripIDs{
		plain:   f.insertCleanupOutbox(t, "req-cleanup-down-plain-"),
		already: f.insertCleanupOutbox(t, "req-cleanup-down-already-"),
		old:     f.insertCleanupOutbox(t, "req-cleanup-down-old-"),
	}
	f.forceInFlight(t, relayAllowlistInFlight{id: ids.old, attempts: 1})
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "arm plain cleanup flag",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = TRUE, last_error = 'boom'
			WHERE id = $1::uuid`,
		args: []any{ids.plain},
	})
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "arm already-marked cleanup flag",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = TRUE, last_error = $2
			WHERE id = $1::uuid`,
		args: []any{ids.already, "boom\n" + relayCleanupMarker},
	})
	return ids
}

func requireDownToBase(t *testing.T, f *relayAllowlistFixture) {
	t.Helper()
	requireVersion(t, f.dsn, relayCleanupBaseVersion)
	f.requireCleanupColumn(t, false)
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupBackupSignatures, want: false,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupV87FilteredSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayCleanupMarkFailure8}, want: false,
	})
}

func requireDownToBaseFullContract(t *testing.T, f *relayAllowlistFixture) {
	t.Helper()
	requireDownToBase(t, f)
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: relayCleanupV87FilteredSignatures, owner: "ibex_service", definer: true,
	})
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures: relayCleanupV87FilteredSignatures, definer: true, relayExecute: true,
	})
	f.requireClaimColumns(t, relayAllowlistClaimColumns[:16])
}

func requireV87MarkFailure(
	t *testing.T, f *relayAllowlistFixture, id string, ids relayAllowlistIDs,
) {
	t.Helper()
	f.requireMarkCount(t, "v87 failure", f.markFailureV87(t, relayAllowlistFailure{
		mark:      relayAllowlistMark{id: id, attempts: 1, ids: ids},
		status:    "failed",
		lastError: "old",
		delaySecs: 1,
	}), 1)
	oldState := f.downRowState(t, id)
	if !oldState.isFailedWithError("old") {
		t.Fatalf("v87 mark result = %+v, want failed/old", oldState)
	}
}

func upToHead(t *testing.T, f *relayAllowlistFixture) {
	t.Helper()
	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up 000089: %v", err)
	}
}

func requireFirstReUp(t *testing.T, f *relayAllowlistFixture) {
	t.Helper()
	requireVersion(t, f.dsn, f.head)
	f.requireCleanupColumn(t, true)
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayAllowlistV87MarkFailureSignature}, want: false,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayCleanupMarkFailure8}, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupBackupSignatures, want: true,
	})
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: relayCleanupBackupSignatures, owner: "ibex_service", definer: true,
	})
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures: relayCleanupBackupSignatures, definer: true, relayExecute: false,
	})
	f.requireClaimColumns(t, relayAllowlistClaimColumns)
}

func requireRoundTripPendingStates(
	t *testing.T, f *relayAllowlistFixture, ids relayCleanupRoundTripIDs,
) {
	t.Helper()
	requireCleanupPending(t, f.outboxState(t, ids.plain), true)
	requireCleanupPending(t, f.outboxState(t, ids.already), true)
	requireCleanupPending(t, f.outboxState(t, ids.old), false)
}

func requireSecondRoundTrip(
	t *testing.T, f *relayAllowlistFixture, ids relayCleanupRoundTripIDs,
) {
	t.Helper()
	// A second down/up cycle proves the restored 000087 helpers rename to the
	// same backup names without collision and the marker round-trip is stable.
	downToVersion(t, f.dsn, relayCleanupBaseVersion)
	requireDownToBase(t, f)
	if err := Up(f.dsn); err != nil {
		t.Fatalf("second re-up 000089: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	f.requireCleanupColumn(t, true)
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupBackupSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayCleanupV87FilteredSignatures[0:3], want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayAllowlistV87MarkFailureSignature}, want: false,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayCleanupMarkFailure8}, want: true,
	})
	requireRoundTripPendingStates(t, f, ids)
}

func TestRelayCleanupObligation_DownToBaseAndRoundTrip(t *testing.T) {
	f := newRelayCleanupFixture(t)
	idsA := allowlist(f.tenants.orgA, f.tenants.agentA)
	ids := f.seedDownRoundTripIDs(t)

	downToVersion(t, f.dsn, relayCleanupBaseVersion)
	requireDownToBaseFullContract(t, f)
	requireDownMarker(t, f.downRowState(t, ids.plain), "boom")
	requireDownMarker(t, f.downRowState(t, ids.already), "boom")
	requireV87MarkFailure(t, f, ids.old, idsA)

	upToHead(t, f)
	requireFirstReUp(t, f)
	requireRoundTripPendingStates(t, f, ids)

	requireSecondRoundTrip(t, f, ids)
}
