package evidenceoutbox

import (
	"context"
	"database/sql/driver"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

const (
	canonicalOrgID   = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
	canonicalAgentID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
)

func testRelayAllowlist() RelayAllowlist {
	return RelayAllowlist{
		OrgIDs:   []uuid.UUID{uuid.MustParse(canonicalOrgID)},
		AgentIDs: []uuid.UUID{uuid.MustParse(canonicalAgentID)},
	}
}

func randomIDs(n int) []uuid.UUID {
	ids := make([]uuid.UUID, n)
	for i := range ids {
		ids[i] = uuid.New()
	}
	return ids
}

func TestUnit_RelayAllowlist_ValidateAccepts(t *testing.T) {
	t.Parallel()
	assertAllowlistAccepted(t, "single id per list",
		RelayAllowlist{OrgIDs: randomIDs(1), AgentIDs: randomIDs(1)})
	assertAllowlistAccepted(t, "max ids per list", RelayAllowlist{
		OrgIDs:   randomIDs(MaxRelayAllowlistEntries),
		AgentIDs: randomIDs(MaxRelayAllowlistEntries),
	})
}

func assertAllowlistAccepted(t *testing.T, name string, allow RelayAllowlist) {
	t.Helper()
	if err := allow.Validate(); err != nil {
		t.Fatalf("%s: valid allowlist rejected: %v", name, err)
	}
}

func TestUnit_RelayAllowlist_ValidateRejects(t *testing.T) {
	t.Parallel()
	dup := uuid.New()
	cases := []struct {
		name    string
		allow   RelayAllowlist
		wantErr string
	}{
		{"empty org and agent lists", RelayAllowlist{}, "org_ids must contain between 1 and 256 ids"},
		{"empty org list", RelayAllowlist{AgentIDs: randomIDs(1)}, "org_ids must contain between 1 and 256 ids"},
		{"empty agent list", RelayAllowlist{OrgIDs: randomIDs(1)}, "agent_ids must contain between 1 and 256 ids"},
		{
			"too many org ids",
			RelayAllowlist{OrgIDs: randomIDs(MaxRelayAllowlistEntries + 1), AgentIDs: randomIDs(1)},
			"org_ids must contain between 1 and 256 ids",
		},
		{
			"too many agent ids",
			RelayAllowlist{OrgIDs: randomIDs(1), AgentIDs: randomIDs(MaxRelayAllowlistEntries + 1)},
			"agent_ids must contain between 1 and 256 ids",
		},
		{"nil org id", RelayAllowlist{OrgIDs: []uuid.UUID{uuid.Nil}, AgentIDs: randomIDs(1)}, "org_ids[0] must not be the nil UUID"},
		{
			"nil agent id",
			RelayAllowlist{OrgIDs: randomIDs(1), AgentIDs: []uuid.UUID{uuid.New(), uuid.Nil}},
			"agent_ids[1] must not be the nil UUID",
		},
		{"duplicate org id", RelayAllowlist{OrgIDs: []uuid.UUID{dup, dup}, AgentIDs: randomIDs(1)}, "org_ids[1] duplicates"},
		{
			"duplicate agent id",
			RelayAllowlist{OrgIDs: randomIDs(1), AgentIDs: []uuid.UUID{dup, uuid.New(), dup}},
			"agent_ids[2] duplicates",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			err := tc.allow.Validate()
			if err == nil {
				t.Fatal("expected allowlist validation error")
			}
			if !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error=%q want substring %q", err, tc.wantErr)
			}
		})
	}
}

func TestUnit_RelayAllowlist_CanonicalStringsAreClones(t *testing.T) {
	t.Parallel()
	orgID := uuid.MustParse("AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA")
	agentID := uuid.MustParse("BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB")
	allowlist := RelayAllowlist{
		OrgIDs:   []uuid.UUID{orgID},
		AgentIDs: []uuid.UUID{agentID},
	}
	assertCanonicalString(t, "org", allowlist.orgIDStrings(), canonicalOrgID)
	assertCanonicalString(t, "agent", allowlist.agentIDStrings(), canonicalAgentID)
	orgs := allowlist.orgIDStrings()
	agents := allowlist.agentIDStrings()
	orgs[0] = "mutated"
	agents[0] = "mutated"
	assertCanonicalString(t, "org", allowlist.orgIDStrings(), canonicalOrgID)
	assertCanonicalString(t, "agent", allowlist.agentIDStrings(), canonicalAgentID)
}

