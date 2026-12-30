package evidenceoutbox

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/Rick1330/ibex-harness/packages/canonicaljson"
	"github.com/google/uuid"
	"github.com/lib/pq"
)

// Deliverer is the legacy single-row projection surface. Relay will not invoke
// it unless the same value also implements TombstoneFencedDeliverer.
type Deliverer interface {
	Deliver(ctx context.Context, row OutboxRow) error
}

// TombstoneFencedDeliverer is the mandatory projection hook when the relay
// applies a row. Implementations must check the org-scoped authoritative
// tombstone/version fence and serialize that check with the projection write;
// deduplicate EventID + AggregateSeq within OrgID, and fail closed when the
// authoritative fence cannot be checked.
type TombstoneFencedDeliverer interface {
	DeliverWithTombstoneFence(ctx context.Context, row OutboxRow, fence TombstoneFence) error
}

// ErrTombstonedResource reports a terminal tombstone or stale-version decision
// from an authoritative fence check; Relay records the row as poison without
// applying it to the projection.
var ErrTombstonedResource = errors.New("evidenceoutbox: resource is tombstoned or stale")

// ErrUnsupportedFenceResource reports a tombstone fence whose resource type has
// no authoritative lifecycle checker in this deployment; Relay records the row
// as poison without retrying because replay can never make the fence checkable.
var ErrUnsupportedFenceResource = errors.New("evidenceoutbox: unsupported fence resource type")

// ErrProjectionCleanupPending reports a projection whose exact-key compensating
// cleanup has not completed. Relay keeps retrying it instead of poisoning the
// row, because poisoning would strand the stale projection with no future retry.
var ErrProjectionCleanupPending = errors.New("evidenceoutbox: projection cleanup pending")

var (
	errRedactionUnclassified   = errors.New("evidenceoutbox: payload redaction class is unclassified")
	errRedactionProhibited     = errors.New("evidenceoutbox: payload redaction class is prohibited")
	errRedactionNotProjectable = errors.New("evidenceoutbox: redacted payload is not projectable")
	errRedactionUnsupported    = errors.New("evidenceoutbox: payload redaction class is unsupported")
	errTombstoneFenceMissing   = errors.New("evidenceoutbox: tombstone fence is required")
	errTombstoneFenceInvalid   = errors.New("evidenceoutbox: tombstone fence is invalid")
	errFencedDeliveryRequired  = errors.New("evidenceoutbox: tombstone-fenced delivery is required")
)

// Relay claims pending outbox rows and delivers them at-least-once.
type Relay struct {
	db          *sql.DB
	deliverer   Deliverer
	batchSize   int
	maxAttempts int
	allowlist   RelayAllowlist
}

// RelayConfig configures Relay batching, poison thresholds, and allowlist.
type RelayConfig struct {
	BatchSize   int
	MaxAttempts int
	Allowlist   RelayAllowlist
}

const (
	maxRetryBackoffSecs = 60
	maxBackoffExp       = 6
	// maxClaimBatch matches evidence_outbox_claim_pending p_limit upper bound.
	maxClaimBatch      = 256
	defaultBatch       = 32
	defaultMaxAttempts = 8
)

// NewRelay constructs a Relay. deliverer and db are required.
func NewRelay(db *sql.DB, deliverer Deliverer, cfg RelayConfig) (*Relay, error) {
	if db == nil {
		return nil, fmt.Errorf("evidenceoutbox: relay db is required")
	}
	if deliverer == nil {
		return nil, fmt.Errorf("evidenceoutbox: relay deliverer is required")
	}
	if cfg.BatchSize <= 0 {
		cfg.BatchSize = defaultBatch
	}
	if cfg.BatchSize > maxClaimBatch {
		return nil, fmt.Errorf("evidenceoutbox: batch size %d exceeds max %d", cfg.BatchSize, maxClaimBatch)
	}
	if cfg.MaxAttempts <= 0 {
		cfg.MaxAttempts = defaultMaxAttempts
	}
	if err := cfg.Allowlist.Validate(); err != nil {
		return nil, err
	}
	return &Relay{
		db:          db,
		deliverer:   deliverer,
		batchSize:   cfg.BatchSize,
		maxAttempts: cfg.MaxAttempts,
		allowlist:   cfg.Allowlist.clone(),
	}, nil
}

