package repository_test

import (
	"context"
	"database/sql"
	"errors"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
)

const findServiceCredentialSQL = `SELECT credential_id, org_id, org_status, purpose, token_hash FROM ibex_core.auth_find_service_credential_by_hash($1::bytea)`

func newServiceCredentialsRepo(t *testing.T) (*repository.ServiceCredentialsRepository, sqlmock.Sqlmock) {
	t.Helper()
	db, mock, err := sqlmock.New(sqlmock.QueryMatcherOption(sqlmock.QueryMatcherEqual))
	if err != nil {
		t.Fatalf("sqlmock: %v", err)
	}
	t.Cleanup(func() { _ = db.Close() })
	repo, err := repository.NewServiceCredentialsRepository(db, nil)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	return repo, mock
}

func TestServiceCredentialsRepository_FindByHashReturnsRow(t *testing.T) {
	repo, mock := newServiceCredentialsRepo(t)
	hash := []byte("01234567890123456789012345678901")
	rows := sqlmock.NewRows([]string{"credential_id", "org_id", "org_status", "purpose", "token_hash"}).
		AddRow("cred-1", "org-a", "active", "auth_lifecycle", hash)
	mock.ExpectBegin()
	mock.ExpectQuery(findServiceCredentialSQL).WithArgs(hash).WillReturnRows(rows)
	mock.ExpectCommit()

	row, err := repo.FindServiceCredentialByHash(context.Background(), hash)
	if err != nil {
		t.Fatalf("find: %v", err)
	}
	for field, pair := range map[string][2]string{
		"id":         {row.ID, "cred-1"},
		"org":        {row.OrgID, "org-a"},
		"status":     {row.OrgStatus, "active"},
		"purpose":    {row.Purpose, "auth_lifecycle"},
		"token hash": {string(row.TokenHash), string(hash)},
	} {
		if pair[0] != pair[1] {
			t.Errorf("%s = %q, want %q", field, pair[0], pair[1])
		}
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}

func TestServiceCredentialsRepository_FindByHashMissIsNoRows(t *testing.T) {
	repo, mock := newServiceCredentialsRepo(t)
	hash := []byte("01234567890123456789012345678901")
	mock.ExpectBegin()
	mock.ExpectQuery(findServiceCredentialSQL).WithArgs(hash).
		WillReturnRows(sqlmock.NewRows([]string{"credential_id", "org_id", "org_status", "purpose", "token_hash"}))
	mock.ExpectRollback()

	_, err := repo.FindServiceCredentialByHash(context.Background(), hash)
	if !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("err = %v, want sql.ErrNoRows", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("expectations: %v", err)
	}
}
