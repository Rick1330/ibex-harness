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

	// Roll back to the version just before 000097 explicitly. A single Down
	// removes whichever migration is newest, which need not be 000097.
	downToVersion(t, dsn, 96)
	if _, err := totpLastUsedStepDataType(t, db); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("last_used_step column after down: err=%v, want sql.ErrNoRows", err)
	}

	if err := Up(dsn); err != nil {
		t.Fatalf("re-up: %v", err)
	}
}