// RelayBatchResult summarizes one Relay.ProcessBatch invocation.
type RelayBatchResult struct {
	Claimed   int
	Delivered int
	Failed    int
	Poisoned  int
	// CleanupPending is the subset of Failed/Poisoned rows whose settled
	// failure row still carries a durable projection_cleanup_pending obligation.
	CleanupPending int
}

// ProcessBatch claims up to BatchSize pending rows via SECURITY DEFINER helpers
// (owned by ibex_service; EXECUTE granted only to ibex_evidence_relay — not ibex_app),
// delivers via Deliverer, and marks delivered / failed / poison.
// Crash after claim but before ack leaves rows in_flight — RecoverInFlight
// returns them to pending for replay (at-least-once).
func (r *Relay) ProcessBatch(ctx context.Context) (RelayBatchResult, error) {
	rows, err := r.claimBatch(ctx)
	if err != nil {
		return RelayBatchResult{}, err
	}
	out := RelayBatchResult{Claimed: len(rows)}
	errs := r.processClaimed(ctx, rows, &out)
	return out, errors.Join(errs...)
}

// processClaimed isolates each row: a per-row failure is recorded and the
// remaining batch continues unless the outer context was canceled. Rows whose
// acknowledgement fails remain in_flight for RecoverInFlight.
func (r *Relay) processClaimed(ctx context.Context, rows []OutboxRow, out *RelayBatchResult) []error {
	var errs []error
	for _, row := range rows {
		ctxErr := ctx.Err()
		if ctxErr != nil {
			return append(errs, ctxErr)
		}
		err := r.deliverOne(ctx, row, out)
		if err == nil {
			continue
		}
		errs = append(errs, err)
		ctxErr = ctx.Err()
		if ctxErr != nil {
			return appendIfDistinct(errs, ctxErr, err)
		}
	}
	return errs
}

func appendIfDistinct(errs []error, ctxErr, cause error) []error {
	if errors.Is(cause, ctxErr) {
		return errs
	}
	return append(errs, ctxErr)
}

func (r *Relay) claimBatch(ctx context.Context) ([]OutboxRow, error) {
	tx, err := r.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, fmt.Errorf("evidenceoutbox: relay begin: %w", err)
	}
	//nolint:errcheck
	defer func() { _ = tx.Rollback() }()

	rows, err := r.claimPending(ctx, tx, r.batchSize)
	if err != nil {
		return nil, err
	}
	if err := tx.Commit(); err != nil {
		return nil, fmt.Errorf("evidenceoutbox: relay claim commit: %w", err)
	}
	return rows, nil
}

