package idempotency

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/Rick1330/ibex-harness/packages/pgtenant"
	"github.com/google/uuid"
)

type Ledger interface {
	Claim(ctx context.Context, principal Principal, key string, requestHash string) (ClaimOutcome, error)
	// ClaimWithOperation records the server-assigned operation scope for a new
	// claim. An empty operation is stored as NULL for legacy callers.
	ClaimWithOperation(ctx context.Context, request ClaimRequest) (ClaimOutcome, error)
	Finalize(ctx context.Context, claim ClaimToken, status int, response []byte) error
	Release(ctx context.Context, claim ClaimToken) error
	// Heartbeat extends the lease of a claim this caller still owns. It reports
	// true when the fenced update matched the row and false when the claim is no
	// longer owned (reclaimed, finalized, or released).
	Heartbeat(ctx context.Context, claim ClaimToken) (bool, error)
}

type Principal struct{ OrgID, AgentID uuid.UUID }
type ClaimToken struct {
	ID               uuid.UUID
	Principal        Principal
	Key, RequestHash string
	Version          int64
}
type ClaimOutcome struct {
	Kind       ClaimKind
	Claim      ClaimToken
	Status     int
	Response   []byte
	RetryAfter time.Duration
}
type ClaimKind string

// LedgerInspection is a read-only snapshot of one org's ledger rows.
// Reconciling and FailedTerminal are separate reconciliation states; Unsupported
// counts only states outside claimed, finalized, reconciling, and
// failed_terminal. Held reports an active legal hold for the org, which the
// retention sweep honours.
type LedgerInspection struct {
	Claimed        int64
	ClaimedExpired int64
	Finalized      int64
	Reconciling    int
	FailedTerminal int
	Unsupported    int64
	Held           bool
}

const (
	ClaimOwned          ClaimKind = "owned"
	ClaimReplay         ClaimKind = "replay"
	ClaimConflict       ClaimKind = "conflict"
	ClaimInProgress     ClaimKind = "in_progress"
	ClaimTerminalFailed ClaimKind = "terminal_failed"
)

var (
	ErrInvalidLedgerClaim = errors.New("idempotency: invalid ledger claim")
	ErrLedgerConflict     = errors.New("idempotency: key used with a different request")
)

func HashRequest(b []byte) string { sum := sha256.Sum256(b); return hex.EncodeToString(sum[:]) }

const defaultLedgerLease = 2 * time.Minute

type PostgresLedger struct {
	db    *sql.DB
	lease time.Duration
}

func NewPostgresLedger(db *sql.DB, lease time.Duration) (*PostgresLedger, error) {
	if db == nil {
		return nil, fmt.Errorf("idempotency: database is required")
	}
	if lease <= 0 {
		lease = defaultLedgerLease
	}
	return &PostgresLedger{db: db, lease: lease}, nil
}

// LeaseDuration returns the configured claim lease. Zero-value ledgers fall
// back to the default two-minute lease.
func (l *PostgresLedger) LeaseDuration() time.Duration {
	if l == nil || l.lease <= 0 {
		return defaultLedgerLease
	}
	return l.lease
}

// HeartbeatInterval returns the delay between claim-lease heartbeats:
// max(1s, lease/3).
func (l *PostgresLedger) HeartbeatInterval() time.Duration {
	return HeartbeatIntervalForLease(l.LeaseDuration())
}

// HeartbeatIntervalForLease converts a claim lease into its heartbeat interval,
// matching the Python ledger (max(1s, lease/3); default lease is two minutes).
func HeartbeatIntervalForLease(lease time.Duration) time.Duration {
	if lease <= 0 {
		lease = defaultLedgerLease
	}
	interval := lease / 3
	if interval < time.Second {
		return time.Second
	}
	return interval
}

func (l *PostgresLedger) leaseIntervalArg() string {
	return fmt.Sprintf("%f seconds", l.LeaseDuration().Seconds())
}

