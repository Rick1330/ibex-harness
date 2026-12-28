//go:build integration

package session

import (
	"context"
	"database/sql"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	sessionevidence "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session/evidence"
	"github.com/google/uuid"
)

type e2eOutboxRow struct {
	ID           uuid.UUID
	EventID      uuid.UUID
	AggregateID  string
	AggregateSeq int64
	EventType    string
	Payload      string
	Status       string
	LastError    string
}

type e2eProjectedRow struct {
	EventType string
	Payload   string
}

func metadataProducerE2E(sessionID uuid.UUID) *evidenceoutbox.ProducerMetadata {
	return &evidenceoutbox.ProducerMetadata{
		RedactionClass:        evidenceoutbox.RedactionClassMetadata,
		RedactionProofVersion: sessionevidence.RedactionProofVersion,
		ResourceType:          "session",
		ResourceID:            sessionID.String(),
		ResourceVersion:       1,
		Source:                "proxy.session.evidence",
	}
}

func newE2ETraceID() string {
	return strings.ReplaceAll(uuid.NewString(), "-", "")
}

func newE2EMarker(prefix string) string {
	return prefix + "_" + strings.ReplaceAll(uuid.NewString(), "-", "")
}

type outboxQueryE2E struct {
	ctx       context.Context
	db        *sql.DB
	orgID     uuid.UUID
	requestID string
}

func loadOutboxRowsByRequest(t *testing.T, q outboxQueryE2E) []e2eOutboxRow {
	t.Helper()
	rows, err := q.db.QueryContext(q.ctx, `
SELECT id, event_id, aggregate_id, aggregate_seq, event_type, payload::text,
       delivery_status, COALESCE(last_error, '')
FROM ibex_core.evidence_outbox
WHERE org_id = $1 AND aggregate_id = $2
ORDER BY aggregate_seq`, q.orgID, q.requestID)
	if err != nil {
		t.Fatalf("load outbox rows: %v", err)
	}
	defer func() { _ = rows.Close() }()
	var out []e2eOutboxRow
	for rows.Next() {
		var row e2eOutboxRow
		if err := rows.Scan(&row.ID, &row.EventID, &row.AggregateID, &row.AggregateSeq,
			&row.EventType, &row.Payload, &row.Status, &row.LastError); err != nil {
			t.Fatalf("scan outbox row: %v", err)
		}
		out = append(out, row)
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("iterate outbox rows: %v", err)
	}
	return out
}

func drainRelayE2E(t *testing.T, ctx context.Context, relay *evidenceoutbox.Relay, expected int) evidenceoutbox.RelayBatchResult {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	var total evidenceoutbox.RelayBatchResult
	for {
		batch, err := relay.ProcessBatch(ctx)
		if err != nil {
			t.Fatalf("relay ProcessBatch: %v", err)
		}
		total.Claimed += batch.Claimed
		total.Delivered += batch.Delivered
		total.Failed += batch.Failed
		total.Poisoned += batch.Poisoned
		if total.Claimed >= expected {
			return total
		}
		if time.Now().After(deadline) {
			t.Fatalf("relay did not claim expected rows: total=%+v want claimed>=%d", total, expected)
		}
		if batch.Claimed == 0 {
			time.Sleep(50 * time.Millisecond)
		}
	}
}

const (
	projectionPollDeadlineE2E = 5 * time.Second
	projectionPollIntervalE2E = 600 * time.Millisecond
)

type projectionCountKindE2E int

const (
	projectionCountExactKeyE2E projectionCountKindE2E = iota
	projectionCountAggregateE2E
)

type projectionQuerySpecE2E struct {
	kind       projectionCountKindE2E
	args       []any
	errorLabel string
	rowLabel   string
	detail     string
}

type projectionCountQueryE2E struct {
	conn       driver.Conn
	kind       projectionCountKindE2E
	args       []any
	want       uint64
	errorLabel string
	rowLabel   string
	detail     string
}

func waitForProjectionCountE2E(t *testing.T, ctx context.Context, wait projectionCountQueryE2E) {
	t.Helper()
	deadline := time.Now().Add(projectionPollDeadlineE2E)
	var last uint64
	for {
		err := queryProjectionCountE2E(ctx, wait, &last)
		if err != nil {
			t.Fatalf("query projected %s: %v", wait.errorLabel, err)
		}
		if last == wait.want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("projected %s rows=%d want %d (%s)", wait.rowLabel, last, wait.want, wait.detail)
		}
		time.Sleep(projectionPollIntervalE2E)
	}
}

func queryProjectionCountE2E(ctx context.Context, wait projectionCountQueryE2E, last *uint64) error {
	switch wait.kind {
	case projectionCountExactKeyE2E:
		return wait.conn.QueryRow(ctx,
			`SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?`,
			wait.args...).Scan(last)
	case projectionCountAggregateE2E:
		return wait.conn.QueryRow(ctx,
			`SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND aggregate_id = ?`,
			wait.args...).Scan(last)
	default:
		return fmt.Errorf("unknown projection count kind %d", wait.kind)
	}
}

func newProjectionCountQueryE2E(conn driver.Conn, want uint64, spec projectionQuerySpecE2E) projectionCountQueryE2E {
	return projectionCountQueryE2E{
		conn:       conn,
		kind:       spec.kind,
		args:       spec.args,
		want:       want,
		errorLabel: spec.errorLabel,
		rowLabel:   spec.rowLabel,
		detail:     spec.detail,
	}
}

func aggregateProjectionCountQueryE2E(conn driver.Conn, orgID uuid.UUID, aggregateID string, want uint64) projectionCountQueryE2E {
	return newProjectionCountQueryE2E(conn, want, projectionQuerySpecE2E{
		kind:       projectionCountAggregateE2E,
		args:       []any{orgID, aggregateID},
		errorLabel: "aggregate count",
		rowLabel:   "aggregate",
		detail:     fmt.Sprintf("org=%s aggregate=%s", orgID, aggregateID),
	})
}

type exactKeyProjectionRequestE2E struct {
	conn    driver.Conn
	orgID   uuid.UUID
	eventID uuid.UUID
	seq     int64
	want    uint64
}

func exactKeyProjectionCountQueryE2E(req exactKeyProjectionRequestE2E) projectionCountQueryE2E {
	return newProjectionCountQueryE2E(req.conn, req.want, projectionQuerySpecE2E{
		kind:       projectionCountExactKeyE2E,
		args:       []any{req.orgID, req.eventID, req.seq},
		errorLabel: "exact key",
		rowLabel:   "exact-key",
		detail:     fmt.Sprintf("org=%s event=%s seq=%d", req.orgID, req.eventID, req.seq),
	})
}

func loadProjectedRowsE2E(t *testing.T, ctx context.Context, conn driver.Conn, orgID uuid.UUID) []e2eProjectedRow {
	t.Helper()
	rows, err := conn.Query(ctx,
		`SELECT event_type, payload FROM ibex.evidence_events FINAL WHERE org_id = ?`, orgID)
	if err != nil {
		t.Fatalf("query projected rows: %v", err)
	}
	defer func() { _ = rows.Close() }()
	var out []e2eProjectedRow
	for rows.Next() {
		var row e2eProjectedRow
		if err := rows.Scan(&row.EventType, &row.Payload); err != nil {
			t.Fatalf("scan projected row: %v", err)
		}
		out = append(out, row)
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("iterate projected rows: %v", err)
	}
	return out
}
