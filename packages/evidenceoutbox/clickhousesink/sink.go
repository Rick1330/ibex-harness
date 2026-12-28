// Package clickhousesink contains a non-production evidence projection pilot.
// ClickHouse is deliberately treated as a projection, never as lifecycle
// authority or an acknowledgement source.
package clickhousesink

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

const insertQuery = `INSERT INTO ibex.evidence_events (
	org_id, event_id, aggregate_id, aggregate_seq, schema_version, event_type,
	redaction_class, resource_type, resource_id, resource_version, payload, received_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`

// deleteProjectionQuery is an exact-key, idempotent compensation mutation.
// It removes only the projection keyed by (org_id, event_id, aggregate_seq);
// ClickHouse mutations are non-atomic and eventually applied, so retries may
// observe residual rows briefly and re-run this cleanup. The authoritative
// fence remains the lifecycle source of truth.
const deleteProjectionQuery = `ALTER TABLE ibex.evidence_events DELETE WHERE org_id = ? AND event_id = ? AND aggregate_seq = ? SETTINGS mutations_sync = 1`

// FenceChecker is implemented by the authoritative PostgreSQL lifecycle owner.
// The ClickHouse sink refuses to project a row when this check is unavailable.
type FenceChecker interface {
	CheckFence(ctx context.Context, orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) error
}

type sinkConn interface {
	QueryRow(ctx context.Context, query string, args ...any) driver.Row
	Exec(ctx context.Context, query string, args ...any) error
	Ping(ctx context.Context) error
	Close() error
}

// Sink is an at-least-once ClickHouse projection deliverer. Dedupe is checked
// under the tenant predicate (org_id, event_id, aggregate_seq); the table's
// ReplacingMergeTree provides eventual duplicate collapse as a second guard.
type Sink struct {
	conn   sinkConn
	fences FenceChecker
	mu     sync.Mutex
	now    func() time.Time
}

// New constructs a sink. A nil fence checker is rejected because ClickHouse
// cannot certify tombstone/version authority itself.
func New(conn sinkConn, fences FenceChecker) (*Sink, error) {
	if conn == nil {
		return nil, fmt.Errorf("clickhousesink: connection is required")
	}
	if fences == nil {
		return nil, fmt.Errorf("clickhousesink: authoritative fence checker is required")
	}
	return &Sink{conn: conn, fences: fences, now: time.Now}, nil
}

// Open parses a clickhouse-go DSN, pings the server, and constructs a sink.
func Open(ctx context.Context, dsn string, fences FenceChecker) (*Sink, error) {
	options, err := clickhouse.ParseDSN(dsn)
	if err != nil {
		return nil, fmt.Errorf("clickhousesink: parse dsn: %w", err)
	}
	conn, err := clickhouse.Open(options)
	if err != nil {
		return nil, fmt.Errorf("clickhousesink: open: %w", err)
	}
	if err := conn.Ping(ctx); err != nil {
		_ = conn.Close()
		return nil, fmt.Errorf("clickhousesink: ping: %w", err)
	}
	sink, err := New(conn, fences)
	if err != nil {
		_ = conn.Close()
		return nil, err
	}
	return sink, nil
}

// Close closes the underlying ClickHouse connection.
func (s *Sink) Close() error { return s.conn.Close() }

// Ping probes the underlying ClickHouse connection for readiness checks.
func (s *Sink) Ping(ctx context.Context) error { return s.conn.Ping(ctx) }

// DeliverWithTombstoneFence implements evidenceoutbox.TombstoneFencedDeliverer.
func (s *Sink) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	if err := validateRow(row, fence); err != nil {
		return err
	}
	if err := s.fences.CheckFence(ctx, row.OrgID, fence); err != nil {
		return s.handlePreWriteFenceError(ctx, row, err)
	}
	// Serialize this process's dedupe+insert+recheck+compensation. Cross-process
	// correctness remains eventual via the ReplacingMergeTree key and idempotent
	// exact-key compensation, not an atomic lifecycle transaction.
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.projectIfAbsent(ctx, row, fence); err != nil {
		return err
	}
	return s.recheckAfterWrite(ctx, row, fence)
}