// NewOptionalPostgresLedger preserves the intentionally disabled PostgreSQL profile.
func NewOptionalPostgresLedger(db *sql.DB, lease time.Duration) (Ledger, error) {
	if db == nil {
		return nil, nil
	}
	return NewPostgresLedger(db, lease)
}

type ledgerRow struct {
	id                 uuid.UUID
	requestHash, state string
	status             sql.NullInt64
	response           []byte
	expires            sql.NullTime
	version            int64
	reconcileNext      sql.NullTime
}

const insertLedgerSQL = `
INSERT INTO ibex_core.idempotency_ledger
 (organization_id, agent_id, dedupe_key, request_hash, state, lease_expires_at, operation_scope)
VALUES ($1, $2, $3, $4, 'claimed', NOW() + $5::interval, NULLIF($6, ''))
ON CONFLICT (organization_id, agent_id, dedupe_key) DO NOTHING
RETURNING id, request_hash, state, status_code, response_payload, lease_expires_at, version, reconcile_next_attempt_at`

const selectLedgerForUpdateSQL = `
SELECT id, request_hash, state, status_code, response_payload, lease_expires_at, version, reconcile_next_attempt_at
  FROM ibex_core.idempotency_ledger
 WHERE organization_id=$1 AND agent_id=$2 AND dedupe_key=$3 FOR UPDATE`

const reclaimExpiredClaimSQL = `
UPDATE ibex_core.idempotency_ledger
   SET lease_expires_at=NOW()+$1::interval, version=version+1, updated_at=NOW()
 WHERE id=$2 AND organization_id=$3 AND agent_id=$4 AND dedupe_key=$5
   AND request_hash=$6 AND state='claimed' AND lease_expires_at <= NOW()
RETURNING id, request_hash, state, status_code, response_payload, lease_expires_at, version, reconcile_next_attempt_at`

type rowScanner interface{ Scan(dest ...any) error }

func scanLedgerRow(s rowScanner) (ledgerRow, error) {
	var row ledgerRow
	err := s.Scan(&row.id, &row.requestHash, &row.state, &row.status, &row.response, &row.expires, &row.version, &row.reconcileNext)
	return row, err
}

func validClaim(p Principal, key, requestHash string) bool {
	// Characters, not bytes: the column is char_length-bounded and the Python
	// ledger bounds code points, so a byte bound would reject a valid
	// multibyte key in Go only.
	return p.OrgID != uuid.Nil && p.AgentID != uuid.Nil && strings.TrimSpace(key) != "" && strings.TrimSpace(requestHash) != "" && utf8.RuneCountInString(key) <= 256
}

// validOperation accepts an empty legacy operation or a server-assigned scope
// of at most 128 characters, matching the operation_scope column bound.
func validOperation(operation string) bool {
	return utf8.RuneCountInString(operation) <= 128
}

// ClaimRequest carries the fields of one ledger claim. It bundles the
// principal with the key, request hash, and server-assigned operation scope so
// implementations and callers share one typed request shape.
type ClaimRequest struct {
	Principal   Principal
	Key         string
	RequestHash string
	Operation   string
}

func (r ClaimRequest) valid() bool {
	return validClaim(r.Principal, r.Key, r.RequestHash) && validOperation(r.Operation)
}

func (l *PostgresLedger) Claim(ctx context.Context, p Principal, key, requestHash string) (ClaimOutcome, error) {
	return l.ClaimWithOperation(ctx, ClaimRequest{Principal: p, Key: key, RequestHash: requestHash})
}

