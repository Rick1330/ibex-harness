package repository_test

import (
	"context"
	"errors"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
)

const (
	setRoleSQL = `SET LOCAL ROLE ibex_app`
	setOrgSQL  = `SELECT set_config('app.current_org_id', $1, true)`
	// consumeStepSQL mirrors the statement ConsumeStep sends, including the
	// raw-string indentation so QueryMatcherEqual compares byte-for-byte.
	consumeStepSQL = "\n\t\t\tUPDATE ibex_core.user_totp_secrets\n" +
		"\t\t\tSET last_used_step = $3, updated_at = NOW()\n" +
		"\t\t\tWHERE org_id = $1 AND user_id = $2\n" +
		"\t\t\t  AND confirmed_at IS NOT NULL\n" +
		"\t\t\t  AND (last_used_step IS NULL OR last_used_step < $3)\n" +
		"\t\t"
)

func newTotpConsumeRepo(t *testing.T) (*repository.TotpSecretRepo, sqlmock.Sqlmock) {
	t.Helper()
	db, mock, err := sqlmock.New(sqlmock.QueryMatcherOption(sqlmock.QueryMatcherEqual))
	if err != nil {
		t.Fatalf("sqlmock: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	return repository.NewTotpSecretRepo(db), mock
}

func expectTenantPrelude(mock sqlmock.Sqlmock, orgID string) {
	mock.ExpectBegin()
	mock.ExpectExec(setRoleSQL).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectExec(setOrgSQL).WithArgs(orgID).WillReturnResult(sqlmock.NewResult(0, 0))
}

func TestUnit_TotpSecretRepo_ConsumeStepResult(t *testing.T) {
	t.Parallel()
	const orgID, userID = "11111111-1111-1111-1111-111111111111", "user-1"
	const step int64 = 1234567890
	for _, tc := range []struct {
		name     string
		affected int64
		want     bool
	}{
		{name: "rows affected one consumes", affected: 1, want: true},
		{name: "rows affected zero is replay", affected: 0, want: false},
	} {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			repo, mock := newTotpConsumeRepo(t)
			expectTenantPrelude(mock, orgID)
			mock.ExpectExec(consumeStepSQL).
				WithArgs(orgID, userID, step).
				WillReturnResult(sqlmock.NewResult(0, tc.affected))
			mock.ExpectCommit()

			got, err := repo.ConsumeStep(context.Background(), orgID, userID, step)
			if err != nil {
				t.Fatalf("ConsumeStep: %v", err)
			}
			if got != tc.want {
				t.Fatalf("ConsumeStep = %v, want %v", got, tc.want)
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatalf("expectations: %v", err)
			}
		})
	}
}

func TestUnit_TotpSecretRepo_ConsumeStepExecFailure(t *testing.T) {
	t.Parallel()
	const orgID, userID = "11111111-1111-1111-1111-111111111111", "user-1"
	const step int64 = 42
	execErr := errors.New("update failed")
	rowsErr := errors.New("rows affected failed")

	for _, tc := range []struct {
		name    string
		wantErr error
		arrange func(mock sqlmock.Sqlmock)
	}{
		{
			name:    "exec error",
			wantErr: execErr,
			arrange: func(mock sqlmock.Sqlmock) {
				mock.ExpectExec(consumeStepSQL).
					WithArgs(orgID, userID, step).
					WillReturnError(execErr)
			},
		},
		{
			name:    "rows affected error",
			wantErr: rowsErr,
			arrange: func(mock sqlmock.Sqlmock) {
				mock.ExpectExec(consumeStepSQL).
					WithArgs(orgID, userID, step).
					WillReturnResult(sqlmock.NewErrorResult(rowsErr))
			},
		},
	} {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			repo, mock := newTotpConsumeRepo(t)
			expectTenantPrelude(mock, orgID)
			tc.arrange(mock)
			mock.ExpectRollback()

			got, err := repo.ConsumeStep(context.Background(), orgID, userID, step)
			if !errors.Is(err, tc.wantErr) {
				t.Fatalf("err = %v, want %v", err, tc.wantErr)
			}
			if got {
				t.Fatalf("ConsumeStep consumed on %s", tc.name)
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatalf("expectations: %v", err)
			}
		})
	}
}

func TestUnit_TotpSecretRepo_ConsumeStepBeginError(t *testing.T) {
	t.Parallel()
	repo, mock := newTotpConsumeRepo(t)
	beginErr := errors.New("begin failed")
	mock.ExpectBegin().WillReturnError(beginErr)

	got, err := repo.ConsumeStep(context.Background(), "11111111-1111-1111-1111-111111111111", "user-1", 42)
	if !errors.Is(err, beginErr) {
		t.Fatalf("err = %v, want %v", err, beginErr)
	}
	if got {
		t.Fatal("ConsumeStep consumed on begin error")
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}

func TestUnit_TotpSecretRepo_ConsumeStepRejectsBadOrgBeforeSQL(t *testing.T) {
	t.Parallel()
	repo, mock := newTotpConsumeRepo(t)
	got, err := repo.ConsumeStep(context.Background(), "not-a-uuid", "user-1", 42)
	if !errors.Is(err, repository.ErrInvalidTenantID) {
		t.Fatalf("err = %v, want ErrInvalidTenantID", err)
	}
	if got {
		t.Fatal("ConsumeStep consumed on invalid org")
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}
