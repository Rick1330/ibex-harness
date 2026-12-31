//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"fmt"
	"io/fs"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/lib/pq"
)

const (
	relayOutboxAllowlistVersion = 87
	// relayAllowlistRole is the only capability role allowed to execute the
	// filtered relay functions.
	relayAllowlistRole            = "ibex_evidence_relay"
	relayAllowlistLegacySignature = "ibex_core.evidence_outbox_claim_pending_legacy(integer)"
)

var (
	relayAllowlistFilteredSignatures = []string{
		"ibex_core.evidence_outbox_claim_pending(integer,text[],text[])",
		"ibex_core.evidence_outbox_recover_in_flight(double precision,text[],text[])",
		"ibex_core.evidence_outbox_mark_delivered(uuid,integer,text[],text[])",
		"ibex_core.evidence_outbox_mark_failure(uuid,integer,text,text,integer,boolean,text[],text[])",
	}
	relayAllowlistV87MarkFailureSignature = "ibex_core.evidence_outbox_mark_failure(uuid,integer,text,text,integer,text[],text[])"
	relayAllowlistHelperSignatures        = []string{
		"ibex_core.evidence_outbox_parse_allowlist_ids(text[],text)",
		"ibex_core.evidence_outbox_row_allowed(uuid,text,uuid[],uuid[])",
	}
	relayAllowlistUnfilteredSignatures = []string{
		"ibex_core.evidence_outbox_claim_pending_unfiltered(integer)",
		"ibex_core.evidence_outbox_recover_in_flight_unfiltered(double precision)",
		"ibex_core.evidence_outbox_mark_delivered_unfiltered(uuid,integer)",
		"ibex_core.evidence_outbox_mark_failure_unfiltered(uuid,integer,text,text,integer)",
		relayAllowlistLegacySignature,
	}
	relayAllowlistOriginalUnfilteredSignatures = []string{
		"ibex_core.evidence_outbox_claim_pending(integer)",
		"ibex_core.evidence_outbox_recover_in_flight(double precision)",
		"ibex_core.evidence_outbox_mark_delivered(uuid,integer)",
		"ibex_core.evidence_outbox_mark_failure(uuid,integer,text,text,integer)",
	}
	relayAllowlistClaimColumns = []string{
		"id", "org_id", "event_id", "aggregate_id", "aggregate_seq",
		"schema_version", "event_type", "payload", "payload_digest",
		"payload_digest_scheme", "delivery_status", "attempts", "available_at",
		"last_error", "created_at", "delivered_at", "projection_cleanup_pending",
	}
)

const (
	relayAllowlistClaimProbeQuery = `
		SELECT * FROM ibex_core.evidence_outbox_claim_pending(
			$1::integer, $2::text[], $3::text[]
		)`
	relayAllowlistClaimQuery = `
		SELECT id::text, org_id::text, delivery_status, attempts, last_error,
		       projection_cleanup_pending
		FROM ibex_core.evidence_outbox_claim_pending(
			$1::integer, $2::text[], $3::text[]
		)`
	relayAllowlistRecoverProbeQuery = `
		SELECT ibex_core.evidence_outbox_recover_in_flight(
			$1::double precision, $2::text[], $3::text[]
		)`
	relayAllowlistDeliveredProbeQuery = `
		SELECT ibex_core.evidence_outbox_mark_delivered(
			$1::uuid, $2::integer, $3::text[], $4::text[]
		)`
	relayAllowlistFailureProbeQuery = `
		SELECT ibex_core.evidence_outbox_mark_failure(
			$1::uuid, $2::integer, $3::text, $4::text, $5::integer, $6::boolean,
			$7::text[], $8::text[]
		)`
	relayAllowlistUnfilteredClaimCall = `
		SELECT * FROM ibex_core.evidence_outbox_claim_pending_unfiltered($1::integer)`
	relayAllowlistUnfilteredRecoverCall = `
		SELECT ibex_core.evidence_outbox_recover_in_flight_unfiltered($1::double precision)`
	relayAllowlistUnfilteredDeliveredCall = `
		SELECT ibex_core.evidence_outbox_mark_delivered_unfiltered($1::uuid, $2::integer)`
	relayAllowlistUnfilteredFailureCall = `
		SELECT ibex_core.evidence_outbox_mark_failure_unfiltered(
			$1::uuid, $2::integer, $3::text, $4::text, $5::integer
		)`
	relayAllowlistLegacyClaimCall = `
		SELECT * FROM ibex_core.evidence_outbox_claim_pending_legacy($1::integer)`
)

// relayAllowlistIDs is the org/agent allowlist pair bound to one filtered relay
// call.
type relayAllowlistIDs struct {
	orgs   []string
	agents []string
}

func allowlist(orgID, agentID string) relayAllowlistIDs {
	return relayAllowlistIDs{orgs: []string{orgID}, agents: []string{agentID}}
}

type relayAllowlistTenants struct {
	orgA, orgB         string
	userA, userB       string
	agentA, agentB     string
	sessionA, sessionB string
}

type relayAllowlistFixture struct {
	db      *sql.DB
	dsn     string
	ctx     context.Context
	head    uint
	tenants relayAllowlistTenants
}

func newRelayAllowlistFixture(t *testing.T) *relayAllowlistFixture {
	t.Helper()
	ctx := context.Background()
	dsn := testDSN()
	db := openTestDB(t)
	t.Cleanup(func() { _ = db.Close() })
	resetSchema(t, db)
	if err := Up(dsn); err != nil {
		t.Fatalf("up: %v", err)
	}
	return &relayAllowlistFixture{
		db:      db,
		dsn:     dsn,
		ctx:     ctx,
		head:    requireHeadVersionAtLeast(t, dsn, relayOutboxAllowlistVersion),
		tenants: seedRelayAllowlistTenants(t, ctx, db),
	}
}