func (l *PostgresLedger) ClaimWithOperation(ctx context.Context, request ClaimRequest) (ClaimOutcome, error) {
	req := ClaimRequest{
		Principal: request.Principal, Key: strings.TrimSpace(request.Key),
		RequestHash: strings.TrimSpace(request.RequestHash), Operation: strings.TrimSpace(request.Operation),
	}
	if !req.valid() {
		return ClaimOutcome{}, ErrInvalidLedgerClaim
	}
	tx, err := l.db.BeginTx(ctx, nil)
	if err != nil {
		return ClaimOutcome{}, err
	}
	defer func() { _ = tx.Rollback() }()
	if err = pgtenant.PinOrg(ctx, tx, req.Principal.OrgID); err != nil {
		return ClaimOutcome{}, err
	}
	row, fresh, err := l.insertOrLoad(ctx, tx, req)
	if err != nil {
		return ClaimOutcome{}, err
	}
	pending := claimContext{ClaimRequest: req, leaseArg: l.leaseIntervalArg(), row: row, fresh: fresh}
	out, err := l.resolveClaim(ctx, tx, pending)
	if err != nil {
		return ClaimOutcome{}, err
	}
	if err := tx.Commit(); err != nil {
		return ClaimOutcome{}, err
	}
	return out, nil
}

func (l *PostgresLedger) insertOrLoad(ctx context.Context, tx *sql.Tx, req ClaimRequest) (ledgerRow, bool, error) {
	// nosemgrep: go_sql_rule-concat-sqli -- the statement is insertLedgerSQL, a literal with $1-$6 placeholders; the only computed value is the lease interval from fmt.Sprintf, passed as the $5::interval bound argument, never concatenated into the SQL text.
	row, err := scanLedgerRow(tx.QueryRowContext(ctx, insertLedgerSQL, // NOSONAR — static SQL with bound arguments.
		req.Principal.OrgID, req.Principal.AgentID, req.Key, req.RequestHash, l.leaseIntervalArg(), req.Operation))
	if err == nil {
		return row, true, nil
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return ledgerRow{}, false, err
	}
	// nosemgrep: go_sql_rule-concat-sqli -- selectLedgerForUpdateSQL is a static literal with $1-$3 placeholders; every value is a bound argument.
	row, err = scanLedgerRow(tx.QueryRowContext(ctx, selectLedgerForUpdateSQL, req.Principal.OrgID, req.Principal.AgentID, req.Key))
	return row, false, err
}

// claimContext bundles the identity and ledger-row inputs the claim decision
// needs, keeping resolveClaim's parameter list small.
type claimContext struct {
	ClaimRequest
	leaseArg string
	row      ledgerRow
	fresh    bool
}

func (l *PostgresLedger) resolveClaim(ctx context.Context, tx *sql.Tx, pending claimContext) (ClaimOutcome, error) {
	row := pending.row
	out := ClaimOutcome{Claim: ClaimToken{ID: row.id, Principal: pending.Principal, Key: pending.Key, RequestHash: row.requestHash, Version: row.version}}
	if row.requestHash != pending.RequestHash {
		out.Kind = ClaimConflict
		return out, nil
	}
	if pending.fresh {
		out.Kind = ClaimOwned
		return out, nil
	}
	switch row.state {
	case "finalized":
		out.Kind, out.Status, out.Response = ClaimReplay, int(row.status.Int64), row.response
		return out, nil
	case "reconciling":
		out.Kind, out.RetryAfter = ClaimInProgress, reconcileRetryAfter(row.reconcileNext)
		return out, nil
	case "failed_terminal":
		out.Kind = ClaimTerminalFailed
		return out, nil
	case "claimed":
		return l.resolveClaimed(ctx, tx, pending, out)
	default:
		return ClaimOutcome{}, fmt.Errorf("idempotency: unsupported ledger state %q", row.state)
	}
}

// reconcileRetryAfter converts a reconciling row's next-attempt timestamp into a
// positive retry hint: at least one second, and one second when unset.
func reconcileRetryAfter(next sql.NullTime) time.Duration {
	if !next.Valid {
		return time.Second
	}
	delay := time.Until(next.Time)
	if delay < time.Second {
		return time.Second
	}
	return delay
}

