package idempotency

import (
	"context"
	"database/sql"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

type ledgerClaimStateRow struct {
	rowHash       string
	state         string
	status        any
	response      []byte
	expires       any
	reconcileNext any
}

type ledgerClaimStateCase struct {
	name        string
	requestHash string
	row         ledgerClaimStateRow
	wantKind    ClaimKind
	wantStatus  int
	wantErr     bool
	wantRetry   bool
	wantExact1s bool
}

func ledgerClaimStateCases(hash string) []ledgerClaimStateCase {
	reconcileAt := time.Now().UTC().Add(30 * time.Second)
	return []ledgerClaimStateCase{
		{
			name: "conflict precedes reconciling state", requestHash: HashRequest([]byte("other")),
			row:      ledgerClaimStateRow{rowHash: hash, state: "reconciling", reconcileNext: reconcileAt},
			wantKind: ClaimConflict,
		},
		{
			name: "finalized replays", requestHash: hash,
			row: ledgerClaimStateRow{
				rowHash: hash, state: "finalized", status: 200, response: []byte(`{"ok":true}`),
			},
			wantKind: ClaimReplay, wantStatus: 200,
		},
		{
			name: "reconciling returns scheduled retry after", requestHash: hash,
			row:      ledgerClaimStateRow{rowHash: hash, state: "reconciling", reconcileNext: reconcileAt},
			wantKind: ClaimInProgress, wantRetry: true,
		},
		{
			name: "reconciling without schedule defaults to one second", requestHash: hash,
			row:      ledgerClaimStateRow{rowHash: hash, state: "reconciling"},
			wantKind: ClaimInProgress, wantRetry: true, wantExact1s: true,
		},
		{
			name: "reconciling past schedule floors at one second", requestHash: hash,
			row:      ledgerClaimStateRow{rowHash: hash, state: "reconciling", reconcileNext: time.Now().UTC().Add(-time.Minute)},
			wantKind: ClaimInProgress, wantRetry: true, wantExact1s: true,
		},
		{
			name: "failed terminal is not reclaimed or replayed", requestHash: hash,
			row:      ledgerClaimStateRow{rowHash: hash, state: "failed_terminal"},
			wantKind: ClaimTerminalFailed,
		},
		{
			name: "active claimed is in progress", requestHash: hash,
			row:      ledgerClaimStateRow{rowHash: hash, state: "claimed", expires: time.Now().UTC().Add(time.Minute)},
			wantKind: ClaimInProgress, wantRetry: true,
		},
		{
			name: "claimed without expiry fails closed", requestHash: hash,
			row:     ledgerClaimStateRow{rowHash: hash, state: "claimed"},
			wantErr: true,
		},
		{
			name: "unknown state fails closed", requestHash: hash,
			row:     ledgerClaimStateRow{rowHash: hash, state: "mystery"},
			wantErr: true,
		},
	}
}

type claimStateFixture struct {
	ledger *PostgresLedger
	mock   sqlmock.Sqlmock
	org    uuid.UUID
	agent  uuid.UUID
	id     uuid.UUID
}

func (f claimStateFixture) expectClaim(tc ledgerClaimStateCase) {
	f.mock.ExpectQuery(`INSERT INTO ibex_core\.idempotency_ledger`).
		WithArgs(f.org, f.agent, "state-key", tc.requestHash, "60.000000 seconds", "").
		WillReturnRows(sqlmock.NewRows(ledgerRowColumns()))
	f.mock.ExpectQuery(`SELECT id, request_hash, state`).WithArgs(f.org, f.agent, "state-key").
		WillReturnRows(sqlmock.NewRows(ledgerRowColumns()).AddRow(
			f.id, tc.row.rowHash, tc.row.state, tc.row.status, tc.row.response,
			tc.row.expires, int64(1), tc.row.reconcileNext))
	if !tc.wantErr {
		f.mock.ExpectCommit()
	}
}

func (f claimStateFixture) run(t *testing.T, tc ledgerClaimStateCase) {
	t.Helper()
	expectScopedBegin(f.mock, f.org)
	f.expectClaim(tc)
	out, err := f.ledger.Claim(context.Background(), Principal{OrgID: f.org, AgentID: f.agent}, "state-key", tc.requestHash)
	if tc.wantErr {
		assertClosedClaimError(t, out, err)
		return
	}
	assertClaimOutcomeMatches(t, tc, out, err)
}

func assertClosedClaimError(t *testing.T, out ClaimOutcome, err error) {
	t.Helper()
	if err == nil {
		t.Fatalf("outcome=%+v err=%v want closed error", out, err)
	}
	if out.Kind != "" {
		t.Fatalf("outcome=%+v err=%v want closed error", out, err)
	}
}

func assertClaimOutcomeMatches(t *testing.T, tc ledgerClaimStateCase, out ClaimOutcome, err error) {
	t.Helper()
	if err != nil {
		t.Fatalf("outcome=%+v err=%v want kind=%q status=%d", out, err, tc.wantKind, tc.wantStatus)
	}
	if out.Kind != tc.wantKind {
		t.Fatalf("outcome=%+v err=%v want kind=%q status=%d", out, err, tc.wantKind, tc.wantStatus)
	}
	if out.Status != tc.wantStatus {
		t.Fatalf("outcome=%+v err=%v want kind=%q status=%d", out, err, tc.wantKind, tc.wantStatus)
	}
	assertRetryAfter(t, tc, out.RetryAfter)
}

func assertRetryAfter(t *testing.T, tc ledgerClaimStateCase, got time.Duration) {
	t.Helper()
	if !tc.wantRetry {
		return
	}
	if got <= 0 {
		t.Fatalf("retry after=%v want positive", got)
	}
	if tc.wantExact1s {
		assertOneSecondRetry(t, got)
	}
}

func assertOneSecondRetry(t *testing.T, got time.Duration) {
	t.Helper()
	if got != time.Second {
		t.Fatalf("default retry after=%v want 1s", got)
	}
}

func TestPostgresLedgerClaimStates(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ledger, _ := NewPostgresLedger(db, time.Minute)
	org, agent, id := uuid.New(), uuid.New(), uuid.New()
	fixture := claimStateFixture{ledger: ledger, mock: mock, org: org, agent: agent, id: id}
	for _, tc := range ledgerClaimStateCases(HashRequest([]byte("same"))) {
		t.Run(tc.name, func(t *testing.T) { fixture.run(t, tc) })
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
	assertExpiredLeaseReclaimProbes(t, expiredReclaimProbe{
		ledger: ledger, mock: mock, org: org, agent: agent, key: "state-key",
	})
}

func TestPostgresLedgerOperationScope(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ledger, _ := NewPostgresLedger(db, time.Minute)
	org, agent := uuid.New(), uuid.New()
	principal := Principal{OrgID: org, AgentID: agent}
	oversized := ClaimRequest{
		Principal: principal, Key: "k", RequestHash: "hash",
		Operation: strings.Repeat("x", 129),
	}
	if _, err := ledger.ClaimWithOperation(context.Background(), oversized); !errors.Is(err, ErrInvalidLedgerClaim) {
		t.Fatalf("oversized operation error=%v want ErrInvalidLedgerClaim", err)
	}
	operation := strings.Repeat("x", 128)
	hash := HashRequest([]byte("body"))
	expectScopedBegin(mock, org)
	mock.ExpectQuery(`INSERT INTO ibex_core\.idempotency_ledger`).
		WithArgs(org, agent, "op-key", hash, "60.000000 seconds", operation).
		WillReturnRows(sqlmock.NewRows(ledgerRowColumns()).
			AddRow(uuid.New(), hash, "claimed", nil, nil, time.Now().UTC().Add(time.Minute), int64(1), nil))
	mock.ExpectCommit()
	request := ClaimRequest{Principal: principal, Key: "op-key", RequestHash: hash, Operation: operation}
	out, err := ledger.ClaimWithOperation(context.Background(), request)
	if err != nil || out.Kind != ClaimOwned {
		t.Fatalf("outcome=%+v err=%v want owned", out, err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

type expiredReclaimProbe struct {
	ledger *PostgresLedger
	mock   sqlmock.Sqlmock
	org    uuid.UUID
	agent  uuid.UUID
	key    string
}

func assertExpiredLeaseReclaimProbes(t *testing.T, probe expiredReclaimProbe) {
	t.Helper()
	assertExpiredLeaseReclaimFailure(t, probe)
	assertExpiredLeaseReclaimClockRace(t, probe)
	if err := probe.mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func (p expiredReclaimProbe) expectExpiredRow() {
	hash := HashRequest([]byte("same"))
	row := sqlmock.NewRows(ledgerRowColumns()).AddRow(uuid.New(), hash, "claimed", nil, nil, time.Now().Add(-time.Minute), 1, nil)
	expectScopedBegin(p.mock, p.org)
	p.mock.ExpectQuery(`INSERT INTO ibex_core\.idempotency_ledger`).
		WithArgs(p.org, p.agent, p.key, hash, "60.000000 seconds", "").
		WillReturnRows(sqlmock.NewRows(ledgerRowColumns()))
	p.mock.ExpectQuery(`SELECT id, request_hash, state`).WithArgs(p.org, p.agent, p.key).WillReturnRows(row)
}

func assertExpiredLeaseReclaimFailure(t *testing.T, probe expiredReclaimProbe) {
	t.Helper()
	probe.expectExpiredRow()
	probe.mock.ExpectQuery(`UPDATE ibex_core\.idempotency_ledger`).WillReturnError(errors.New("reclaim failed"))
	hash := HashRequest([]byte("same"))
	_, err := probe.ledger.Claim(context.Background(), Principal{OrgID: probe.org, AgentID: probe.agent}, probe.key, hash)
	if err == nil {
		t.Fatalf("reclaim error=%v want failure", err)
	}
	if !strings.Contains(err.Error(), "reclaim failed") {
		t.Fatalf("reclaim error=%v", err)
	}
}

func assertExpiredLeaseReclaimClockRace(t *testing.T, probe expiredReclaimProbe) {
	t.Helper()
	probe.expectExpiredRow()
	probe.mock.ExpectQuery(`UPDATE ibex_core\.idempotency_ledger`).WillReturnError(sql.ErrNoRows)
	probe.mock.ExpectCommit()
	hash := HashRequest([]byte("same"))
	out, err := probe.ledger.Claim(context.Background(), Principal{OrgID: probe.org, AgentID: probe.agent}, probe.key, hash)
	if err != nil {
		t.Fatalf("clock-race outcome=%+v err=%v", out, err)
	}
	if out.Kind != ClaimInProgress {
		t.Fatalf("clock-race outcome=%+v err=%v", out, err)
	}
	if out.RetryAfter <= 0 {
		t.Fatalf("clock-race outcome=%+v err=%v", out, err)
	}
}