func seedRelayAllowlistTenants(t *testing.T, ctx context.Context, db *sql.DB) relayAllowlistTenants {
	t.Helper()
	var tenants relayAllowlistTenants
	err := withServiceAccount(ctx, db, func(tx *sql.Tx) error {
		var err error
		tenants.orgA, err = insertOrg(ctx, tx, "Relay Allowlist Org A", "relay-allow-org-a")
		if err != nil {
			return err
		}
		tenants.orgB, err = insertOrg(ctx, tx, "Relay Allowlist Org B", "relay-allow-org-b")
		if err != nil {
			return err
		}
		tenants.userA, tenants.agentA, tenants.sessionA, err = insertRelayAllowlistSubject(
			ctx, tx, relayAllowlistSubjectSeed{orgID: tenants.orgA, slug: "relay-allow-a"},
		)
		if err != nil {
			return err
		}
		tenants.userB, tenants.agentB, tenants.sessionB, err = insertRelayAllowlistSubject(
			ctx, tx, relayAllowlistSubjectSeed{orgID: tenants.orgB, slug: "relay-allow-b"},
		)
		return err
	})
	if err != nil {
		t.Fatalf("seed relay allowlist tenants: %v", err)
	}
	return tenants
}

type relayAllowlistSubjectSeed struct {
	orgID string
	slug  string
}

func insertRelayAllowlistSubject(
	ctx context.Context, tx *sql.Tx, seed relayAllowlistSubjectSeed,
) (userID, agentID, sessionID string, err error) {
	if err = tx.QueryRowContext(ctx, `
		INSERT INTO ibex_core.users (org_id, email, name)
		VALUES ($1::uuid, $2, $3)
		RETURNING id::text`,
		seed.orgID, seed.slug+"@example.com", "Relay Allowlist User",
	).Scan(&userID); err != nil {
		return "", "", "", err
	}
	if err = tx.QueryRowContext(ctx, `
		INSERT INTO ibex_core.agents (org_id, created_by, name, slug)
		VALUES ($1::uuid, $2::uuid, $3, $4)
		RETURNING id::text`,
		seed.orgID, userID, "Relay Allowlist Agent", seed.slug,
	).Scan(&agentID); err != nil {
		return "", "", "", err
	}
	if err = tx.QueryRowContext(ctx, `
		INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider)
		VALUES ($1::uuid, $2::uuid, 'gpt-4o', 'openai')
		RETURNING id::text`,
		seed.orgID, agentID,
	).Scan(&sessionID); err != nil {
		return "", "", "", err
	}
	return userID, agentID, sessionID, nil
}

type relayAllowlistRunSeed struct {
	orgID     string
	sessionID string
	requestID string
	agentID   sql.NullString
}

func relayAllowlistBoundAgent(id string) sql.NullString {
	return sql.NullString{String: id, Valid: true}
}

func (f *relayAllowlistFixture) insertRun(t *testing.T, seed relayAllowlistRunSeed) string {
	t.Helper()
	runID := uuid.NewString()
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		_, err := tx.ExecContext(f.ctx, `
			INSERT INTO ibex_core.evidence_runs
				(id, org_id, agent_id, session_id, request_id, trace_id)
			VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6)`,
			runID, seed.orgID, seed.agentID, seed.sessionID,
			seed.requestID, "trace-"+seed.requestID,
		)
		return err
	})
	if err != nil {
		t.Fatalf("insert evidence run %s: %v", seed.requestID, err)
	}
	return runID
}

type relayAllowlistOutboxSeed struct {
	orgID       string
	aggregateID string
}

func (f *relayAllowlistFixture) insertOutbox(t *testing.T, seed relayAllowlistOutboxSeed) string {
	t.Helper()
	outboxID := uuid.NewString()
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: the statement is a literal with $n placeholders and every flagged value is a bound argument.
		_, err := tx.ExecContext(f.ctx, `
			INSERT INTO ibex_core.evidence_outbox (
				id, org_id, event_id, aggregate_id, aggregate_seq, schema_version,
				event_type, payload, payload_digest, payload_digest_scheme
			) VALUES (
				$1::uuid, $2::uuid, $3::uuid, $4, 1, 'evidence.v1',
				'test.relay_allowlist', '{}'::jsonb, 'digest-1', 'postgres-jsonb-text/v1'
			)`,
			outboxID, seed.orgID, uuid.NewString(), seed.aggregateID,
		)
		return err
	})
	if err != nil {
		t.Fatalf("insert evidence outbox %s: %v", seed.aggregateID, err)
	}
	return outboxID
}

// insertRunWithOutbox persists one evidence run and returns the id of the
// matching outbox row (the run's request id is the outbox aggregate id).
func (f *relayAllowlistFixture) insertRunWithOutbox(t *testing.T, seed relayAllowlistRunSeed) string {
	t.Helper()
	f.insertRun(t, seed)
	return f.insertOutbox(t, relayAllowlistOutboxSeed{
		orgID:       seed.orgID,
		aggregateID: seed.requestID,
	})
}

type relayAllowlistOutboxState struct {
	deliveryStatus string
	attempts       int
	lastError      sql.NullString
	availableAt    time.Time
	claimedAt      sql.NullTime
	deliveredAt    sql.NullTime
	cleanupPending bool
}

func (f *relayAllowlistFixture) outboxState(t *testing.T, id string) relayAllowlistOutboxState {
	t.Helper()
	var state relayAllowlistOutboxState
	err := f.db.QueryRowContext(f.ctx, `
		SELECT delivery_status, attempts, last_error, available_at, claimed_at,
		       delivered_at, projection_cleanup_pending
		FROM ibex_core.evidence_outbox
		WHERE id = $1::uuid`, id,
	).Scan(
		&state.deliveryStatus, &state.attempts, &state.lastError,
		&state.availableAt, &state.claimedAt, &state.deliveredAt,
		&state.cleanupPending,
	)
	if err != nil {
		t.Fatalf("read outbox state %s: %v", id, err)
	}
	return state
}

// relayAllowlistExpectedState is the delivery status and attempt count a row
// must show.
type relayAllowlistExpectedState struct {
	status   string
	attempts int
}

// relayAllowlistInFlight describes an abandoned in-flight claim to force.
type relayAllowlistInFlight struct {
	id       string
	attempts int
}

// relayAllowlistOutboxUpdate is one service-account UPDATE against an outbox
// row, with the message used when it fails.
type relayAllowlistOutboxUpdate struct {
	what  string
	query string
	args  []any
}

func (f *relayAllowlistFixture) updateOutbox(t *testing.T, update relayAllowlistOutboxUpdate) {
	t.Helper()
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: update.query is a literal constant and every value is a bound parameter.
		_, err := tx.ExecContext(f.ctx, update.query, update.args...)
		return err
	})
	if err != nil {
		t.Fatalf("%s: %v", update.what, err)
	}
}

