package idempotency

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

func heartbeatTestClaim() ClaimToken {
	return ClaimToken{
		ID:          uuid.New(),
		Principal:   Principal{OrgID: uuid.New(), AgentID: uuid.New()},
		Key:         "heartbeat-key",
		RequestHash: HashRequest([]byte("heartbeat-body")),
		Version:     3,
	}
}

func newHeartbeatLedger(t *testing.T, lease time.Duration) (*PostgresLedger, sqlmock.Sqlmock) {
	t.Helper()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close() })
	ledger, err := NewPostgresLedger(db, lease)
	if err != nil {
		t.Fatal(err)
	}
	return ledger, mock
}

func TestPostgresLedgerHeartbeatInvalidClaims(t *testing.T) {
	ledger, mock := newHeartbeatLedger(t, time.Minute)
	valid := heartbeatTestClaim()
	invalid := []ClaimToken{
		{},
		{ID: uuid.Nil, Principal: valid.Principal, Key: valid.Key, RequestHash: valid.RequestHash, Version: 1},
		{ID: valid.ID, Principal: Principal{AgentID: valid.Principal.AgentID}, Key: valid.Key, RequestHash: valid.RequestHash, Version: 1},
		{ID: valid.ID, Principal: valid.Principal, Key: "", RequestHash: valid.RequestHash, Version: 1},
		{ID: valid.ID, Principal: valid.Principal, Key: valid.Key, RequestHash: "", Version: 1},
		{ID: uuid.New(), Principal: valid.Principal, Key: valid.Key, RequestHash: valid.RequestHash, Version: 0},
	}
	for _, claim := range invalid {
		ok, err := ledger.Heartbeat(context.Background(), claim)
		if ok || !errors.Is(err, ErrInvalidLedgerClaim) {
			t.Fatalf("Heartbeat(%+v) = (%v, %v), want (false, ErrInvalidLedgerClaim)", claim, ok, err)
		}
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func TestPostgresLedgerHeartbeatMatchedAndUnmatched(t *testing.T) {
	claim := heartbeatTestClaim()
	for _, tc := range []struct {
		name string
		rows int64
		want bool
	}{
		{name: "matched", rows: 1, want: true},
		{name: "unmatched", rows: 0, want: false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ledger, mock := newHeartbeatLedger(t, time.Minute)
			expectScopedBegin(mock, claim.Principal.OrgID)
			mock.ExpectExec(`UPDATE ibex_core\.idempotency_ledger\s+SET lease_expires_at`).WithArgs(
				"60.000000 seconds", claim.ID, claim.Principal.OrgID, claim.Principal.AgentID,
				claim.Key, claim.RequestHash, claim.Version,
			).WillReturnResult(sqlmock.NewResult(0, tc.rows))
			mock.ExpectCommit()
			ok, err := ledger.Heartbeat(context.Background(), claim)
			if err != nil {
				t.Fatal(err)
			}
			if ok != tc.want {
				t.Fatalf("Heartbeat matched=%v want %v", ok, tc.want)
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestPostgresLedgerHeartbeatFailures(t *testing.T) {
	claim := heartbeatTestClaim()
	cases := []struct {
		name  string
		setup func(sqlmock.Sqlmock)
	}{
		{
			name: "begin",
			setup: func(m sqlmock.Sqlmock) {
				m.ExpectBegin().WillReturnError(errors.New("begin failed"))
			},
		},
		{
			name: "scope",
			setup: func(m sqlmock.Sqlmock) {
				expectRoleBegin(m)
				m.ExpectExec(`SELECT set_config`).WithArgs(claim.Principal.OrgID.String()).WillReturnError(errors.New("scope failed"))
			},
		},
		{
			name: "update",
			setup: func(m sqlmock.Sqlmock) {
				expectScopedBegin(m, claim.Principal.OrgID)
				m.ExpectExec(`UPDATE ibex_core\.idempotency_ledger`).WillReturnError(errors.New("update failed"))
			},
		},
		{
			name: "rows affected",
			setup: func(m sqlmock.Sqlmock) {
				expectScopedBegin(m, claim.Principal.OrgID)
				m.ExpectExec(`UPDATE ibex_core\.idempotency_ledger`).WillReturnResult(sqlmock.NewErrorResult(errors.New("rows failed")))
			},
		},
		{
			name: "commit",
			setup: func(m sqlmock.Sqlmock) {
				expectScopedBegin(m, claim.Principal.OrgID)
				m.ExpectExec(`UPDATE ibex_core\.idempotency_ledger`).WillReturnResult(sqlmock.NewResult(0, 1))
				m.ExpectCommit().WillReturnError(errors.New("commit failed"))
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ledger, mock := newHeartbeatLedger(t, time.Minute)
			tc.setup(mock)
			ok, err := ledger.Heartbeat(context.Background(), claim)
			if err == nil || ok {
				t.Fatalf("Heartbeat = (%v, %v), want error", ok, err)
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatal(err)
			}
		})
	}
}
