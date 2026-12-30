//go:build integration

package postgres

import (
	"database/sql"
	"strings"
	"testing"

	"github.com/google/uuid"
	"github.com/lib/pq"
)

const (
	relayCleanupBacklogVersion      = 90
	relayCleanupBacklogIndexVersion = 91
	relayCleanupBacklogGuardVersion = 92
	relayCleanupCountSignature      = "ibex_core.evidence_outbox_count_cleanup_pending(text[],text[])"
	relayCleanupBacklogIndex        = "idx_evidence_outbox_cleanup_pending"
	relayCleanupIndexShape          = "ON ibex_core.evidence_outbox USING btree (org_id) WHERE projection_cleanup_pending"
	relayCleanupCountQuery          = `
		SELECT ibex_core.evidence_outbox_count_cleanup_pending(
			$1::text[], $2::text[]
		)`
)

func newRelayCleanupBacklogFixture(t *testing.T) *relayAllowlistFixture {
	t.Helper()
	f := newRelayCleanupFixture(t)
	if f.head < relayCleanupBacklogGuardVersion {
		t.Fatalf("head version = %d, want >= %d", f.head, relayCleanupBacklogGuardVersion)
	}
	return f
}

func (f *relayAllowlistFixture) countCleanupPending(
	t *testing.T, ids relayAllowlistIDs,
) int64 {
	t.Helper()
	return f.probeInt64(t, relayAllowlistProbe{
		what:  "count relay cleanup backlog",
		query: relayCleanupCountQuery,
		args:  []any{pq.Array(ids.orgs), pq.Array(ids.agents)},
	})
}

func requireInt64(t *testing.T, what string, got, want int64) {
	t.Helper()
	if got != want {
		t.Fatalf("%s = %d, want %d", what, got, want)
	}
}

func (f *relayAllowlistFixture) requireCountFunctionPresent(t *testing.T, want bool) {
	t.Helper()
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayCleanupCountSignature}, want: want,
	})
}

func (f *relayAllowlistFixture) requireBacklogIndexValid(t *testing.T) {
	t.Helper()
	var exists, valid, ready bool
	var definition string
	err := f.db.QueryRowContext(f.ctx, `
		SELECT c.oid IS NOT NULL,
		       COALESCE(i.indisvalid, false),
		       COALESCE(i.indisready, false),
		       COALESCE(pg_get_indexdef(c.oid), '')
		  FROM (SELECT to_regclass($1) AS oid) AS c
		  LEFT JOIN pg_index i ON i.indexrelid = c.oid`,
		"ibex_core."+relayCleanupBacklogIndex,
	).Scan(&exists, &valid, &ready, &definition)
	if err != nil {
		t.Fatalf("read cleanup backlog index: %v", err)
	}
	if !exists {
		t.Fatalf("index %s is missing", relayCleanupBacklogIndex)
	}
	if !valid || !ready {
		t.Fatalf("index %s indisvalid=%v indisready=%v, want both true",
			relayCleanupBacklogIndex, valid, ready)
	}
	if !strings.Contains(definition, relayCleanupIndexShape) {
		t.Fatalf("index %s has the wrong shape\nwant definition containing: %s\ngot: %s",
			relayCleanupBacklogIndex, relayCleanupIndexShape, definition)
	}
}

func (f *relayAllowlistFixture) requireBacklogIndexAbsent(t *testing.T) {
	t.Helper()
	var exists bool
	err := f.db.QueryRowContext(f.ctx,
		`SELECT to_regclass($1) IS NOT NULL`,
		"ibex_core."+relayCleanupBacklogIndex,
	).Scan(&exists)
	if err != nil {
		t.Fatalf("check cleanup backlog index existence: %v", err)
	}
	if exists {
		t.Fatalf("index %s exists, want absent", relayCleanupBacklogIndex)
	}
}