func (f *relayAllowlistFixture) forceInFlight(t *testing.T, inFlight relayAllowlistInFlight) {
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "force in-flight " + inFlight.id,
		query: `
			UPDATE ibex_core.evidence_outbox
			SET delivery_status = 'in_flight',
			    attempts = $2,
			    claimed_at = NOW() - INTERVAL '1 hour'
			WHERE id = $1::uuid`,
		args: []any{inFlight.id, inFlight.attempts},
	})
}

func (f *relayAllowlistFixture) makeAvailable(t *testing.T, id string) {
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "make outbox available " + id,
		query: `
			UPDATE ibex_core.evidence_outbox
			SET available_at = NOW() - INTERVAL '1 second'
			WHERE id = $1::uuid`,
		args: []any{id},
	})
}

func withRelayAllowlistRole(
	ctx context.Context, db *sql.DB, fn func(*sql.Tx) error,
) error {
	statement, err := roleStatement(relayAllowlistRole)
	if err != nil {
		return err
	}
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if _, err := tx.ExecContext(ctx, statement); err != nil {
		return fmt.Errorf("set role %s: %w", relayAllowlistRole, err)
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// relayAllowlistSQLCase is one statement expected to fail with a SQLSTATE.
type relayAllowlistSQLCase struct {
	code  string
	what  string
	query string
	args  []any
}

func allowlistInvalid(what, query string, args ...any) relayAllowlistSQLCase {
	return relayAllowlistSQLCase{code: "22023", what: what, query: query, args: args}
}

func allowlistDenied(what, query string, args ...any) relayAllowlistSQLCase {
	return relayAllowlistSQLCase{code: "42501", what: what, query: query, args: args}
}

func (f *relayAllowlistFixture) requireSQLState(t *testing.T, tc relayAllowlistSQLCase) {
	t.Helper()
	err := withRelayAllowlistRole(f.ctx, f.db, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- test fixture: query is a literal constant and every value is a bound parameter.
		_, execErr := tx.ExecContext(f.ctx, tc.query, tc.args...)
		return execErr
	})
	requireSQLState(t, err, tc.code, tc.what)
}

type relayAllowlistClaimedRow struct {
	id, orgID, deliveryStatus string
	attempts                  int
	lastError                 string
	cleanupPending            bool
}

// relayAllowlistClaimExpectation is the subset of a claimed row asserted by
// the tests.
type relayAllowlistClaimExpectation struct {
	id       string
	orgID    string
	status   string
	attempts int
}

// relayAllowlistClaimRequest is one claim call: its row limit and allowlist.
type relayAllowlistClaimRequest struct {
	limit int
	ids   relayAllowlistIDs
}

func (f *relayAllowlistFixture) claim(
	t *testing.T, req relayAllowlistClaimRequest,
) []relayAllowlistClaimedRow {
	t.Helper()
	var claimed []relayAllowlistClaimedRow
	err := withRelayAllowlistRole(f.ctx, f.db, func(tx *sql.Tx) error {
		rows, err := tx.QueryContext(f.ctx, relayAllowlistClaimQuery,
			req.limit, pq.Array(req.ids.orgs), pq.Array(req.ids.agents))
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var row relayAllowlistClaimedRow
			if err := rows.Scan(
				&row.id, &row.orgID, &row.deliveryStatus, &row.attempts, &row.lastError,
				&row.cleanupPending,
			); err != nil {
				return err
			}
			claimed = append(claimed, row)
		}
		return rows.Err()
	})
	if err != nil {
		t.Fatalf("claim relay allowlist: %v", err)
	}
	return claimed
}

// relayAllowlistProbe is one scalar function call executed as the relay role.
type relayAllowlistProbe struct {
	what  string
	query string
	args  []any
}

func (f *relayAllowlistFixture) probeInt64(t *testing.T, probe relayAllowlistProbe) int64 {
	t.Helper()
	var got int64
	err := withRelayAllowlistRole(f.ctx, f.db, func(tx *sql.Tx) error {
		return tx.QueryRowContext(f.ctx, probe.query, probe.args...).Scan(&got)
	})
	if err != nil {
		t.Fatalf("%s: %v", probe.what, err)
	}
	return got
}

// relayAllowlistRecover is one recover call: how old a claim must be and the
// allowlist to recover within.
type relayAllowlistRecover struct {
	secs float64
	ids  relayAllowlistIDs
}

func (f *relayAllowlistFixture) recover(t *testing.T, args relayAllowlistRecover) int64 {
	return f.probeInt64(t, relayAllowlistProbe{
		what:  "recover relay allowlist",
		query: relayAllowlistRecoverProbeQuery,
		args:  []any{args.secs, pq.Array(args.ids.orgs), pq.Array(args.ids.agents)},
	})
}

// relayAllowlistMark is one delivered/failure mark: the row, its expected
// attempt count, and the allowlist to mark within.
type relayAllowlistMark struct {
	id       string
	attempts int
	ids      relayAllowlistIDs
}

func (f *relayAllowlistFixture) markDelivered(t *testing.T, mark relayAllowlistMark) int64 {
	return f.probeInt64(t, relayAllowlistProbe{
		what:  "mark relay allowlist delivered",
		query: relayAllowlistDeliveredProbeQuery,
		args:  []any{mark.id, mark.attempts, pq.Array(mark.ids.orgs), pq.Array(mark.ids.agents)},
	})
}

// relayAllowlistFailure is one failure mark plus the status, error, retry
// delay, and cleanup obligation it records.
type relayAllowlistFailure struct {
	mark           relayAllowlistMark
	status         string
	lastError      string
	delaySecs      int
	cleanupPending bool
}

func (f *relayAllowlistFixture) markFailure(t *testing.T, args relayAllowlistFailure) int64 {
	return f.probeInt64(t, relayAllowlistProbe{
		what:  "mark relay allowlist failure",
		query: relayAllowlistFailureProbeQuery,
		args: []any{
			args.mark.id, args.mark.attempts, args.status, args.lastError, args.delaySecs,
			args.cleanupPending, pq.Array(args.mark.ids.orgs), pq.Array(args.mark.ids.agents),
		},
	})
}

