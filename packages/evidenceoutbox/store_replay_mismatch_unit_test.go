package evidenceoutbox

import (
	"context"
	"database/sql/driver"
	"errors"
	"reflect"
	"strings"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/google/uuid"
)

type replayRunRow struct {
	agentID        driver.Value
	sessionID      driver.Value
	traceID        string
	status         string
	errorCode      driver.Value
	completeness   string
	modelID        driver.Value
	inputTokens    int64
	outputTokens   int64
	totalTokens    int64
	captureMode    string
	sampleDecision string
}

func defaultReplayRunRow(traceID string) replayRunRow {
	return replayRunRow{
		traceID:        traceID,
		status:         "ok",
		completeness:   "partial",
		captureMode:    "metadata",
		sampleDecision: "sampled",
	}
}

func newReplayRows(runID uuid.UUID, requestID string, row replayRunRow, outboxIDs string) *sqlmock.Rows {
	return sqlmock.NewRows([]string{
		"id", "request_id", "agent_id", "session_id", "trace_id", "status",
		"error_code", "completeness", "model_id", "input_tokens", "output_tokens",
		"total_tokens", "capture_mode", "sample_decision", "outbox_ids",
	}).AddRow(
		runID, requestID, row.agentID, row.sessionID, row.traceID, row.status,
		row.errorCode, row.completeness, row.modelID, row.inputTokens, row.outputTokens,
		row.totalTokens, row.captureMode, row.sampleDecision, outboxIDs,
	)
}

func TestUnit_PersistRun_RejectsReplayMismatch(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name   string
		mutate func(*replayRunRow)
	}{
		{
			name: "trace_id",
			mutate: func(row *replayRunRow) {
				row.traceID = "dddddddddddddddddddddddddddddddd"
			},
		},
		{
			name: "token_usage",
			mutate: func(row *replayRunRow) {
				row.inputTokens, row.outputTokens, row.totalTokens = 1, 2, 3
			},
		},
		{
			name: "model_id",
			mutate: func(row *replayRunRow) {
				row.modelID = "other-model"
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			db, mock, err := sqlmock.New()
			if err != nil {
				t.Fatal(err)
			}
			defer func() { _ = db.Close() }()
			store, err := NewStore(db)
			if err != nil {
				t.Fatal(err)
			}
			org := uuid.New()
			runID := uuid.New()
			outboxID := uuid.New()
			row := defaultReplayRunRow("cccccccccccccccccccccccccccccccc")
			tc.mutate(&row)
			mock.ExpectBegin()
			mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
			mock.ExpectExec(`SELECT set_config`).WithArgs(org.String()).WillReturnResult(sqlmock.NewResult(0, 1))
			mock.ExpectQuery(`SELECT r\.id, r\.request_id`).WithArgs(org, "req-replay").
				WillReturnRows(newReplayRows(runID, "req-replay", row, "{"+outboxID.String()+"}"))
			mock.ExpectRollback()

			result, err := store.PersistRun(context.Background(), RunInput{
				OrgID: org, RequestID: "req-replay", TraceID: "cccccccccccccccccccccccccccccccc",
			})
			if !errors.Is(err, ErrReplayMismatch) {
				t.Fatalf("err=%v want ErrReplayMismatch", err)
			}
			if !reflect.DeepEqual(result, PersistResult{}) {
				t.Fatalf("result=%+v want zero result on mismatch", result)
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestUnit_PersistRun_MalformedReplayOutboxIDFailsClosed(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	store, err := NewStore(db)
	if err != nil {
		t.Fatal(err)
	}
	org := uuid.New()
	runID := uuid.New()
	mock.ExpectBegin()
	mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectExec(`SELECT set_config`).WithArgs(org.String()).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(`SELECT r\.id, r\.request_id`).WithArgs(org, "req-replay").
		WillReturnRows(newReplayRows(runID, "req-replay",
			defaultReplayRunRow("cccccccccccccccccccccccccccccccc"), "{not-a-uuid}"))
	mock.ExpectRollback()

	result, err := store.PersistRun(context.Background(), RunInput{
		OrgID: org, RequestID: "req-replay", TraceID: "cccccccccccccccccccccccccccccccc",
	})
	if err == nil || !strings.Contains(err.Error(), "parse existing outbox id") {
		t.Fatalf("err=%v want parse existing outbox id error", err)
	}
	if errors.Unwrap(err) == nil {
		t.Fatalf("err=%v want wrapped parse error", err)
	}
	if !reflect.DeepEqual(result, PersistResult{}) {
		t.Fatalf("result=%+v want zero result on malformed outbox id", result)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}
