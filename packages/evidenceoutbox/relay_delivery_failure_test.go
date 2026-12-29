package evidenceoutbox

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

func TestUnit_ProcessBatch_DeliverFailureOutcomes(t *testing.T) {
	t.Parallel()
	cases := []deliverFailureCase{
		{
			name: "failed_below_max", attempts: 1, maxAttempts: 5,
			wantFailed: 1, markStatus: StatusFailed,
		},
		{
			name: "poison_at_max", attempts: 2, maxAttempts: 2,
			wantPoisoned: 1, markStatus: StatusPoison,
		},
		{
			name: "poison_on_unsupported_fence_resource", attempts: 1, maxAttempts: 5,
			wantPoisoned: 1, markStatus: StatusPoison,
			deliverErr:  fmt.Errorf("relay fence: %w", ErrUnsupportedFenceResource),
			wantErrText: "relay fence: evidenceoutbox: unsupported fence resource type",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			runDeliverFailureCase(t, tc)
		})
	}
}

type deliverFailureCase struct {
	name               string
	attempts           int
	maxAttempts        int
	wantFailed         int
	wantPoisoned       int
	wantCleanupPending int
	markStatus         string
	lastError          string
	cleanupPending     bool
	wantCleanup        bool
	deliverErr         error
	wantErrText        string
}

func runDeliverFailureCase(t *testing.T, tc deliverFailureCase) {
	t.Helper()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	defer func() {
		if err := mock.ExpectationsWereMet(); err != nil {
			t.Errorf("unmet sqlmock expectations: %v", err)
		}
	}()
	deliverErr := tc.deliverErr
	wantErrText := tc.wantErrText
	if deliverErr == nil {
		deliverErr = errors.New("sink down")
		wantErrText = "sink down"
	}
	d := &stubDeliverer{err: deliverErr}
	relay, err := NewRelay(db, d, RelayConfig{
		BatchSize: 1, MaxAttempts: tc.maxAttempts, Allowlist: testRelayAllowlist(),
	})
	if err != nil {
		t.Fatal(err)
	}

	id := uuid.New()
	org := uuid.New()
	eventID := uuid.New()
	now := time.Now()
	payload := validRelayPayload()
	mock.ExpectBegin()
	rows := sqlmock.NewRows([]string{
		"id", "org_id", "event_id", "aggregate_id", "aggregate_seq", "schema_version",
		"event_type", "payload", "payload_digest", "payload_digest_scheme", "delivery_status", "attempts", "available_at",
		"last_error", "created_at", "delivered_at", "projection_cleanup_pending",
	}).AddRow(id, org, eventID, "agg", int64(1), SchemaVersion, EventTypeRunCommitted,
		payload, validPayloadDigest(payload), PayloadDigestSchemeJCSV1, StatusInFlight, tc.attempts, now,
		tc.lastError, now, nil, tc.cleanupPending)
	mock.ExpectQuery(`evidence_outbox_claim_pending`).
		WithArgs(1, sqlmock.AnyArg(), sqlmock.AnyArg()).WillReturnRows(rows)
	mock.ExpectCommit()

	mock.ExpectBegin()
	mock.ExpectQuery(`evidence_outbox_mark_failure`).
		WithArgs(id, tc.attempts, tc.markStatus, wantErrText, sqlmock.AnyArg(), tc.wantCleanup,
			sqlmock.AnyArg(), sqlmock.AnyArg()).
		WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow(1))
	mock.ExpectCommit()

	res, err := relay.ProcessBatch(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	assertDeliverFailureResult(t, res, tc)
}

func assertDeliverFailureResult(
	t *testing.T, res RelayBatchResult, tc deliverFailureCase,
) {
	t.Helper()
	assertIntField(t, "failed", res.Failed, tc.wantFailed)
	assertIntField(t, "poisoned", res.Poisoned, tc.wantPoisoned)
	assertIntField(t, "cleanupPending", res.CleanupPending, tc.wantCleanupPending)
}

func assertIntField(t *testing.T, name string, got, want int) {
	t.Helper()
	if got != want {
		t.Fatalf("res.%s = %d, want %d", name, got, want)
	}
}