func TestRelayOutboxAllowlist_UpDownUp(t *testing.T) {
	f := newRelayAllowlistFixture(t)

	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistFilteredSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistHelperSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistUnfilteredSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistOriginalUnfilteredSignatures, want: false})

	downToVersion(t, f.dsn, relayAllowlistPreviousVersion(t))

	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistFilteredSignatures, want: false})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistHelperSignatures, want: false})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistUnfilteredSignatures[0:4], want: false})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistOriginalUnfilteredSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayAllowlistLegacySignature},
		want:       true,
	})

	for _, signature := range relayAllowlistOriginalUnfilteredSignatures {
		f.requireExecute(t, relayAllowlistGrant{signature: signature, role: relayAllowlistRole, want: true})
		f.requireExecute(t, relayAllowlistGrant{signature: signature, role: "ibex_app", want: false})
		f.requirePublicExecute(t, relayAllowlistPublicGrant{signature: signature, want: false})
	}
	f.requireExecute(t, relayAllowlistGrant{signature: relayAllowlistLegacySignature, role: relayAllowlistRole, want: false})
	f.requireExecute(t, relayAllowlistGrant{signature: relayAllowlistLegacySignature, role: "ibex_app", want: false})
	f.requirePublicExecute(t, relayAllowlistPublicGrant{signature: relayAllowlistLegacySignature, want: false})

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up after down: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistFilteredSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistHelperSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistUnfilteredSignatures, want: true})
	f.requireFunctionsPresent(t, relayAllowlistPresence{signatures: relayAllowlistOriginalUnfilteredSignatures, want: false})
}

// migrationVersion parses the numeric version out of an up-migration file
// name; ok is false for directories, down migrations, and non-migration files.
func migrationVersion(entry fs.DirEntry) (version uint, ok bool) {
	if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".up.sql") {
		return 0, false
	}
	match := upMigrationPattern.FindStringSubmatch(entry.Name())
	if match == nil {
		return 0, false
	}
	parsed, err := strconv.Atoi(match[1])
	if err != nil {
		return 0, false
	}
	return uint(parsed), true
}

func relayAllowlistMigrationVersions(t *testing.T) []uint {
	t.Helper()
	entries, err := migrationFiles.ReadDir(".")
	if err != nil {
		t.Fatalf("read migrations: %v", err)
	}
	var versions []uint
	for _, entry := range entries {
		if version, ok := migrationVersion(entry); ok {
			versions = append(versions, version)
		}
	}
	return versions
}

func relayAllowlistPreviousVersion(t *testing.T) uint {
	t.Helper()
	var previous uint
	for _, version := range relayAllowlistMigrationVersions(t) {
		if version < relayOutboxAllowlistVersion && version > previous {
			previous = version
		}
	}
	if previous == 0 {
		t.Fatal("no migration precedes the relay outbox allowlist migration")
	}
	return previous
}

// relayAllowlistFunctionGroup is one function family and the grants it must
// hold: SECURITY DEFINER or not, and EXECUTE for the relay role or nobody.
type relayAllowlistFunctionGroup struct {
	signatures   []string
	definer      bool
	relayExecute bool
}

func (g relayAllowlistFunctionGroup) allowedRoles() []string {
	if !g.relayExecute {
		return nil
	}
	return []string{relayAllowlistRole}
}

func TestRelayOutboxAllowlist_DefinitionAndGrants(t *testing.T) {
	f := newRelayAllowlistFixture(t)

	groups := []relayAllowlistFunctionGroup{
		{signatures: relayAllowlistFilteredSignatures, definer: true, relayExecute: true},
		{signatures: relayAllowlistHelperSignatures, definer: false},
		{signatures: relayAllowlistUnfilteredSignatures, definer: true},
	}
	for _, group := range groups {
		f.requireFunctionAttributes(t, relayAllowlistAttributes{
			signatures: group.signatures,
			owner:      "ibex_service",
			definer:    group.definer,
		})
		f.requireExecuteMatrix(t, group)
	}
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistOriginalUnfilteredSignatures,
		want:       false,
	})

	f.requireUnfilteredCallsDenied(t)
	f.requireDirectReadsDenied(t)
	f.requireClaimShape(t)
}

// relayAllowlistCall is one unfiltered/legacy function call that must be
// denied to the relay role.
type relayAllowlistCall struct {
	name  string
	query string
	args  []any
}

func (f *relayAllowlistFixture) requireUnfilteredCallsDenied(t *testing.T) {
	t.Helper()
	calls := []relayAllowlistCall{
		{name: "unfiltered claim", query: relayAllowlistUnfilteredClaimCall, args: []any{1}},
		{name: "unfiltered recover", query: relayAllowlistUnfilteredRecoverCall, args: []any{60.0}},
		{name: "unfiltered mark delivered", query: relayAllowlistUnfilteredDeliveredCall,
			args: []any{uuid.NewString(), 1}},
		{name: "unfiltered mark failure", query: relayAllowlistUnfilteredFailureCall,
			args: []any{uuid.NewString(), 1, "failed", "x", 1}},
		{name: "legacy claim", query: relayAllowlistLegacyClaimCall, args: []any{1}},
	}
	for _, call := range calls {
		f.requireSQLState(t, allowlistDenied("relay execute "+call.name, call.query, call.args...))
	}
}

func (f *relayAllowlistFixture) requireDirectReadsDenied(t *testing.T) {
	t.Helper()
	for _, query := range []string{
		`SELECT COUNT(*) FROM ibex_core.evidence_outbox`,
		`SELECT COUNT(*) FROM ibex_core.evidence_runs`,
		`SELECT COUNT(*) FROM ibex_core.agents`,
	} {
		f.requireSQLState(t, allowlistDenied("relay direct table read: "+query, query))
	}
}

func (f *relayAllowlistFixture) requireClaimShape(t *testing.T) {
	t.Helper()
	f.requireClaimColumns(t, relayAllowlistClaimColumns)
}

func (f *relayAllowlistFixture) requireClaimColumns(t *testing.T, want []string) {
	t.Helper()
	err := withRelayAllowlistRole(f.ctx, f.db, func(tx *sql.Tx) error {
		rows, err := tx.QueryContext(f.ctx, relayAllowlistClaimProbeQuery,
			1, pq.Array([]string{uuid.NewString()}), pq.Array([]string{uuid.NewString()}))
		if err != nil {
			return err
		}
		defer rows.Close()
		columns, err := rows.Columns()
		if err != nil {
			return err
		}
		if !slices.Equal(columns, want) {
			return fmt.Errorf("claim result columns = %v, want %v", columns, want)
		}
		return rows.Err()
	})
	if err != nil {
		t.Fatalf("claim probe as relay: %v", err)
	}
}