// handlePreWriteFenceError compensates a terminal tombstone that may have been
// projected by an earlier crashed attempt; other fence errors fail closed.
func (s *Sink) handlePreWriteFenceError(ctx context.Context, row evidenceoutbox.OutboxRow, fenceErr error) error {
	if !errors.Is(fenceErr, evidenceoutbox.ErrTombstonedResource) {
		return fmt.Errorf("clickhousesink: authoritative fence check: %w", fenceErr)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if compErr := s.compensateProjection(ctx, row); compErr != nil {
		return compensationFailureError("pre-write", fenceErr, compErr)
	}
	return fmt.Errorf("clickhousesink: authoritative fence check: %w", fenceErr)
}

// projectIfAbsent writes the projection unless this exact tenant key already exists.
func (s *Sink) projectIfAbsent(ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	var count uint64
	if err := s.conn.QueryRow(ctx, `SELECT count() FROM ibex.evidence_events WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?`, row.OrgID, row.EventID, row.AggregateSeq).Scan(&count); err != nil {
		return fmt.Errorf("clickhousesink: dedupe lookup: %w", err)
	}
	if count > 0 {
		return nil
	}
	if err := s.conn.Exec(ctx, insertQuery,
		row.OrgID, row.EventID, row.AggregateID, row.AggregateSeq, row.SchemaVersion,
		row.EventType, row.RedactionClass, fence.ResourceType, fence.ResourceID,
		fence.ResourceVersion, string(row.Payload), s.now().UTC()); err != nil {
		return fmt.Errorf("clickhousesink: insert projection: %w", err)
	}
	return nil
}

// recheckAfterWrite closes the window where the fence flips after the pre-check
// or before a dedupe hit on a crashed remnant.
func (s *Sink) recheckAfterWrite(ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	if err := s.fences.CheckFence(ctx, row.OrgID, fence); err != nil {
		if !errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
			return fmt.Errorf("clickhousesink: post-write authoritative fence check: %w", err)
		}
		if compErr := s.compensateProjection(ctx, row); compErr != nil {
			return compensationFailureError("post-write", err, compErr)
		}
		return fmt.Errorf("clickhousesink: post-write authoritative fence check: %w", err)
	}
	return nil
}

// compensateProjection deletes the exact projection key with an idempotent
// ClickHouse mutation. Callers must hold s.mu.
func (s *Sink) compensateProjection(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	if err := validateIdentity(row); err != nil {
		return err
	}
	if err := s.conn.Exec(ctx, deleteProjectionQuery, row.OrgID, row.EventID, row.AggregateSeq); err != nil {
		return fmt.Errorf("clickhousesink: compensate projection: %w", err)
	}
	return nil
}

// compensationFailureError reports a failed cleanup as retryable. It must not
// wrap the terminal tombstone sentinel; otherwise the relay would dead-letter
// the row and leave an unacknowledged ClickHouse projection behind.
func compensationFailureError(phase string, fenceErr, compErr error) error {
	return fmt.Errorf("clickhousesink: %s tombstone compensation failed (retryable): %w: %w; fence: %v",
		phase, evidenceoutbox.ErrProjectionCleanupPending, compErr, fenceErr)
}

func validateRow(row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	if err := validateIdentity(row); err != nil {
		return err
	}
	if err := validatePayload(row); err != nil {
		return err
	}
	return validateFence(fence)
}

func validateIdentity(row evidenceoutbox.OutboxRow) error {
	if row.OrgID == uuid.Nil {
		return fmt.Errorf("clickhousesink: invalid tenant identity")
	}
	if row.EventID == uuid.Nil {
		return fmt.Errorf("clickhousesink: invalid event identity")
	}
	if row.AggregateSeq <= 0 {
		return fmt.Errorf("clickhousesink: invalid tenant/event identity")
	}
	return nil
}

func validatePayload(row evidenceoutbox.OutboxRow) error {
	if row.SchemaVersion == "" {
		return fmt.Errorf("clickhousesink: incomplete outbox row")
	}
	if row.EventType == "" {
		return fmt.Errorf("clickhousesink: incomplete outbox row")
	}
	if len(row.Payload) == 0 {
		return fmt.Errorf("clickhousesink: incomplete outbox row")
	}
	return nil
}

func validateFence(fence evidenceoutbox.TombstoneFence) error {
	if fence.ResourceType == "" {
		return fmt.Errorf("clickhousesink: invalid tombstone fence")
	}
	if fence.ResourceID == "" {
		return fmt.Errorf("clickhousesink: invalid tombstone fence")
	}
	if fence.ResourceVersion <= 0 {
		return fmt.Errorf("clickhousesink: invalid tombstone fence")
	}
	return nil
}