func (f *relayAllowlistFixture) requireCountFunctionVolatilityAndReturn(
	t *testing.T, wantVolatility, wantReturnType string,
) {
	t.Helper()
	var volatility, returnType string
	err := f.db.QueryRowContext(f.ctx, `
		SELECT p.provolatile::text, format_type(p.prorettype, NULL)
		FROM pg_proc p
		WHERE p.oid = to_regprocedure($1)`,
		relayCleanupCountSignature,
	).Scan(&volatility, &returnType)
	if err != nil {
		t.Fatalf("read volatility of %s: %v", relayCleanupCountSignature, err)
	}
	if volatility != wantVolatility {
		t.Fatalf("%s provolatile = %q, want %q",
			relayCleanupCountSignature, volatility, wantVolatility)
	}
	if returnType != wantReturnType {
		t.Fatalf("%s return type = %q, want %q",
			relayCleanupCountSignature, returnType, wantReturnType)
	}
}

func TestRelayCleanupBacklog_DefinitionGrantsAndIndex(t *testing.T) {
	f := newRelayCleanupBacklogFixture(t)

	f.requireCountFunctionPresent(t, true)
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: []string{relayCleanupCountSignature},
		owner:      "ibex_service",
		definer:    true,
	})
	f.requireCountFunctionVolatilityAndReturn(t, "s", "bigint")
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures:   []string{relayCleanupCountSignature},
		definer:      true,
		relayExecute: true,
	})
	f.requireDirectReadsDenied(t)
	f.requireBacklogIndexValid(t)
}

func (f *relayAllowlistFixture) insertAgentInOrg(
	t *testing.T, orgID, slug string,
) string {
	t.Helper()
	var id string
	err := withServiceAccount(f.ctx, f.db, func(tx *sql.Tx) error {
		return tx.QueryRowContext(f.ctx, `
			INSERT INTO ibex_core.agents (org_id, created_by, name, slug)
			VALUES ($1::uuid, $2::uuid, $3, $4)
			RETURNING id::text`,
			orgID, f.tenants.userA, "Relay Allowlist Extra Agent", slug,
		).Scan(&id)
	})
	if err != nil {
		t.Fatalf("insert agent %s: %v", slug, err)
	}
	return id
}

func (f *relayAllowlistFixture) setCleanupPending(
	t *testing.T, id string, pending bool,
) {
	t.Helper()
	f.updateOutbox(t, relayAllowlistOutboxUpdate{
		what: "set cleanup pending " + id,
		query: `
			UPDATE ibex_core.evidence_outbox
			SET projection_cleanup_pending = $2
			WHERE id = $1::uuid`,
		args: []any{id, pending},
	})
}

func (f *relayAllowlistFixture) seedCleanupBacklogRows(t *testing.T, agentA2 string) {
	t.Helper()
	tns := f.tenants
	flagg := []string{
		f.insertRunWithOutbox(t, relayAllowlistRunSeed{
			orgID: tns.orgA, sessionID: tns.sessionA,
			requestID: "req-backlog-allowed-" + uuid.NewString(),
			agentID:   relayAllowlistBoundAgent(tns.agentA),
		}),
		f.insertRunWithOutbox(t, relayAllowlistRunSeed{
			orgID: tns.orgB, sessionID: tns.sessionB,
			requestID: "req-backlog-other-org-" + uuid.NewString(),
			agentID:   relayAllowlistBoundAgent(tns.agentB),
		}),
		f.insertRunWithOutbox(t, relayAllowlistRunSeed{
			orgID: tns.orgA, sessionID: tns.sessionA,
			requestID: "req-backlog-wrong-agent-" + uuid.NewString(),
			agentID:   relayAllowlistBoundAgent(agentA2),
		}),
		f.insertRunWithOutbox(t, relayAllowlistRunSeed{
			orgID: tns.orgA, sessionID: tns.sessionA,
			requestID: "req-backlog-cross-org-agent-" + uuid.NewString(),
			agentID:   relayAllowlistBoundAgent(tns.agentB),
		}),
		f.insertOutbox(t, relayAllowlistOutboxSeed{
			orgID: tns.orgA, aggregateID: "req-backlog-orphan-" + uuid.NewString(),
		}),
		f.insertRunWithOutbox(t, relayAllowlistRunSeed{
			orgID: tns.orgA, sessionID: tns.sessionA,
			requestID: "req-backlog-null-agent-" + uuid.NewString(),
			agentID:   sql.NullString{},
		}),
	}
	for _, id := range flagg {
		f.setCleanupPending(t, id, true)
	}
	unflagged := f.insertRunWithOutbox(t, relayAllowlistRunSeed{
		orgID: tns.orgA, sessionID: tns.sessionA,
		requestID: "req-backlog-unflagged-" + uuid.NewString(),
		agentID:   relayAllowlistBoundAgent(tns.agentA),
	})
	f.setCleanupPending(t, unflagged, false)
}