// relayAllowlistPresence is a set of signatures expected to exist or not.
type relayAllowlistPresence struct {
	signatures []string
	want       bool
}

func (f *relayAllowlistFixture) requireFunctionsPresent(t *testing.T, presence relayAllowlistPresence) {
	t.Helper()
	for _, signature := range presence.signatures {
		var exists bool
		err := f.db.QueryRowContext(f.ctx,
			`SELECT to_regprocedure($1) IS NOT NULL`, signature,
		).Scan(&exists)
		if err != nil {
			t.Fatalf("check function %s existence: %v", signature, err)
		}
		if exists != presence.want {
			t.Fatalf("function %s exists = %v, want %v", signature, exists, presence.want)
		}
	}
}

// relayAllowlistAttributes is a set of signatures whose owner, SECURITY
// DEFINER flag, and pinned search_path are asserted.
type relayAllowlistAttributes struct {
	signatures []string
	owner      string
	definer    bool
}

func (f *relayAllowlistFixture) requireFunctionAttributes(
	t *testing.T, attrs relayAllowlistAttributes,
) {
	t.Helper()
	for _, signature := range attrs.signatures {
		var owner string
		var definer bool
		var config []string
		err := f.db.QueryRowContext(f.ctx, `
			SELECT pg_get_userbyid(p.proowner), p.prosecdef,
			       COALESCE(p.proconfig, '{}'::text[])
			FROM pg_proc p
			WHERE p.oid = $1::regprocedure`, signature,
		).Scan(&owner, &definer, pq.Array(&config))
		if err != nil {
			t.Fatalf("function attributes %s: %v", signature, err)
		}
		if owner != attrs.owner {
			t.Fatalf("%s owner = %q, want %q", signature, owner, attrs.owner)
		}
		if definer != attrs.definer {
			t.Fatalf("%s prosecdef = %v, want %v", signature, definer, attrs.definer)
		}
		if !slices.Contains(config, "search_path=ibex_core, pg_temp") {
			t.Fatalf("%s proconfig = %v, want pinned search_path", signature, config)
		}
	}
}

// relayAllowlistGrant is one role's EXECUTE expectation on one signature.
type relayAllowlistGrant struct {
	signature string
	role      string
	want      bool
}

// relayAllowlistPublicGrant is the PUBLIC EXECUTE expectation on one
// signature.
type relayAllowlistPublicGrant struct {
	signature string
	want      bool
}

// requireExecuteMatrix asserts EXECUTE for every capability role: only the
// roles allowed by the group may execute, and PUBLIC never may.
func (f *relayAllowlistFixture) requireExecuteMatrix(
	t *testing.T, group relayAllowlistFunctionGroup,
) {
	t.Helper()
	allowed := group.allowedRoles()
	for _, signature := range group.signatures {
		f.requireExecuteForRoles(t, signature, allowed)
		f.requirePublicExecute(t, relayAllowlistPublicGrant{signature: signature})
	}
}

func (f *relayAllowlistFixture) requireExecuteForRoles(
	t *testing.T, signature string, allowed []string,
) {
	t.Helper()
	for _, roleName := range capabilityRoles {
		f.requireRoleExecute(t, signature, roleName, slices.Contains(allowed, roleName))
	}
}

func (f *relayAllowlistFixture) requireRoleExecute(
	t *testing.T, signature, roleName string, want bool,
) {
	t.Helper()
	if !roleExists(t, f.db, roleName) {
		if want {
			t.Fatalf("capability role %s is missing", roleName)
		}
		return
	}
	f.requireExecute(t, relayAllowlistGrant{signature: signature, role: roleName, want: want})
}

// relayAllowlistBoolProbe is one boolean query with its expected result.
type relayAllowlistBoolProbe struct {
	what  string
	query string
	args  []any
	want  bool
}

func (f *relayAllowlistFixture) requireBool(t *testing.T, probe relayAllowlistBoolProbe) {
	t.Helper()
	var got bool
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: probe.query is a literal constant and every value is a bound parameter.
	err := f.db.QueryRowContext(f.ctx, probe.query, probe.args...).Scan(&got)
	if err != nil {
		t.Fatalf("%s: %v", probe.what, err)
	}
	if got != probe.want {
		t.Fatalf("%s = %v, want %v", probe.what, got, probe.want)
	}
}

func (f *relayAllowlistFixture) requireExecute(t *testing.T, grant relayAllowlistGrant) {
	f.requireBool(t, relayAllowlistBoolProbe{
		what:  fmt.Sprintf("%s EXECUTE on %s", grant.role, grant.signature),
		query: `SELECT has_function_privilege($1::name, $2::regprocedure, 'EXECUTE')`,
		args:  []any{grant.role, grant.signature},
		want:  grant.want,
	})
}

func (f *relayAllowlistFixture) requirePublicExecute(t *testing.T, grant relayAllowlistPublicGrant) {
	f.requireBool(t, relayAllowlistBoolProbe{
		what: fmt.Sprintf("PUBLIC EXECUTE on %s", grant.signature),
		query: `
			SELECT EXISTS (
				SELECT 1
				FROM pg_proc p,
				     aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
				WHERE p.oid = $1::regprocedure
				  AND acl.grantee = 0
				  AND acl.privilege_type = 'EXECUTE'
			)`,
		args: []any{grant.signature},
		want: grant.want,
	})
}