func (r *Relay) deliverOne(ctx context.Context, row OutboxRow, out *RelayBatchResult) error {
	row.RedactionClass, row.TombstoneFence = parseOutboxMetadata(row.Payload)
	if err := validateOutboxRow(row); err != nil {
		return r.recordDeliveryFailure(ctx, row, out, err)
	}
	deliverer, ok := r.deliverer.(TombstoneFencedDeliverer)
	if !ok {
		return r.recordDeliveryFailure(ctx, row, out, errFencedDeliveryRequired)
	}
	if err := deliverer.DeliverWithTombstoneFence(ctx, row, *row.TombstoneFence); err != nil {
		return r.recordDeliveryFailure(ctx, row, out, err)
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	if err := r.markDelivered(ctx, row); err != nil {
		return err
	}
	out.Delivered++
	return nil
}

func (r *Relay) recordDeliveryFailure(ctx context.Context, row OutboxRow, out *RelayBatchResult, err error) error {
	if ctxErr := ctx.Err(); ctxErr != nil {
		return ctxErr
	}
	cleanupPending := nextCleanupPending(row, err)
	if markErr := r.markFailure(ctx, row, err, cleanupPending); markErr != nil {
		return markErr
	}
	if cleanupPending {
		out.CleanupPending++
	}
	// row.Attempts is already the post-claim count from claimPending.
	if shouldPoisonDelivery(row, r.maxAttempts, err) {
		out.Poisoned++
	} else {
		out.Failed++
	}
	return nil
}

// shouldPoisonDelivery keeps a pending projection cleanup retrying even at the
// attempt ceiling: a poison row is terminal, so poisoning would leave the stale
// projection forever. Permanent delivery failures still poison immediately so
// their error is recorded honestly; the durable cleanup flag is then preserved
// by nextCleanupPending. Every other row at the attempt ceiling is poisoned.
func shouldPoisonDelivery(row OutboxRow, maxAttempts int, err error) bool {
	if errors.Is(err, ErrProjectionCleanupPending) {
		return false
	}
	if isPermanentDeliveryFailure(err) {
		return true
	}
	if row.ProjectionCleanupPending {
		return false
	}
	return row.Attempts >= maxAttempts
}

// nextCleanupPending computes the durable cleanup obligation carried by the
// next failure of row. A pending-cleanup error sets it, a terminal tombstone
// decision proves compensation completed and clears it, and every other error
// preserves the previously persisted flag.
func nextCleanupPending(row OutboxRow, err error) bool {
	if errors.Is(err, ErrProjectionCleanupPending) {
		return true
	}
	if errors.Is(err, ErrTombstonedResource) {
		return false
	}
	return row.ProjectionCleanupPending
}

func validateOutboxRow(row OutboxRow) error {
	if err := validateOutboxIdentity(row); err != nil {
		return err
	}
	class, fence := parseOutboxMetadata(row.Payload)
	if err := validateRedactionClass(class); err != nil {
		return err
	}
	if err := validateTombstoneFence(fence); err != nil {
		return err
	}
	if err := validateOutboxPayload(row); err != nil {
		return err
	}
	return nil
}

func validateOutboxIdentity(row OutboxRow) error {
	switch {
	case row.ID == uuid.Nil:
		return fmt.Errorf("evidenceoutbox: invalid row: id is required")
	case row.OrgID == uuid.Nil:
		return fmt.Errorf("evidenceoutbox: invalid row: org_id is required")
	case row.EventID == uuid.Nil:
		return fmt.Errorf("evidenceoutbox: invalid row: event_id is required")
	case strings.TrimSpace(row.AggregateID) == "":
		return fmt.Errorf("evidenceoutbox: invalid row: aggregate_id is required")
	case row.AggregateSeq <= 0:
		return fmt.Errorf("evidenceoutbox: invalid row: aggregate_seq must be positive")
	case strings.TrimSpace(row.SchemaVersion) == "":
		return fmt.Errorf("evidenceoutbox: invalid row: schema_version is required")
	case strings.TrimSpace(row.EventType) == "":
		return fmt.Errorf("evidenceoutbox: invalid row: event_type is required")
	default:
		return nil
	}
}

func parseOutboxMetadata(payload []byte) (RedactionClass, *TombstoneFence) {
	var metadata struct {
		RedactionClass RedactionClass  `json:"redaction_class"`
		TombstoneFence *TombstoneFence `json:"tombstone_fence"`
	}
	if err := json.Unmarshal(payload, &metadata); err != nil {
		return RedactionClassUnclassified, nil
	}
	if metadata.RedactionClass == "" {
		metadata.RedactionClass = RedactionClassUnclassified
	}
	return metadata.RedactionClass, metadata.TombstoneFence
}

func validateRedactionClass(class RedactionClass) error {
	switch class {
	case RedactionClassMetadata:
		return nil
	case RedactionClassUnclassified:
		return errRedactionUnclassified
	case RedactionClassRedacted:
		return errRedactionNotProjectable
	case RedactionClassProhibited:
		return errRedactionProhibited
	default:
		return fmt.Errorf("%w: %q", errRedactionUnsupported, class)
	}
}

func validateTombstoneFence(fence *TombstoneFence) error {
	if fence == nil {
		return errTombstoneFenceMissing
	}
	if strings.TrimSpace(fence.ResourceType) == "" {
		return errTombstoneFenceInvalid
	}
	if strings.TrimSpace(fence.ResourceID) == "" {
		return errTombstoneFenceInvalid
	}
	if fence.ResourceVersion <= 0 {
		return errTombstoneFenceInvalid
	}
	return nil
}

// permanentDeliveryFailures are delivery errors that replay can never resolve;
// a row failing with any of these is dead-lettered immediately.
var permanentDeliveryFailures = []error{
	errRedactionUnclassified,
	errRedactionNotProjectable,
	errRedactionProhibited,
	errRedactionUnsupported,
	errTombstoneFenceMissing,
	errTombstoneFenceInvalid,
	errFencedDeliveryRequired,
	ErrUnsupportedFenceResource,
	ErrTombstonedResource,
}

func isPermanentDeliveryFailure(err error) bool {
	for _, target := range permanentDeliveryFailures {
		if errors.Is(err, target) {
			return true
		}
	}
	return false
}

func validateOutboxPayload(row OutboxRow) error {
	actualDigest := strings.TrimSpace(row.PayloadDigest)
	switch {
	case len(row.Payload) == 0:
		return fmt.Errorf("evidenceoutbox: invalid row: payload is required")
	case actualDigest == "":
		return fmt.Errorf("evidenceoutbox: invalid row: payload_digest is required")
	case len(actualDigest) != hex.EncodedLen(sha256.Size) || !isHexDigest(actualDigest):
		return fmt.Errorf("evidenceoutbox: invalid row: payload_digest must be a SHA-256 hex digest")
	}

	expectedDigest, err := expectedOutboxPayloadDigest(row)
	if err != nil {
		return err
	}
	if !strings.EqualFold(actualDigest, expectedDigest) {
		return fmt.Errorf("evidenceoutbox: invalid row: payload_digest does not match payload (%s)", row.PayloadDigestScheme)
	}
	return nil
}

func expectedOutboxPayloadDigest(row OutboxRow) (string, error) {
	switch row.PayloadDigestScheme {
	case PayloadDigestSchemePostgresJSONBText:
		sum := sha256.Sum256(row.Payload)
		return hex.EncodeToString(sum[:]), nil
	case PayloadDigestSchemeJCSV1:
		_, digest, err := canonicaljson.Digest(row.Payload)
		if err != nil {
			return "", fmt.Errorf("evidenceoutbox: invalid row: payload is not canonicalizable: %w", err)
		}
		return digest, nil
	default:
		return "", fmt.Errorf("evidenceoutbox: invalid row: unsupported payload_digest_scheme %q", row.PayloadDigestScheme)
	}
}

func isHexDigest(value string) bool {
	var decoded [sha256.Size]byte
	_, err := hex.Decode(decoded[:], []byte(value))
	return err == nil
}

// CleanupBacklog returns the number of outbox rows in this relay's allowlist
// whose durable projection_cleanup_pending obligation is still set and whose
// evidence run/agent binding passes the same allowlist predicate as claim,
// recover, and mark. It is read-only and does not include obligations not yet
// persisted as the flag.
func (r *Relay) CleanupBacklog(ctx context.Context) (int64, error) {
	var n int64
	if err := r.db.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_count_cleanup_pending($1, $2)`,
		pq.Array(r.allowlist.orgIDStrings()), pq.Array(r.allowlist.agentIDStrings()),
	).Scan(&n); err != nil {
		return 0, fmt.Errorf("evidenceoutbox: cleanup backlog: %w", err)
	}
	return n, nil
}

// RecoverInFlight returns stale in_flight rows to pending for crash/replay.
func (r *Relay) RecoverInFlight(ctx context.Context, olderThan time.Duration) (int64, error) {
	if olderThan <= 0 {
		olderThan = 30 * time.Second
	}
	// Preserve sub-second ages (int(seconds) truncates time.Nanosecond → 0).
	secs := olderThan.Seconds()
	tx, err := r.db.BeginTx(ctx, nil)
	if err != nil {
		return 0, fmt.Errorf("evidenceoutbox: recover begin: %w", err)
	}
	//nolint:errcheck
	defer func() { _ = tx.Rollback() }()
	var n int64
	if err := tx.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_recover_in_flight($1, $2, $3)`, secs,
		pq.Array(r.allowlist.orgIDStrings()), pq.Array(r.allowlist.agentIDStrings()),
	).Scan(&n); err != nil {
		return 0, fmt.Errorf("evidenceoutbox: recover in_flight: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return 0, err
	}
	return n, nil
}

func (r *Relay) claimPending(ctx context.Context, tx *sql.Tx, limit int) ([]OutboxRow, error) {
	// payload::text preserves legacy digest bytes; the scheme column selects the verifier.
	rs, err := tx.QueryContext(ctx,
		`SELECT id, org_id, event_id, aggregate_id, aggregate_seq, schema_version,
			event_type, payload::text, payload_digest, payload_digest_scheme,
			delivery_status, attempts, available_at,
			last_error, created_at, delivered_at, projection_cleanup_pending
		FROM ibex_core.evidence_outbox_claim_pending($1, $2, $3)`, limit,
		pq.Array(r.allowlist.orgIDStrings()), pq.Array(r.allowlist.agentIDStrings()))
	if err != nil {
		return nil, fmt.Errorf("evidenceoutbox: claim: %w", err)
	}
	defer func() { _ = rs.Close() }()

	var out []OutboxRow
	for rs.Next() {
		row, err := scanOutboxRow(rs)
		if err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rs.Err()
}

func scanOutboxRow(rs *sql.Rows) (OutboxRow, error) {
	var row OutboxRow
	var delivered sql.NullTime
	var payload []byte
	if err := rs.Scan(
		&row.ID, &row.OrgID, &row.EventID, &row.AggregateID, &row.AggregateSeq,
		&row.SchemaVersion, &row.EventType, &payload, &row.PayloadDigest, &row.PayloadDigestScheme,
		&row.DeliveryStatus, &row.Attempts, &row.AvailableAt, &row.LastError,
		&row.CreatedAt, &delivered, &row.ProjectionCleanupPending,
	); err != nil {
		return OutboxRow{}, fmt.Errorf("evidenceoutbox: claim scan: %w", err)
	}
	row.Payload = json.RawMessage(payload)
	row.RedactionClass, row.TombstoneFence = parseOutboxMetadata(payload)
	if delivered.Valid {
		t := delivered.Time
		row.DeliveredAt = &t
	}
	return row, nil
}

func (r *Relay) markDelivered(ctx context.Context, row OutboxRow) error {
	tx, err := r.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	//nolint:errcheck
	defer func() { _ = tx.Rollback() }()
	var n int64
	if err := tx.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_mark_delivered($1, $2, $3, $4)`,
		row.ID, row.Attempts,
		pq.Array(r.allowlist.orgIDStrings()), pq.Array(r.allowlist.agentIDStrings()),
	).Scan(&n); err != nil {
		return fmt.Errorf("evidenceoutbox: mark delivered: %w", err)
	}
	if n != 1 {
		return fmt.Errorf("evidenceoutbox: stale claim ack id=%s attempts=%d affected=%d",
			row.ID, row.Attempts, n)
	}
	return tx.Commit()
}

func (r *Relay) markFailure(
	ctx context.Context, row OutboxRow, deliverErr error, cleanupPending bool,
) error {
	tx, err := r.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	//nolint:errcheck
	defer func() { _ = tx.Rollback() }()
	status := StatusFailed
	if shouldPoisonDelivery(row, r.maxAttempts, deliverErr) {
		status = StatusPoison
	}
	delaySecs := retryBackoffSeconds(row.Attempts)
	if status == StatusPoison {
		// The SQL helper requires a positive delay for every failure status.
		// Poison rows are terminal and never reclaimed, so this value is inert.
		delaySecs = 1
	}
	var n int64
	if err := tx.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_mark_failure($1, $2, $3, $4, $5, $6, $7, $8)`,
		row.ID, row.Attempts, status, truncErr(deliverErr), delaySecs, cleanupPending,
		pq.Array(r.allowlist.orgIDStrings()), pq.Array(r.allowlist.agentIDStrings()),
	).Scan(&n); err != nil {
		return fmt.Errorf("evidenceoutbox: mark failure: %w", err)
	}
	if n != 1 {
		return fmt.Errorf("evidenceoutbox: stale claim failure id=%s attempts=%d affected=%d",
			row.ID, row.Attempts, n)
	}
	return tx.Commit()
}

// retryBackoffSeconds returns exponential backoff with crypto jitter, capped at maxRetryBackoffSecs.
func retryBackoffSeconds(attempts int) int {
	exp := attempts
	if exp < 0 {
		exp = 0
	}
	if exp > maxBackoffExp {
		exp = maxBackoffExp
	}
	base := 1 << exp
	if base > maxRetryBackoffSecs {
		base = maxRetryBackoffSecs
	}
	half := base / 2
	if half < 1 {
		half = 1
	}
	span := base - half + 1
	n, err := rand.Int(rand.Reader, big.NewInt(int64(span)))
	if err != nil {
		return half
	}
	jittered := half + int(n.Int64())
	if jittered < 1 {
		jittered = 1
	}
	if jittered > maxRetryBackoffSecs {
		jittered = maxRetryBackoffSecs
	}
	return jittered
}

func truncErr(err error) string {
	if err == nil {
		return ""
	}
	s := strings.ToValidUTF8(err.Error(), "\uFFFD")
	if len(s) <= 500 {
		return s
	}
	s = s[:500]
	for len(s) > 0 && !utf8.ValidString(s) {
		s = s[:len(s)-1]
	}
	return s
}
