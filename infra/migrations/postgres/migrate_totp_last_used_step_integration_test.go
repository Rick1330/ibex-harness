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

// rollDownTo moves the schema back to the target migration version so the
// 000097 down migration can be exercised regardless of later migrations.
func rollDownTo(t *testing.T, dsn string, target uint) {
	t.Helper()
	for {
		version, dirty, err := Version(dsn)
		if err != nil {
			t.Fatalf("version: %v", err)
		}
		if dirty {
			t.Fatalf("migration state is dirty at version %d", version)
		}
		if version <= target {
			if version != target {
				t.Fatalf("rolled past target version %d to %d", target, version)
			}
			return
		}
		if err := Down(dsn); err != nil {
			t.Fatalf("down from version %d: %v", version, err)
		}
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

	dataType, err := totpLastUsedStepDataType(t, db)
	if err != nil {
		t.Fatalf("last_used_step column after up: %v", err)
	}
	if dataType != "bigint" {
		t.Fatalf("last_used_step data_type = %q, want bigint", dataType)
	}

	rollDownTo(t, dsn, totpLastUsedStepMigrationVersion)
	if err := Down(dsn); err != nil {
		t.Fatalf("down: %v", err)
	}
	if _, err := totpLastUsedStepDataType(t, db); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("last_used_step column after down: err=%v, want sql.ErrNoRows", err)
	}

	if err := Up(dsn); err != nil {
		t.Fatalf("re-up: %v", err)
	}
	dataType, err = totpLastUsedStepDataType(t, db)
	if err != nil {
		t.Fatalf("last_used_step column after re-up: %v", err)
	}
	if dataType != "bigint" {
		t.Fatalf("last_used_step data_type after re-up = %q, want bigint", dataType)
	}
}
