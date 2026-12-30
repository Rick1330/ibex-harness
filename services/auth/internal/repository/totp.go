package repository

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"time"
)

// ErrTotpSecretNotFound is returned when no TOTP row exists for the user.
var ErrTotpSecretNotFound = errors.New("totp secret not found")

// TotpSecretRow is the persistence shape for user_totp_secrets.
type TotpSecretRow struct {
	OrgID           string
	UserID          string
	Ciphertext      []byte
	WrappedDEK      []byte
	EncryptionKeyID string
	ConfirmedAt     sql.NullTime
	LastUsedStep    sql.NullInt64
}

// ConfirmCiphertextParams scopes a compare-and-set enrollment confirmation.
type ConfirmCiphertextParams struct {
	OrgID      string
	UserID     string
	Ciphertext []byte
	At         time.Time
}

// TotpSecretRepo persists sealed TOTP secrets.
type TotpSecretRepo struct {
	db *sql.DB
}

// NewTotpSecretRepo constructs a repo. db may be nil for disabled paths.
func NewTotpSecretRepo(db *sql.DB) *TotpSecretRepo {
	return &TotpSecretRepo{db: db}
}

// UpsertPending inserts or replaces an unconfirmed secret.
func (r *TotpSecretRepo) UpsertPending(ctx context.Context, row TotpSecretRow) error {
	if r == nil || r.db == nil {
		return fmt.Errorf("totp repo: nil db")
	}
	return withTenant(ctx, r.db, row.OrgID, func(tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx, `
			INSERT INTO ibex_core.user_totp_secrets (
				org_id, user_id, ciphertext, wrapped_dek, encryption_key_id, confirmed_at
			) VALUES ($1, $2, $3, $4, $5, NULL)
			ON CONFLICT (org_id, user_id) DO UPDATE SET
				ciphertext = EXCLUDED.ciphertext,
				wrapped_dek = EXCLUDED.wrapped_dek,
				encryption_key_id = EXCLUDED.encryption_key_id,
				confirmed_at = NULL,
				last_used_step = NULL,
				updated_at = NOW()
		`, row.OrgID, row.UserID, row.Ciphertext, row.WrappedDEK, row.EncryptionKeyID)
		return err
	})
}

// Get loads a row or ErrTotpSecretNotFound.
func (r *TotpSecretRepo) Get(ctx context.Context, orgID, userID string) (TotpSecretRow, error) {
	if r == nil || r.db == nil {
		return TotpSecretRow{}, fmt.Errorf("totp repo: nil db")
	}
	var out TotpSecretRow
	err := withTenant(ctx, r.db, orgID, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, `
			SELECT org_id, user_id, ciphertext, wrapped_dek, encryption_key_id, confirmed_at, last_used_step
			FROM ibex_core.user_totp_secrets
			WHERE org_id = $1 AND user_id = $2
		`, orgID, userID).Scan(
			&out.OrgID, &out.UserID, &out.Ciphertext, &out.WrappedDEK, &out.EncryptionKeyID, &out.ConfirmedAt,
			&out.LastUsedStep,
		)
	})
	if errors.Is(err, sql.ErrNoRows) {
		return TotpSecretRow{}, ErrTotpSecretNotFound
	}
	return out, err
}

// ConsumeStep atomically records step as the last accepted TOTP time step for
// a confirmed enrollment. It returns true when this call advanced the stored
// step, and false when the step was already used or is older (a replay or an
// out-of-window code). The conditional UPDATE makes concurrent calls for the
// same step serialize on the row so only one returns true.
func (r *TotpSecretRepo) ConsumeStep(ctx context.Context, orgID, userID string, step int64) (bool, error) {
	if r == nil || r.db == nil {
		return false, fmt.Errorf("totp repo: nil db")
	}
	var consumed bool
	err := withTenant(ctx, r.db, orgID, func(tx *sql.Tx) error {
		res, execErr := tx.ExecContext(ctx, `
			UPDATE ibex_core.user_totp_secrets
			SET last_used_step = $3, updated_at = NOW()
			WHERE org_id = $1 AND user_id = $2
			  AND confirmed_at IS NOT NULL
			  AND (last_used_step IS NULL OR last_used_step < $3)
		`, orgID, userID, step)
		if execErr != nil {
			return execErr
		}
		affected, rowsErr := res.RowsAffected()
		if rowsErr != nil {
			return rowsErr
		}
		consumed = affected == 1
		return nil
	})
	return consumed, err
}

// Confirm marks enrollment confirmed.
func (r *TotpSecretRepo) Confirm(ctx context.Context, orgID, userID string, at time.Time) error {
	return r.ConfirmCiphertext(ctx, ConfirmCiphertextParams{
		OrgID: orgID, UserID: userID, At: at,
	})
}

// ConfirmCiphertext confirms only when ciphertext still matches the validated secret
// (compare-and-set against concurrent BeginEnrollment replacement). nil ciphertext
// falls back to org/user-only match for legacy callers.
func (r *TotpSecretRepo) ConfirmCiphertext(ctx context.Context, p ConfirmCiphertextParams) error {
	if r == nil || r.db == nil {
		return fmt.Errorf("totp repo: nil db")
	}
	var res sql.Result
	err := withTenant(ctx, r.db, p.OrgID, func(tx *sql.Tx) error {
		var execErr error
		res, execErr = execConfirmCiphertext(ctx, tx, p)
		return execErr
	})
	if err != nil {
		return err
	}
	return checkConfirmRowsAffected(res)
}

func execConfirmCiphertext(ctx context.Context, tx *sql.Tx, p ConfirmCiphertextParams) (sql.Result, error) {
	if len(p.Ciphertext) == 0 {
		return tx.ExecContext(ctx, `
			UPDATE ibex_core.user_totp_secrets
			SET confirmed_at = $3, updated_at = NOW()
			WHERE org_id = $1 AND user_id = $2 AND confirmed_at IS NULL
		`, p.OrgID, p.UserID, p.At)
	}
	return tx.ExecContext(ctx, `
		UPDATE ibex_core.user_totp_secrets
		SET confirmed_at = $4, updated_at = NOW()
		WHERE org_id = $1 AND user_id = $2 AND confirmed_at IS NULL AND ciphertext = $3
	`, p.OrgID, p.UserID, p.Ciphertext, p.At)
}

func checkConfirmRowsAffected(res sql.Result) error {
	n, err := res.RowsAffected()
	if err != nil {
		return err
	}
	if n == 0 {
		return ErrTotpSecretNotFound
	}
	return nil
}
