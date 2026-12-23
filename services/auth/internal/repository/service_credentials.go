package repository

import (
	"context"
	"database/sql"
	"time"

	"github.com/Rick1330/ibex-harness/packages/metrics"
)

// findServiceCredentialByHashSQL is the SECURITY DEFINER reader for per-org
// AuthService credentials (000082). It returns active rows only; revoked rows
// and soft-deleted organizations are filtered inside the function.
const findServiceCredentialByHashSQL = `SELECT credential_id, org_id, org_status, purpose, token_hash FROM ibex_core.auth_find_service_credential_by_hash($1::bytea)`

// ServiceCredentialRow is one active per-org AuthService credential.
type ServiceCredentialRow struct {
	ID        string
	OrgID     string
	OrgStatus string
	Purpose   string
	TokenHash []byte
}

// ServiceCredentialsRepository resolves per-org AuthService credentials.
type ServiceCredentialsRepository struct {
	db  *sql.DB
	obs metrics.QueryObserver
}

// NewServiceCredentialsRepository constructs a repository. Returns ErrNilDB
// when db is nil.
func NewServiceCredentialsRepository(db *sql.DB, obs metrics.QueryObserver) (*ServiceCredentialsRepository, error) {
	if db == nil {
		return nil, ErrNilDB
	}
	return &ServiceCredentialsRepository{db: db, obs: obs}, nil
}

// FindServiceCredentialByHash loads the active credential row for one digest.
// A miss is sql.ErrNoRows so the validator can apply one generic refusal.
func (r *ServiceCredentialsRepository) FindServiceCredentialByHash(ctx context.Context, hash []byte) (ServiceCredentialRow, error) {
	start := time.Now()
	defer observeQuery(r.obs, metrics.DBOpFindServiceCredential, start)

	var row ServiceCredentialRow
	err := withReaderTx(ctx, r.db, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, findServiceCredentialByHashSQL, hash).Scan(
			&row.ID, &row.OrgID, &row.OrgStatus, &row.Purpose, &row.TokenHash,
		)
	})
	if err != nil {
		return ServiceCredentialRow{}, err
	}
	return row, nil
}