func assertCanonicalString(t *testing.T, kind string, got []string, want string) {
	t.Helper()
	if len(got) != 1 || got[0] != want {
		t.Fatalf("%s strings=%v want canonical lower-case UUID %q", kind, got, want)
	}
}

func TestUnit_NewRelay_RejectsInvalidAllowlist(t *testing.T) {
	t.Parallel()
	db, _, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	dup := uuid.New()
	cases := []struct {
		name    string
		allow   RelayAllowlist
		wantErr string
	}{
		{name: "missing allowlist", allow: RelayAllowlist{}, wantErr: "org_ids"},
		{name: "empty agents", allow: RelayAllowlist{OrgIDs: []uuid.UUID{uuid.New()}}, wantErr: "agent_ids"},
		{
			name: "nil org id",
			allow: RelayAllowlist{
				OrgIDs:   []uuid.UUID{uuid.Nil},
				AgentIDs: []uuid.UUID{uuid.New()},
			},
			wantErr: "nil UUID",
		},
		{
			name: "duplicate agent",
			allow: RelayAllowlist{
				OrgIDs:   []uuid.UUID{uuid.New()},
				AgentIDs: []uuid.UUID{dup, dup},
			},
			wantErr: "duplicates",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			_, err := NewRelay(db, &stubDeliverer{}, RelayConfig{Allowlist: tc.allow})
			if err == nil {
				t.Fatal("expected invalid allowlist rejection")
			}
			if !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("error=%q want substring %q", err, tc.wantErr)
			}
		})
	}
}

func TestUnit_NewRelay_ClonesAllowlist(t *testing.T) {
	t.Parallel()
	db, _, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	allow := testRelayAllowlist()
	wantOrg := allow.OrgIDs[0]
	wantAgent := allow.AgentIDs[0]
	relay, err := NewRelay(db, &stubDeliverer{}, RelayConfig{Allowlist: allow})
	if err != nil {
		t.Fatal(err)
	}
	allow.OrgIDs[0] = uuid.New()
	allow.AgentIDs[0] = uuid.New()
	if relay.allowlist.OrgIDs[0] != wantOrg {
		t.Fatalf("relay allowlist shares config org slice: got %s want %s", relay.allowlist.OrgIDs[0], wantOrg)
	}
	if relay.allowlist.AgentIDs[0] != wantAgent {
		t.Fatalf("relay allowlist shares config agent slice: got %s want %s", relay.allowlist.AgentIDs[0], wantAgent)
	}
}

type sqlArrayMatcher string

func (m sqlArrayMatcher) Match(v driver.Value) bool {
	switch got := v.(type) {
	case string:
		return got == string(m)
	case []byte:
		return string(got) == string(m)
	default:
		return false
	}
}

func TestUnit_RelayAllowlist_SQLBinding(t *testing.T) {
	t.Parallel()
	for _, tc := range allowlistBindingCases() {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			runAllowlistBinding(t, tc)
		})
	}
}

func newAllowlistRelay(t *testing.T, cfg RelayConfig) (*Relay, sqlmock.Sqlmock) {
	t.Helper()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	relay, err := NewRelay(db, &stubDeliverer{}, cfg)
	if err != nil {
		t.Fatal(err)
	}
	return relay, mock
}

func allowlistSQLArgs() (sqlArrayMatcher, sqlArrayMatcher) {
	return sqlArrayMatcher(`{"` + canonicalOrgID + `"}`), sqlArrayMatcher(`{"` + canonicalAgentID + `"}`)
}