func (l *PostgresLedger) resolveClaimed(ctx context.Context, tx *sql.Tx, pending claimContext, out ClaimOutcome) (ClaimOutcome, error) {
	row := pending.row
	if !row.expires.Valid {
		return ClaimOutcome{}, fmt.Errorf("idempotency: unsupported ledger state %q", row.state)
	}
	if row.expires.Time.After(time.Now().UTC()) {
		out.Kind, out.RetryAfter = ClaimInProgress, time.Until(row.expires.Time)
		return out, nil
	}
	// nosemgrep: go_sql_rule-concat-sqli -- reclaimExpiredClaimSQL is a static literal with $1-$7 placeholders; every value is a bound argument.
	row, err := scanLedgerRow(tx.QueryRowContext(ctx, reclaimExpiredClaimSQL, pending.leaseArg, row.id, pending.Principal.OrgID, pending.Principal.AgentID, pending.Key, pending.RequestHash))
	if err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			out.Kind, out.RetryAfter = ClaimInProgress, time.Second
			return out, nil
		}
		return ClaimOutcome{}, err
	}
	out.Kind, out.Claim.Version = ClaimOwned, row.version
	return out, nil
}

func (l *PostgresLedger) Finalize(ctx context.Context, claim ClaimToken, status int, response []byte) error {
	return l.withClaimTx(ctx, claim, func(tx *sql.Tx) error {
		res, err := tx.ExecContext(ctx, `UPDATE ibex_core.idempotency_ledger
	   SET state='finalized', status_code=$1, response_payload=$2, lease_expires_at=NULL,
	       version=version+1, updated_at=NOW()
	 WHERE id=$3 AND organization_id=$4 AND agent_id=$5 AND dedupe_key=$6
	   AND request_hash=$7 AND version=$8 AND state='claimed'`, status, response, claim.ID, claim.Principal.OrgID, claim.Principal.AgentID, claim.Key, claim.RequestHash, claim.Version)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		if n != 1 {
			return fmt.Errorf("%w: claim is no longer owned", ErrLedgerConflict)
		}
		return nil
	})
}

func (l *PostgresLedger) withClaimTx(ctx context.Context, claim ClaimToken, fn func(*sql.Tx) error) error {
	if !validClaim(claim.Principal, claim.Key, claim.RequestHash) || claim.ID == uuid.Nil || claim.Version <= 0 {
		return ErrInvalidLedgerClaim
	}
	tx, err := l.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback() }()
	if err := pgtenant.PinOrg(ctx, tx, claim.Principal.OrgID); err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// Release removes an owned in-flight claim so a transient operation can be retried.
// The claim token version fences stale owners from releasing a reclaimed claim.
func (l *PostgresLedger) Release(ctx context.Context, claim ClaimToken) error {
	return l.withClaimTx(ctx, claim, func(tx *sql.Tx) error {
		res, err := tx.ExecContext(ctx, `DELETE FROM ibex_core.idempotency_ledger
	 WHERE id=$1 AND organization_id=$2 AND agent_id=$3 AND dedupe_key=$4
	   AND request_hash=$5 AND version=$6 AND state='claimed'`,
			claim.ID, claim.Principal.OrgID, claim.Principal.AgentID, claim.Key, claim.RequestHash, claim.Version)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		if n != 1 {
			return fmt.Errorf("%w: claim is no longer owned", ErrLedgerConflict)
		}
		return nil
	})
}

// heartbeatClaimSQL extends a still-owned claim's lease without bumping version,
// so the owner's token stays valid for finalize/release. An expired-but-
// unreclaimed claim is revived; a reclaim or finalize bumps version (and a
// finalize changes state), so a stale owner matches zero rows.
const heartbeatClaimSQL = `
UPDATE ibex_core.idempotency_ledger
   SET lease_expires_at = NOW() + $1::interval, updated_at = NOW()
 WHERE id=$2 AND organization_id=$3 AND agent_id=$4 AND dedupe_key=$5
   AND request_hash=$6 AND version=$7 AND state='claimed'`