func TestRelayOutboxAllowlist_ClaimScopesByOrgAndAgent(t *testing.T) {
	f := newRelayAllowlistFixture(t)
	tns := f.tenants

	reqA := "req-allow-a-" + uuid.NewString()
	reqB := "req-allow-b-" + uuid.NewString()
	reqOrphan := "req-allow-orphan-" + uuid.NewString()
	reqNullAgent := "req-allow-null-agent-" + uuid.NewString()
	reqMismatch := "req-allow-mismatch-" + uuid.NewString()

	idA := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA, requestID: reqA,
		agentID: relayAllowlistBoundAgent(tns.agentA),
	})
	idB := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgB, sessionID: tns.sessionB, requestID: reqB,
		agentID: relayAllowlistBoundAgent(tns.agentB),
	})
	idOrphan := f.insertOutbox(t, relayAllowlistOutboxSeed{orgID: tns.orgA, aggregateID: reqOrphan})
	idNullAgent := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA, requestID: reqNullAgent,
		agentID: sql.NullString{},
	})
	idMismatch := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA, requestID: reqMismatch,
		agentID: relayAllowlistBoundAgent(tns.agentB),
	})

	allIDs := []string{idA, idB, idOrphan, idNullAgent, idMismatch}
	pending := relayAllowlistExpectedState{status: "pending", attempts: 0}
	f.requireRowsState(t, allIDs, pending)

	if got := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: allowlist(tns.orgA, tns.agentB)}); len(got) != 0 {
		t.Fatalf("wrong-agent claim returned %d rows, want 0: %+v", len(got), got)
	}
	f.requireRowsState(t, allIDs, pending)

	claimed := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: allowlist(tns.orgA, tns.agentA)})
	f.requireClaimedRow(t, claimed, relayAllowlistClaimExpectation{
		id: idA, orgID: tns.orgA, status: "in_flight", attempts: 1,
	})
	f.requireRowState(t, idA, relayAllowlistExpectedState{status: "in_flight", attempts: 1})
	f.requireRowsState(t, []string{idB, idOrphan, idNullAgent, idMismatch}, pending)

	if got := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: allowlist(tns.orgA, tns.agentA)}); len(got) != 0 {
		t.Fatalf("repeat claim returned %d rows, want 0: %+v", len(got), got)
	}
	f.requireRowsState(t, []string{idB, idOrphan, idNullAgent, idMismatch}, pending)
}

func (f *relayAllowlistFixture) requireRowsState(
	t *testing.T, ids []string, want relayAllowlistExpectedState,
) {
	t.Helper()
	for _, id := range ids {
		f.requireRowState(t, id, want)
	}
}

func (f *relayAllowlistFixture) requireRowState(
	t *testing.T, id string, want relayAllowlistExpectedState,
) relayAllowlistOutboxState {
	t.Helper()
	state := f.outboxState(t, id)
	if state.deliveryStatus != want.status {
		t.Fatalf("outbox %s status = %q, want %q", id, state.deliveryStatus, want.status)
	}
	if state.attempts != want.attempts {
		t.Fatalf("outbox %s attempts = %d, want %d", id, state.attempts, want.attempts)
	}
	return state
}

func (f *relayAllowlistFixture) requireClaimedRow(
	t *testing.T, claimed []relayAllowlistClaimedRow, want relayAllowlistClaimExpectation,
) {
	t.Helper()
	if len(claimed) != 1 {
		t.Fatalf("claim returned %d rows, want 1: %+v", len(claimed), claimed)
	}
	got := claimed[0]
	if got.id != want.id {
		t.Fatalf("claimed id = %s, want %s", got.id, want.id)
	}
	if got.orgID != want.orgID {
		t.Fatalf("claimed org = %s, want %s", got.orgID, want.orgID)
	}
	if got.deliveryStatus != want.status {
		t.Fatalf("claimed status = %s, want %s", got.deliveryStatus, want.status)
	}
	if got.attempts != want.attempts {
		t.Fatalf("claimed attempts = %d, want %d", got.attempts, want.attempts)
	}
}

func requireLastError(t *testing.T, state relayAllowlistOutboxState, want string) {
	t.Helper()
	if !state.lastError.Valid {
		t.Fatalf("last_error = %+v, want %q", state.lastError, want)
	}
	if state.lastError.String != want {
		t.Fatalf("last_error = %q, want %q", state.lastError.String, want)
	}
}

func requireNoLastError(t *testing.T, state relayAllowlistOutboxState) {
	t.Helper()
	if state.lastError.Valid {
		t.Fatalf("last_error = %+v, want unset", state.lastError)
	}
}

func requireCleanupPending(t *testing.T, state relayAllowlistOutboxState, want bool) {
	t.Helper()
	if state.cleanupPending != want {
		t.Fatalf("projection_cleanup_pending = %v, want %v", state.cleanupPending, want)
	}
}

func requireDeliveredAt(t *testing.T, state relayAllowlistOutboxState) {
	t.Helper()
	if !state.deliveredAt.Valid {
		t.Fatalf("delivered_at = %+v, want set", state.deliveredAt)
	}
}

func requireNoDeliveredAt(t *testing.T, state relayAllowlistOutboxState) {
	t.Helper()
	if state.deliveredAt.Valid {
		t.Fatalf("delivered_at = %+v, want unset", state.deliveredAt)
	}
}

func requireAvailableAfter(t *testing.T, state relayAllowlistOutboxState, delay time.Duration) {
	t.Helper()
	if state.availableAt.Before(time.Now().Add(delay)) {
		t.Fatalf("available_at = %v, want at least %v in the future", state.availableAt, delay)
	}
}

// relayAllowlistScoping is a fixture with one outbox row per tenant, both
// forced into an abandoned in-flight claim.
type relayAllowlistScoping struct {
	f   *relayAllowlistFixture
	idA string
	idB string
}

func newRelayAllowlistScoping(t *testing.T) *relayAllowlistScoping {
	t.Helper()
	f := newRelayAllowlistFixture(t)
	tns := f.tenants
	scoping := &relayAllowlistScoping{f: f}
	scoping.idA = f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-mark-a-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
	scoping.idB = f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgB, sessionID: tns.sessionB,
		requestID: "req-mark-b-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentB),
	})
	f.forceInFlight(t, relayAllowlistInFlight{id: scoping.idA, attempts: 1})
	f.forceInFlight(t, relayAllowlistInFlight{id: scoping.idB, attempts: 1})
	return scoping
}

func TestRelayOutboxAllowlist_RecoverScopesByAllowlist(t *testing.T) {
	s := newRelayAllowlistScoping(t)
	f := s.f
	tns := f.tenants

	if got := f.recover(t, relayAllowlistRecover{secs: 60, ids: allowlist(tns.orgA, tns.agentA)}); got != 1 {
		t.Fatalf("recover with A allowlist = %d, want 1", got)
	}
	f.requireRowState(t, s.idA, relayAllowlistExpectedState{status: "pending", attempts: 1})
	f.requireRowState(t, s.idB, relayAllowlistExpectedState{status: "in_flight", attempts: 1})
}

