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

type batchIsolationCase struct {
	name        string
	rows        int
	deliver     func(ctx context.Context, cancel context.CancelFunc, row OutboxRow, ids []uuid.UUID) error
	expect      func(mock sqlmock.Sqlmock, ids []uuid.UUID)
	wantResult  RelayBatchResult
	wantCalls   int
	wantErrText string
	wantErrIs   error
}

type batchIsolationOutcome struct {
	result RelayBatchResult
	calls  int
	err    error
}

func TestUnit_ProcessBatch_ContinuesAfterRowAckError(t *testing.T) {
	t.Parallel()
	runBatchIsolationCase(t, staleAckIsolationCase())
}

func TestUnit_ProcessBatch_ContinuesAfterRowMarkFailureError(t *testing.T) {
	t.Parallel()
	runBatchIsolationCase(t, staleMarkFailureIsolationCase())
}

func TestUnit_ProcessBatch_CanceledStopsRemainingRows(t *testing.T) {
	t.Parallel()
	runBatchIsolationCase(t, canceledIsolationCase("canceled stops remaining rows", 2, nil))
}

func TestUnit_ProcessBatch_CanceledDuringDeliverySkipsMarkFailure(t *testing.T) {
	t.Parallel()
	runBatchIsolationCase(t, canceledIsolationCase("canceled before mark skips mark_failure", 1, errors.New("sink down")))
}

type cleanupSettlementSpec struct {
	name        string
	affected    int
	commitErr   error
	wantErrText string
}

func TestUnit_ProcessBatch_CleanupObligationUncountedUntilSettled(t *testing.T) {
	t.Parallel()
	specs := []cleanupSettlementSpec{
		{"stale_mark_failure_keeps_cleanup_uncounted", 0, nil, "stale claim failure"},
		{"commit_failure_keeps_cleanup_uncounted", 1, errors.New("commit refused"), "commit refused"},
	}
	for _, spec := range specs {
		t.Run(spec.name, func(t *testing.T) {
			t.Parallel()
			runBatchIsolationCase(t, cleanupSettlementCase(spec))
		})
	}
}

func cleanupSettlementCase(spec cleanupSettlementSpec) batchIsolationCase {
	return batchIsolationCase{
		name: spec.name,
		rows: 1,
		deliver: func(context.Context, context.CancelFunc, OutboxRow, []uuid.UUID) error {
			return errors.New("sink down")
		},
		expect: func(mock sqlmock.Sqlmock, ids []uuid.UUID) {
			expectIsolationClaimWithSpecs(mock, []claimRowSpec{
				{id: ids[0], attempts: 1, cleanupPending: true},
			})
			mock.ExpectBegin()
			mock.ExpectQuery(`evidence_outbox_mark_failure`).
				WithArgs(ids[0], 1, StatusFailed, "sink down", sqlmock.AnyArg(), true,
					sqlmock.AnyArg(), sqlmock.AnyArg()).
				WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(spec.affected))
			expectRollbackAfterSettlement(mock, spec.commitErr)
		},
		wantResult:  RelayBatchResult{Claimed: 1},
		wantCalls:   1,
		wantErrText: spec.wantErrText,
	}
}

func expectRollbackAfterSettlement(mock sqlmock.Sqlmock, commitErr error) {
	if commitErr != nil {
		// A failed Commit marks the tx done; database/sql skips the deferred Rollback.
		mock.ExpectCommit().WillReturnError(commitErr)
		return
	}
	mock.ExpectRollback()
}

func staleAckIsolationCase() batchIsolationCase {
	return batchIsolationCase{
		name: "stale ack continues",
		rows: 2,
		deliver: func(context.Context, context.CancelFunc, OutboxRow, []uuid.UUID) error {
			return nil
		},
		expect: func(mock sqlmock.Sqlmock, ids []uuid.UUID) {
			expectIsolationClaim(mock, ids)
			expectAck(mock, ids[0], 0)
			mock.ExpectRollback()
			expectAck(mock, ids[1], 1)
			mock.ExpectCommit()
		},
		wantResult:  RelayBatchResult{Claimed: 2, Delivered: 1},
		wantCalls:   2,
		wantErrText: "stale claim ack",
	}
}

