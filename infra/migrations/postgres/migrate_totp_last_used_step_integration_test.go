//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"errors"
	"testing"
)

func totpLastUsedStepDataType(t *testing.T, db *sql.DB) (string, error) {
	t.Helper()
	var dataType string
	err := db.QueryRowContext(context.Background(), `
		SELECT data_type
		FROM information_schema.columns
		WHERE table_schema = 'ibex_core'
		  AND table_name = 'user_totp_secrets'
		  AND column_name = 'last_used_step'
	`).Scan(&dataType)
	return dataType, err
}

const totpLastUsedStepMigrationVersion uint = 97

// migrationStateAt reports the current migration version after confirming the
// schema is not in a dirty state.
func migrationStateAt(t *testing.T, dsn string) uint {
	t.Helper()
	version, dirty, err := Version(dsn)
	if err != nil {
		t.Fatalf("version: %v", err)
	}
	if dirty {
		t.Fatalf("migration state is dirty at version %d", version)
	}
	return version
}

func requireTotpLastUsedStepColumnBigint(t *testing.T, db *sql.DB, after string) {
	t.Helper()
	dataType, err := totpLastUsedStepDataType(t, db)
	if err != nil {
		t.Fatalf("last_used_step column %s: %v", after, err)
	}
	if dataType != "bigint" {
		t.Fatalf("last_used_step data_type %s = %q, want bigint", after, dataType)
	}
}

func requireNoTotpLastUsedStepColumn(t *testing.T, db *sql.DB) {
	t.Helper()
	_, err := totpLastUsedStepDataType(t, db)
	if !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("last_used_step column after down: err=%v, want sql.ErrNoRows", err)
	}
}

// rollDownTo moves the schema back to the target migration version so the
// 000097 down migration can be exercised regardless of later migrations.
func rollDownTo(t *testing.T, dsn string, target uint) {
	t.Helper()
	for {
		version := migrationStateAt(t, dsn)
		if version <= target {
			break
		}
		if err := Down(dsn); err != nil {
			t.Fatalf("down from version %d: %v", version, err)
		}
	}
	if version := migrationStateAt(t, dsn); version != target {
		t.Fatalf("rolled past target version %d to %d", target, version)
	}
}

// 000097 adds the RFC 6238 replay-protection step column. The up migration must
// create it as BIGINT and the down migration must remove exactly that column.
func TestUserTotpSecretsLastUsedStepColumn(t *testing.T) {
	dsn := testDSN()
	db := openTestDB(t)
	defer db.Close()
	resetSchema(t, db)

	if err := Up(dsn); err != nil {
		t.Fatalf("up: %v", err)
	}
	requireTotpLastUsedStepColumnBigint(t, db, "after up")

	rollDownTo(t, dsn, totpLastUsedStepMigrationVersion)
	if err := Down(dsn); err != nil {
		t.Fatalf("down: %v", err)
	}
	requireNoTotpLastUsedStepColumn(t, db)

	if err := Up(dsn); err != nil {
		t.Fatalf("re-up: %v", err)
	}
	requireTotpLastUsedStepColumnBigint(t, db, "after re-up")
}