func TestRelayCleanupBacklog_CountScopesByAllowlist(t *testing.T) {
	f := newRelayCleanupBacklogFixture(t)
	tns := f.tenants
	agentA2 := f.insertAgentInOrg(t, tns.orgA, "relay-allow-a2")
	f.seedCleanupBacklogRows(t, agentA2)

	idsA := allowlist(tns.orgA, tns.agentA)
	idsB := allowlist(tns.orgB, tns.agentB)
	idsA2 := allowlist(tns.orgA, agentA2)
	requireInt64(t, "allowlist A/agentA count", f.countCleanupPending(t, idsA), 1)
	requireInt64(t, "allowlist B/agentB count", f.countCleanupPending(t, idsB), 1)
	requireInt64(t, "allowlist A/agentA2 count", f.countCleanupPending(t, idsA2), 1)
	requireInt64(t, "allowlist A/cross-org agentB count",
		f.countCleanupPending(t, allowlist(tns.orgA, tns.agentB)), 0)
}

func (f *relayAllowlistFixture) requireInvalidCountAllowlists(t *testing.T) {
	t.Helper()
	valid := allowlist(f.tenants.orgA, f.tenants.agentA)
	validUUID := uuid.NewString()
	large := make([]string, 257)
	for i := range large {
		large[i] = uuid.NewString()
	}
	cases := []struct {
		name  string
		value any
	}{
		{"null array", nil},
		{"empty array", pq.Array([]string{})},
		{"null element", "{" + validUUID + ",NULL}"},
		{"empty element", pq.Array([]string{""})},
		{"malformed text", pq.Array([]string{"not-a-uuid"})},
		{"uppercase uuid", pq.Array([]string{strings.ToUpper(validUUID)})},
		{"uuid without hyphens", pq.Array([]string{strings.ReplaceAll(validUUID, "-", "")})},
		{"nil uuid", pq.Array([]string{"00000000-0000-0000-0000-000000000000"})},
		{"duplicate uuid", pq.Array([]string{validUUID, validUUID})},
		{"more than 256", pq.Array(large)},
	}
	for _, tc := range cases {
		f.requireSQLState(t, allowlistInvalid(tc.name+": p_org_ids",
			relayCleanupCountQuery, tc.value, pq.Array(valid.agents)))
		f.requireSQLState(t, allowlistInvalid(tc.name+": p_agent_ids",
			relayCleanupCountQuery, pq.Array(valid.orgs), tc.value))
	}
}

func TestRelayCleanupBacklog_InvalidAllowlistRejected(t *testing.T) {
	f := newRelayCleanupBacklogFixture(t)
	f.requireInvalidCountAllowlists(t)
}

func TestRelayCleanupBacklog_DownTo89AndUp(t *testing.T) {
	f := newRelayCleanupBacklogFixture(t)
	f.requireCountFunctionPresent(t, true)
	f.requireBacklogIndexValid(t)

	downToVersion(t, f.dsn, relayCleanupObligationVersion)
	requireVersion(t, f.dsn, relayCleanupObligationVersion)
	f.requireCountFunctionPresent(t, false)
	f.requireBacklogIndexAbsent(t)
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistFilteredSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: relayAllowlistHelperSignatures, want: true,
	})
	f.requireFunctionsPresent(t, relayAllowlistPresence{
		signatures: []string{relayCleanupMarkFailure8}, want: true,
	})

	if err := Up(f.dsn); err != nil {
		t.Fatalf("re-up after down to 89: %v", err)
	}
	requireVersion(t, f.dsn, f.head)
	f.requireCountFunctionPresent(t, true)
	f.requireFunctionAttributes(t, relayAllowlistAttributes{
		signatures: []string{relayCleanupCountSignature},
		owner:      "ibex_service",
		definer:    true,
	})
	f.requireExecuteMatrix(t, relayAllowlistFunctionGroup{
		signatures:   []string{relayCleanupCountSignature},
		definer:      true,
		relayExecute: true,
	})
	f.requireBacklogIndexValid(t)
}