func TestRelayOutboxAllowlist_MarkScopesByAllowlist(t *testing.T) {
	s := newRelayAllowlistScoping(t)
	f := s.f
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	orgBWithAgentA := allowlist(tns.orgB, tns.agentA)

	if got := f.markDelivered(t, relayAllowlistMark{id: s.idB, attempts: 1, ids: idsA}); got != 0 {
		t.Fatalf("out-of-allowlist delivered mark = %d, want 0", got)
	}
	if got := f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: s.idB, attempts: 1, ids: idsA},
		status:         "failed",
		lastError:      "not-allowed",
		delaySecs:      1,
		cleanupPending: true,
	}); got != 0 {
		t.Fatalf("out-of-allowlist failure mark = %d, want 0", got)
	}
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idB, attempts: 1, ids: orgBWithAgentA}); got != 0 {
		t.Fatalf("wrong-agent delivered mark = %d, want 0", got)
	}
	if got := f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: s.idB, attempts: 1, ids: orgBWithAgentA},
		status:         "poison",
		lastError:      "wrong-agent",
		delaySecs:      1,
		cleanupPending: true,
	}); got != 0 {
		t.Fatalf("wrong-agent failure mark = %d, want 0", got)
	}
	stateB := f.requireRowState(t, s.idB, relayAllowlistExpectedState{status: "in_flight", attempts: 1})
	requireNoLastError(t, stateB)
	requireNoDeliveredAt(t, stateB)
	requireCleanupPending(t, stateB, false)
}

