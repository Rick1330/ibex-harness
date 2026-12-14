//go:build integration

package testutil_test

import (
	"context"
	"database/sql"
	"errors"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
)

// WithServiceAccount no longer writes app.is_service_account. sqlmock records
// every statement the transaction issues and fails on any call it was not told
// to expect, so restoring the deleted set_config would turn these tests red
// rather than passing silently. The tests need no database.
func TestWithServiceAccountDoesNotWriteTheRetiredGUC(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatalf("sqlmock: %v", err)
	}
	defer func() { _ = db.Close() }()

	mock.ExpectBegin()
	mock.ExpectCommit()

	if err := testutil.WithServiceAccount(context.Background(), db, func(*sql.Tx) error { return nil }); err != nil {
		t.Fatalf("WithServiceAccount: %v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("unexpected statement (a restored set_config would look like this): %v", err)
	}
}

func TestWithServiceAccountCommitsOnSuccess(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatalf("sqlmock: %v", err)
	}
	defer func() { _ = db.Close() }()

	mock.ExpectBegin()
	mock.ExpectExec(`SELECT 1`).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectCommit()

	committed := false
	if err := testutil.WithServiceAccount(context.Background(), db, func(tx *sql.Tx) error {
		// A statement inside the transaction is expected and must not be the GUC write.
		if _, err := tx.ExecContext(context.Background(), `SELECT 1`); err != nil {
			return err
		}
		committed = true
		return nil
	}); err != nil {
		t.Fatalf("WithServiceAccount: %v", err)
	}
	if !committed {
		t.Fatal("the callback did not run")
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("commit path: %v", err)
	}
}

func TestWithServiceAccountRollsBackOnError(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatalf("sqlmock: %v", err)
	}
	defer func() { _ = db.Close() }()

	mock.ExpectBegin()
	mock.ExpectRollback()

	sentinel := errors.New("fixture failed")
	err = testutil.WithServiceAccount(context.Background(), db, func(*sql.Tx) error { return sentinel })
	if !errors.Is(err, sentinel) {
		t.Fatalf("want the callback error, got %v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("rollback path: %v", err)
	}
}
