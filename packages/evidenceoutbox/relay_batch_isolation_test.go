package evidenceoutbox

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

type claimRowSpec struct {
	id             uuid.UUID
	attempts       int
	cleanupPending bool
}

func claimRows17(specs ...claimRowSpec) *sqlmock.Rows {
	rows := sqlmock.NewRows([]string{
		"id", "org_id", "event_id", "aggregate_id", "aggregate_seq", "schema_version",
		"event_type", "payload", "payload_digest", "payload_digest_scheme", "delivery_status", "attempts", "available_at",
		"last_error", "created_at", "delivered_at", "projection_cleanup_pending",
	})
	now := time.Now()
	payload := validRelayPayload()
	digest := validPayloadDigest(payload)
	for _, spec := range specs {
		rows.AddRow(spec.id, uuid.New(), uuid.New(), "agg", int64(1), SchemaVersion, EventTypeRunCommitted,
			payload, digest, PayloadDigestSchemeJCSV1, StatusInFlight, spec.attempts, now,
			"", now, nil, spec.cleanupPending)
	}
	return rows
}

type funcDeliverer struct {
	calls int
	fn    func(ctx context.Context, row OutboxRow) error
}

func (d *funcDeliverer) Deliver(ctx context.Context, row OutboxRow) error {
	d.calls++
	if d.fn != nil {
		return d.fn(ctx, row)
	}
	return nil
}

func (d *funcDeliverer) DeliverWithTombstoneFence(
	ctx context.Context, row OutboxRow, _ TombstoneFence,
) error {
	return d.Deliver(ctx, row)
}

func TestUnit_ProcessBatch_ContinuesAfterRowAckError(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	id1, id2 := uuid.New(), uuid.New()
	d := &funcDeliverer{}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: 2, MaxAttempts: 3, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(2, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(claimRows17(claimRowSpec{id: id1, attempts: 1}, claimRowSpec{id: id2, attempts: 1}))
	mock.ExpectCommit()
	expectAck(mock, id1, 0)
	mock.ExpectRollback()
	expectAck(mock, id2, 1)
	mock.ExpectCommit()

	res, err := relay.ProcessBatch(context.Background())
	if err == nil || !strings.Contains(err.Error(), "stale claim ack") {
		t.Fatalf("err=%v want stale claim ack", err)
	}
	if res != (RelayBatchResult{Claimed: 2, Delivered: 1}) {
		t.Fatalf("res=%+v want claimed=2 delivered=1", res)
	}
	if d.calls != 2 {
		t.Fatalf("deliveries=%d want 2", d.calls)
	}
	assertMockExpectations(t, mock)
}

func TestUnit_ProcessBatch_ContinuesAfterRowMarkFailureError(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	id1, id2 := uuid.New(), uuid.New()
	d := &funcDeliverer{fn: func(_ context.Context, row OutboxRow) error {
		if row.ID == id1 {
			return errors.New("sink down")
		}
		return nil
	}}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: 2, MaxAttempts: 3, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(2, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(claimRows17(claimRowSpec{id: id1, attempts: 1}, claimRowSpec{id: id2, attempts: 1}))
	mock.ExpectCommit()
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_mark_failure`).
		WithArgs(id1, 1, StatusFailed, "sink down", sqlmock.AnyArg(), false,
			sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(0))
	mock.ExpectRollback()
	expectAck(mock, id2, 1)
	mock.ExpectCommit()

	res, err := relay.ProcessBatch(context.Background())
	if err == nil || !strings.Contains(err.Error(), "stale claim failure") {
		t.Fatalf("err=%v want stale claim failure", err)
	}
	if res != (RelayBatchResult{Claimed: 2, Delivered: 1}) {
		t.Fatalf("res=%+v want claimed=2 delivered=1", res)
	}
	if d.calls != 2 {
		t.Fatalf("deliveries=%d want 2", d.calls)
	}
	assertMockExpectations(t, mock)
}

func expectAck(mock sqlmock.Sqlmock, id uuid.UUID, affected int) {
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_mark_delivered`).
		WithArgs(id, 1, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(affected))
}

func TestUnit_ProcessBatch_CanceledStopsRemainingRows(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	d := &funcDeliverer{fn: func(context.Context, OutboxRow) error {
		cancel()
		return nil
	}}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: 2, MaxAttempts: 3, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(2, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(claimRows17(
			claimRowSpec{id: uuid.New(), attempts: 1},
			claimRowSpec{id: uuid.New(), attempts: 1},
		))
	mock.ExpectCommit()

	res, err := relay.ProcessBatch(ctx)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err=%v want context canceled", err)
	}
	if res != (RelayBatchResult{Claimed: 2}) {
		t.Fatalf("res=%+v want claimed=2 only", res)
	}
	if d.calls != 1 {
		t.Fatalf("deliveries=%d want 1", d.calls)
	}
	assertMockExpectations(t, mock)
}

func TestUnit_ProcessBatch_CanceledDuringDeliverySkipsMarkFailure(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	d := &funcDeliverer{fn: func(context.Context, OutboxRow) error {
		cancel()
		return errors.New("sink down")
	}}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: 1, MaxAttempts: 3, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(1, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(claimRows17(claimRowSpec{id: uuid.New(), attempts: 1}))
	mock.ExpectCommit()

	res, err := relay.ProcessBatch(ctx)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err=%v want context canceled", err)
	}
	if res != (RelayBatchResult{Claimed: 1}) {
		t.Fatalf("res=%+v want claimed=1 only", res)
	}
	if d.calls != 1 {
		t.Fatalf("deliveries=%d want 1", d.calls)
	}
	assertMockExpectations(t, mock)
}