func TestRelayOutboxAllowlist_WrongAllowlistCannotClearCleanupFlag(t *testing.T) {
	s := newRelayAllowlistScoping(t)
	f := s.f
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "arm cleanup flag on B",
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = TRUE, last_error = 'keep'
			WHERE id = $1::uuid`,
		args: []any{s.idB},
	})
	if got := f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: s.idB, attempts: 1, ids: idsA},
		status:         "failed",
		lastError:      "clear-wrong-tenant",
		delaySecs:      1,
		cleanupPending: false,
	}); got != 0 {
		t.Fatalf("out-of-allowlist failure clear = %d, want 0", got)
	}
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idB, attempts: 1, ids: idsA}); got != 0 {
		t.Fatalf("out-of-allowlist delivered clear = %d, want 0", got)
	}
	stateB := f.requireRowState(t, s.idB, relayAllowlistExpectedState{status: "in_flight", attempts: 1})
	requireLastError(t, stateB, "keep")
	requireCleanupPending(t, stateB, true)
}

func TestRelayOutboxAllowlist_ClaimReplayAndDeliveredLifecycle(t *testing.T) {
	s := newRelayAllowlistScoping(t)
	f := s.f
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)

	if got := f.recover(t, relayAllowlistRecover{secs: 60, ids: idsA}); got != 1 {
		t.Fatalf("recover with A allowlist = %d, want 1", got)
	}
	claimedA := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: idsA})
	f.requireClaimedRow(t, claimedA, relayAllowlistClaimExpectation{
		id: s.idA, orgID: tns.orgA, status: "in_flight", attempts: 2,
	})
	stateA := f.requireRowState(t, s.idA, relayAllowlistExpectedState{status: "in_flight", attempts: 2})
	requireCleanupPending(t, stateA, false)

	if got := f.markFailure(t, relayAllowlistFailure{
		mark:           relayAllowlistMark{id: s.idA, attempts: 2, ids: idsA},
		status:         "failed",
		lastError:      "retry-me",
		delaySecs:      30,
		cleanupPending: true,
	}); got != 1 {
		t.Fatalf("allowed failure mark = %d, want 1", got)
	}
	stateA = f.requireRowState(t, s.idA, relayAllowlistExpectedState{status: "failed", attempts: 2})
	requireLastError(t, stateA, "retry-me")
	requireAvailableAfter(t, stateA, 10*time.Second)
	requireCleanupPending(t, stateA, true)
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idA, attempts: 2, ids: idsA}); got != 0 {
		t.Fatalf("delivered mark while failed = %d, want 0", got)
	}

	f.makeAvailable(t, s.idA)
	replayed := f.claim(t, relayAllowlistClaimRequest{limit: 10, ids: idsA})
	f.requireClaimedRow(t, replayed, relayAllowlistClaimExpectation{
		id: s.idA, orgID: tns.orgA, status: "in_flight", attempts: 3,
	})
	stateA = f.outboxState(t, s.idA)
	requireCleanupPending(t, stateA, true)
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idA, attempts: 2, ids: idsA}); got != 0 {
		t.Fatalf("stale-attempt delivered mark = %d, want 0", got)
	}
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idA, attempts: 3, ids: idsA}); got != 1 {
		t.Fatalf("allowed delivered mark = %d, want 1", got)
	}
	stateA = f.requireRowState(t, s.idA, relayAllowlistExpectedState{status: "delivered", attempts: 3})
	requireNoLastError(t, stateA)
	requireDeliveredAt(t, stateA)
	requireCleanupPending(t, stateA, false)
	if got := f.markDelivered(t, relayAllowlistMark{id: s.idA, attempts: 3, ids: idsA}); got != 0 {
		t.Fatalf("repeat delivered mark = %d, want 0", got)
	}
}

func TestRelayOutboxAllowlist_MarkPoisonTerminal(t *testing.T) {
	s := newRelayAllowlistScoping(t)
	f := s.f
	tns := f.tenants
	idsA := allowlist(tns.orgA, tns.agentA)

	idPoison := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-mark-poison-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
	f.forceInFlight(t, relayAllowlistInFlight{id: idPoison, attempts: 1})
	if got := f.markFailure(t, relayAllowlistFailure{
		mark:      relayAllowlistMark{id: idPoison, attempts: 1, ids: idsA},
		status:    "poison",
		lastError: "terminal",
		delaySecs: 5,
	}); got != 1 {
		t.Fatalf("allowed poison mark = %d, want 1", got)
	}
	statePoison := f.requireRowState(t, idPoison, relayAllowlistExpectedState{status: "poison", attempts: 1})
	requireLastError(t, statePoison, "terminal")
	requireAvailableAfter(t, statePoison, time.Second)
}

func TestRelayOutboxAllowlist_Validation(t *testing.T) {
	f := newRelayAllowlistFixture(t)
	t.Run("invalid allowlist arrays", func(t *testing.T) { f.requireInvalidAllowlistArrays(t) })
	t.Run("invalid claim limits", func(t *testing.T) { f.requireInvalidClaimLimits(t) })
	t.Run("invalid recover seconds", func(t *testing.T) { f.requireInvalidRecoverSecs(t) })
	t.Run("invalid delivered arguments", func(t *testing.T) { f.requireInvalidDeliveredArgs(t) })
	t.Run("invalid failure arguments", func(t *testing.T) { f.requireInvalidFailureArgs(t) })
	t.Run("boundary claim accepted", func(t *testing.T) { f.requireBoundaryClaimAccepted(t) })
}

func (f *relayAllowlistFixture) requireInvalidAllowlistArrays(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	validID := uuid.NewString()
	validUUID := uuid.NewString()
	largeAllowlist := make([]string, 257)
	for i := range largeAllowlist {
		largeAllowlist[i] = uuid.NewString()
	}
	cases := []struct {
		name  string
		value any
	}{
		{"null array", nil},
		{"empty array", pq.Array([]string{})},
		{"null element", "{" + validUUID + ",NULL}"},
		{"empty element", pq.Array([]string{""})},
		{"invalid text", pq.Array([]string{"not-a-uuid"})},
		{"uppercase uuid", pq.Array([]string{strings.ToUpper(validUUID)})},
		{"uuid without hyphens", pq.Array([]string{strings.ReplaceAll(validUUID, "-", "")})},
		{"nil uuid", pq.Array([]string{"00000000-0000-0000-0000-000000000000"})},
		{"duplicate uuid", pq.Array([]string{validUUID, validUUID})},
		{"more than 256", pq.Array(largeAllowlist)},
	}
	for _, tc := range cases {
		f.requireSQLState(t, allowlistInvalid(tc.name+": claim p_org_ids",
			relayAllowlistClaimProbeQuery, 1, tc.value, pq.Array(valid.agents)))
		f.requireSQLState(t, allowlistInvalid(tc.name+": claim p_agent_ids",
			relayAllowlistClaimProbeQuery, 1, pq.Array(valid.orgs), tc.value))
		f.requireSQLState(t, allowlistInvalid(tc.name+": recover p_org_ids",
			relayAllowlistRecoverProbeQuery, 60.0, tc.value, pq.Array(valid.agents)))
		f.requireSQLState(t, allowlistInvalid(tc.name+": recover p_agent_ids",
			relayAllowlistRecoverProbeQuery, 60.0, pq.Array(valid.orgs), tc.value))
		f.requireSQLState(t, allowlistInvalid(tc.name+": mark_delivered p_org_ids",
			relayAllowlistDeliveredProbeQuery, validID, 1, tc.value, pq.Array(valid.agents)))
		f.requireSQLState(t, allowlistInvalid(tc.name+": mark_delivered p_agent_ids",
			relayAllowlistDeliveredProbeQuery, validID, 1, pq.Array(valid.orgs), tc.value))
		f.requireSQLState(t, allowlistInvalid(tc.name+": mark_failure p_org_ids",
			relayAllowlistFailureProbeQuery, validID, 1, "failed", "err", 1, false,
			tc.value, pq.Array(valid.agents)))
		f.requireSQLState(t, allowlistInvalid(tc.name+": mark_failure p_agent_ids",
			relayAllowlistFailureProbeQuery, validID, 1, "failed", "err", 1, false,
			pq.Array(valid.orgs), tc.value))
	}
}

func (f *relayAllowlistFixture) requireInvalidClaimLimits(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	for _, tc := range []struct {
		name  string
		limit any
	}{
		{"null limit", nil},
		{"zero limit", 0},
		{"negative limit", -1},
		{"oversized limit", 257},
	} {
		f.requireSQLState(t, allowlistInvalid("claim "+tc.name, relayAllowlistClaimProbeQuery,
			tc.limit, pq.Array(valid.orgs), pq.Array(valid.agents)))
	}
}

func (f *relayAllowlistFixture) requireInvalidRecoverSecs(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	for _, tc := range []struct {
		name string
		secs any
	}{
		{"null secs", nil},
		{"zero secs", 0.0},
		{"negative secs", -1.0},
	} {
		f.requireSQLState(t, allowlistInvalid("recover "+tc.name, relayAllowlistRecoverProbeQuery,
			tc.secs, pq.Array(valid.orgs), pq.Array(valid.agents)))
	}
}

func (f *relayAllowlistFixture) requireInvalidDeliveredArgs(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	validID := uuid.NewString()
	for _, tc := range []struct {
		name     string
		id       any
		attempts any
	}{
		{"null id", nil, 1},
		{"null attempts", validID, nil},
		{"zero attempts", validID, 0},
		{"negative attempts", validID, -1},
	} {
		f.requireSQLState(t, allowlistInvalid("mark_delivered "+tc.name,
			relayAllowlistDeliveredProbeQuery,
			tc.id, tc.attempts, pq.Array(valid.orgs), pq.Array(valid.agents)))
	}
}

func (f *relayAllowlistFixture) requireInvalidFailureArgs(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	validID := uuid.NewString()
	for _, tc := range []struct {
		name      string
		id        any
		attempts  any
		status    any
		delaySecs any
	}{
		{"null id", nil, 1, "failed", 1},
		{"null attempts", validID, nil, "failed", 1},
		{"zero attempts", validID, 0, "failed", 1},
		{"null status", validID, 1, nil, 1},
		{"empty status", validID, 1, "", 1},
		{"pending status", validID, 1, "pending", 1},
		{"delivered status", validID, 1, "delivered", 1},
		{"unknown status", validID, 1, "poisonx", 1},
		{"null delay", validID, 1, "failed", nil},
		{"zero delay", validID, 1, "failed", 0},
		{"negative delay", validID, 1, "failed", -1},
	} {
		f.requireSQLState(t, allowlistInvalid("mark_failure "+tc.name,
			relayAllowlistFailureProbeQuery,
			tc.id, tc.attempts, tc.status, "err", tc.delaySecs, false,
			pq.Array(valid.orgs), pq.Array(valid.agents)))
	}
	f.requireSQLState(t, allowlistInvalid("mark_failure null cleanup",
		relayAllowlistFailureProbeQuery,
		validID, 1, "failed", "err", 1, nil,
		pq.Array(valid.orgs), pq.Array(valid.agents)))
}

func (f *relayAllowlistFixture) requireBoundaryClaimAccepted(t *testing.T) {
	t.Helper()
	claimed := f.claim(t, relayAllowlistClaimRequest{
		limit: 256,
		ids:   allowlist(f.tenants.orgA, f.tenants.agentA),
	})
	if len(claimed) != 0 {
		t.Fatalf("valid boundary claim returned %d rows, want 0", len(claimed))
	}
}