func staleMarkFailureIsolationCase() batchIsolationCase {
	return batchIsolationCase{
		name: "stale mark failure continues",
		rows: 2,
		deliver: func(_ context.Context, _ context.CancelFunc, row OutboxRow, ids []uuid.UUID) error {
			if row.ID == ids[0] {
				return errors.New("sink down")
			}
			return nil
		},
		expect: func(mock sqlmock.Sqlmock, ids []uuid.UUID) {
			expectIsolationClaim(mock, ids)
			mock.ExpectBegin()
			mock.ExpectQuery(`evidence_outbox_mark_failure`).
				WithArgs(ids[0], 1, StatusFailed, "sink down", sqlmock.AnyArg(), false,
					sqlmock.AnyArg(), sqlmock.AnyArg()).
				WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(0))
			mock.ExpectRollback()
			expectAck(mock, ids[1], 1)
			mock.ExpectCommit()
		},
		wantResult:  RelayBatchResult{Claimed: 2, Delivered: 1},
		wantCalls:   2,
		wantErrText: "stale claim failure",
	}
}

func canceledIsolationCase(name string, rows int, deliverErr error) batchIsolationCase {
	return batchIsolationCase{
		name: name,
		rows: rows,
		deliver: func(_ context.Context, cancel context.CancelFunc, _ OutboxRow, _ []uuid.UUID) error {
			cancel()
			return deliverErr
		},
		expect: func(mock sqlmock.Sqlmock, ids []uuid.UUID) {
			expectIsolationClaim(mock, ids)
		},
		wantResult: RelayBatchResult{Claimed: rows},
		wantCalls:  1,
		wantErrIs:  context.Canceled,
	}
}

func runBatchIsolationCase(t *testing.T, tc batchIsolationCase) {
	t.Helper()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	ids := isolationRowIDs(tc.rows)
	d := &funcDeliverer{fn: func(_ context.Context, row OutboxRow) error {
		return tc.deliver(ctx, cancel, row, ids)
	}}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: tc.rows, MaxAttempts: 3, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}
	tc.expect(mock, ids)
	res, err := relay.ProcessBatch(ctx)
	assertBatchIsolationOutcome(t, tc, batchIsolationOutcome{result: res, calls: d.calls, err: err})
	assertMockExpectations(t, mock)
}

func isolationRowIDs(n int) []uuid.UUID {
	ids := make([]uuid.UUID, n)
	for i := range ids {
		ids[i] = uuid.New()
	}
	return ids
}

func expectIsolationClaim(mock sqlmock.Sqlmock, ids []uuid.UUID) {
	specs := make([]claimRowSpec, len(ids))
	for i, id := range ids {
		specs[i] = claimRowSpec{id: id, attempts: 1}
	}
	expectIsolationClaimWithSpecs(mock, specs)
}

func expectIsolationClaimWithSpecs(mock sqlmock.Sqlmock, specs []claimRowSpec) {
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(len(specs), sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(claimRows17(specs...))
	mock.ExpectCommit()
}

func assertBatchIsolationOutcome(
	t *testing.T, tc batchIsolationCase, got batchIsolationOutcome,
) {
	t.Helper()
	if !batchIsolationErrMatches(got.err, tc.wantErrIs, tc.wantErrText) {
		t.Fatalf("err=%v want %v %q", got.err, tc.wantErrIs, tc.wantErrText)
	}
	if got.result != tc.wantResult {
		t.Fatalf("res=%+v want %+v", got.result, tc.wantResult)
	}
	if got.calls != tc.wantCalls {
		t.Fatalf("deliveries=%d want %d", got.calls, tc.wantCalls)
	}
}

func batchIsolationErrMatches(err, wantIs error, wantText string) bool {
	if wantIs != nil {
		return errors.Is(err, wantIs)
	}
	return err != nil && strings.Contains(err.Error(), wantText)
}

func expectAck(mock sqlmock.Sqlmock, id uuid.UUID, affected int) {
	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_mark_delivered`).
		WithArgs(id, 1, sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(affected))
}