// Heartbeat extends the lease of a still-owned claim. It returns true iff the
// fenced update matched one row; zero matched rows is (false, nil), while
// validation or database failures return an error.
func (l *PostgresLedger) Heartbeat(ctx context.Context, claim ClaimToken) (bool, error) {
	matched := false
	err := l.withClaimTx(ctx, claim, func(tx *sql.Tx) error {
		// nosemgrep: go_sql_rule-concat-sqli -- heartbeatClaimSQL is a literal with $1-$7 placeholders; every claim value is passed as a bound argument, never concatenated into the SQL text.
		res, err := tx.ExecContext(ctx, heartbeatClaimSQL,
			l.leaseIntervalArg(), claim.ID, claim.Principal.OrgID, claim.Principal.AgentID,
			claim.Key, claim.RequestHash, claim.Version)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		matched = n == 1
		return nil
	})
	if err != nil {
		return false, err
	}
	return matched, nil
}

// inspectLedgerSQL classifies every ledger row of one org. It is a single
// static statement whose only bound argument is the org.
const inspectLedgerSQL = `
SELECT count(*) FILTER (WHERE state='claimed') AS claimed,
       count(*) FILTER (WHERE state='claimed' AND lease_expires_at <= NOW()) AS claimed_expired,
       count(*) FILTER (WHERE state='finalized') AS finalized,
       count(*) FILTER (WHERE state='reconciling') AS reconciling,
       count(*) FILTER (WHERE state='failed_terminal') AS failed_terminal,
       count(*) FILTER (WHERE state NOT IN ('claimed','finalized','reconciling','failed_terminal')) AS unsupported
  FROM ibex_core.idempotency_ledger
 WHERE organization_id = $1`

// inspectLedgerHeldSQL reports whether the org has an active legal hold
// (ibex_core.legal_holds: active while cleared_at IS NULL). The org predicate
// is explicit and the read runs in the same org-pinned READ ONLY transaction as
// the counts, so RLS applies on top.
const inspectLedgerHeldSQL = `
SELECT EXISTS (
    SELECT 1
      FROM ibex_core.legal_holds
     WHERE org_id = $1
       AND cleared_at IS NULL
) AS held`

// Inspect reports one org's ledger state counts (claimed, claimed with an
// expired lease, finalized, reconciling, failed_terminal, unsupported) and
// whether the org is under an active legal hold.
//
// It is strictly read-only. The transaction is pinned to the org through
// pgtenant.PinOrg and runs READ ONLY, so it cannot delete or reconcile an
// expired claim: a lease can expire while its owner still runs, and acting on
// those counts remains an owner policy decision.
func (l *PostgresLedger) Inspect(ctx context.Context, principal Principal) (LedgerInspection, error) {
	if principal.OrgID == uuid.Nil {
		return LedgerInspection{}, ErrInvalidLedgerClaim
	}
	tx, err := l.db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return LedgerInspection{}, err
	}
	defer func() { _ = tx.Rollback() }()
	if err := pgtenant.PinOrg(ctx, tx, principal.OrgID); err != nil {
		return LedgerInspection{}, err
	}
	var out LedgerInspection
	if err := tx.QueryRowContext(ctx, inspectLedgerSQL, principal.OrgID).
		Scan(&out.Claimed, &out.ClaimedExpired, &out.Finalized, &out.Reconciling, &out.FailedTerminal, &out.Unsupported); err != nil {
		return LedgerInspection{}, err
	}
	if err := tx.QueryRowContext(ctx, inspectLedgerHeldSQL, principal.OrgID).Scan(&out.Held); err != nil {
		return LedgerInspection{}, err
	}
	if err := tx.Commit(); err != nil {
		return LedgerInspection{}, err
	}
	return out, nil
}