// allowlistBindingCase is one relay SQL statement whose org/agent allowlist
// arguments must be bound as canonical UUID arrays.
type allowlistBindingCase struct {
	name   string
	cfg    RelayConfig
	query  string
	args   func(id uuid.UUID) []driver.Value
	rows   *sqlmock.Rows
	invoke func(relay *Relay, id uuid.UUID) (int, error)
	check  func(t *testing.T, got int, err error)
}

func allowlistBindingCases() []allowlistBindingCase {
	orgArg, agentArg := allowlistSQLArgs()
	return []allowlistBindingCase{
		{
			name:  "claim",
			cfg:   RelayConfig{BatchSize: 3, Allowlist: testRelayAllowlist()},
			query: `evidence_outbox_claim_pending\(\$1, \$2, \$3\)`,
			args:  func(uuid.UUID) []driver.Value { return []driver.Value{3, orgArg, agentArg} },
			rows:  sqlmock.NewRows([]string{"id"}),
			invoke: func(relay *Relay, _ uuid.UUID) (int, error) {
				res, err := relay.ProcessBatch(context.Background())
				return res.Claimed, err
			},
			check: checkAllowlistCount("claimed", 0),
		},
		{
			name:  "recover",
			cfg:   RelayConfig{Allowlist: testRelayAllowlist()},
			query: `evidence_outbox_recover_in_flight\(\$1, \$2, \$3\)`,
			args:  func(uuid.UUID) []driver.Value { return []driver.Value{1.5, orgArg, agentArg} },
			rows:  sqlmock.NewRows([]string{"n"}).AddRow(1),
			invoke: func(relay *Relay, _ uuid.UUID) (int, error) {
				n, err := relay.RecoverInFlight(context.Background(), 1500*time.Millisecond)
				return int(n), err
			},
			check: checkAllowlistCount("recovered", 1),
		},
		{
			name:  "mark_delivered",
			cfg:   RelayConfig{Allowlist: testRelayAllowlist()},
			query: `evidence_outbox_mark_delivered\(\$1, \$2, \$3, \$4\)`,
			args: func(id uuid.UUID) []driver.Value {
				return []driver.Value{id, 2, orgArg, agentArg}
			},
			rows: sqlmock.NewRows([]string{"n"}).AddRow(1),
			invoke: func(relay *Relay, id uuid.UUID) (int, error) {
				return 0, relay.markDelivered(context.Background(), OutboxRow{ID: id, Attempts: 2})
			},
			check: checkAllowlistNoError,
		},
		{
			name:  "mark_failure",
			cfg:   RelayConfig{Allowlist: testRelayAllowlist(), MaxAttempts: 5},
			query: `evidence_outbox_mark_failure\(\$1, \$2, \$3, \$4, \$5, \$6, \$7, \$8\)`,
			args: func(id uuid.UUID) []driver.Value {
				return []driver.Value{id, 1, StatusFailed, "boom", sqlmock.AnyArg(), false, orgArg, agentArg}
			},
			rows: sqlmock.NewRows([]string{"n"}).AddRow(1),
			invoke: func(relay *Relay, id uuid.UUID) (int, error) {
				err := relay.markFailure(
					context.Background(),
					OutboxRow{ID: id, Attempts: 1},
					fmt.Errorf("boom"),
					false,
				)
				return 0, err
			},
			check: checkAllowlistNoError,
		},
	}
}

func runAllowlistBinding(t *testing.T, tc allowlistBindingCase) {
	t.Helper()
	relay, mock := newAllowlistRelay(t, tc.cfg)
	id := uuid.New()
	mock.ExpectBegin()
	mock.ExpectQuery(tc.query).WithArgs(tc.args(id)...).WillReturnRows(tc.rows)
	mock.ExpectCommit()
	got, err := tc.invoke(relay, id)
	tc.check(t, got, err)
	assertMockExpectations(t, mock)
}

func checkAllowlistCount(name string, want int) func(*testing.T, int, error) {
	return func(t *testing.T, got int, err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
		if got != want {
			t.Fatalf("%s=%d want %d", name, got, want)
		}
	}
}

func checkAllowlistNoError(t *testing.T, _ int, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func assertMockExpectations(t *testing.T, mock sqlmock.Sqlmock) {
	t.Helper()
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
