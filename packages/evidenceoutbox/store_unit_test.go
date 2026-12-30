package evidenceoutbox

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
	"github.com/Rick1330/ibex-harness/packages/canonicaljson"
	"github.com/google/uuid"
)

func TestUnit_NewStore_RequiresDB(t *testing.T) {
	t.Parallel()
	if _, err := NewStore(nil); err == nil {
		t.Fatal("expected error")
	}
}

func TestUnit_PersistRun_Validation(t *testing.T) {
	t.Parallel()
	db, _, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	store, err := NewStore(db)
	if err != nil {
		t.Fatal(err)
	}
	_, err = store.PersistRun(context.Background(), RunInput{})
	if err == nil {
		t.Fatal("expected validation error")
	}
}

func marshalOutboxPayloadForTest(
	t *testing.T,
	payload any,
	class RedactionClass,
	fence *TombstoneFence,
) map[string]json.RawMessage {
	t.Helper()
	raw, err := marshalOutboxPayload(payload, class, fence)
	if err != nil {
		t.Fatalf("marshalOutboxPayload: %v", err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		t.Fatalf("unmarshal outbox payload: %v", err)
	}
	return fields
}

func TestUnit_MarshalOutboxPayloadAddsTrustedMetadata(t *testing.T) {
	t.Parallel()
	fence := &TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 7}
	payload := marshalOutboxPayloadForTest(t, map[string]any{"event_id": "evt-1"}, RedactionClassMetadata, fence)
	if string(payload["redaction_class"]) != `"metadata"` {
		t.Fatalf("redaction_class=%s", payload["redaction_class"])
	}
	var gotFence TombstoneFence
	if err := json.Unmarshal(payload["tombstone_fence"], &gotFence); err != nil {
		t.Fatal(err)
	}
	if gotFence != *fence {
		t.Fatalf("tombstone_fence=%+v want %+v", gotFence, *fence)
	}
}

func TestUnit_MarshalOutboxPayloadDefaultsUnclassified(t *testing.T) {
	t.Parallel()
	payload := marshalOutboxPayloadForTest(t, map[string]any{"event_id": "evt-2"}, "", nil)
	if string(payload["redaction_class"]) != `"unclassified"` {
		t.Fatalf("missing producer classification was upgraded: %s", payload["redaction_class"])
	}
}

func TestUnit_MarshalOutboxPayloadAcceptsProhibitedClass(t *testing.T) {
	t.Parallel()
	payload := marshalOutboxPayloadForTest(
		t, map[string]any{"event_id": "evt-3"}, RedactionClassProhibited, nil,
	)
	if string(payload["redaction_class"]) != `"prohibited"` {
		t.Fatalf("redaction_class=%s want prohibited", payload["redaction_class"])
	}
}

func TestUnit_MarshalOutboxPayloadRejectsUnsupportedClass(t *testing.T) {
	t.Parallel()
	if _, err := marshalOutboxPayload(map[string]any{"event_id": "evt-4"}, RedactionClass("unknown"), nil); err == nil {
		t.Fatal("expected unsupported redaction class to be rejected")
	}
}

func TestUnit_MarshalOutboxPayloadRejectsCallerSuppliedClass(t *testing.T) {
	t.Parallel()
	if _, err := marshalOutboxPayload(
		map[string]any{"redaction_class": "metadata"}, RedactionClassMetadata, nil,
	); err == nil {
		t.Fatal("expected caller-supplied redaction_class to be rejected")
	}
}

func TestUnit_MarshalOutboxPayloadRejectsCallerSuppliedFence(t *testing.T) {
	t.Parallel()
	if _, err := marshalOutboxPayload(
		map[string]any{"tombstone_fence": map[string]any{}}, RedactionClassMetadata, nil,
	); err == nil {
		t.Fatal("expected caller-supplied tombstone_fence to be rejected")
	}
}

func TestUnit_MarshalOutboxPayloadRejectsUnserializablePayload(t *testing.T) {
	t.Parallel()
	_, err := marshalOutboxPayload(make(chan int), RedactionClassMetadata, nil)
	var unsupported *json.UnsupportedTypeError
	if !errors.As(err, &unsupported) {
		t.Fatalf("err=%v want unsupported-type marshal error", err)
	}
}

func TestUnit_DecodePayloadFieldsRejectsMalformedJSON(t *testing.T) {
	t.Parallel()
	if _, err := decodePayloadFields([]byte("{")); err == nil {
		t.Fatal("expected malformed JSON to be rejected")
	}
}

func TestUnit_MarshalOutboxPayloadRequiresJSONObject(t *testing.T) {
	t.Parallel()
	_, err := marshalOutboxPayload(nil, RedactionClassMetadata, nil)
	if err == nil || !strings.Contains(err.Error(), "payload must be a JSON object") {
		t.Fatalf("err=%v want JSON object validation error", err)
	}
}

func TestUnit_MarshalOutboxPayloadRejectsInvalidFence(t *testing.T) {
	t.Parallel()
	_, err := marshalOutboxPayload(
		map[string]any{"event_id": "evt-5"}, RedactionClassMetadata, &TombstoneFence{},
	)
	if !errors.Is(err, errTombstoneFenceInvalid) {
		t.Fatalf("err=%v want invalid tombstone fence", err)
	}
}

func TestUnit_ValidateRunInputRejectsInvalidFence(t *testing.T) {
	t.Parallel()
	err := validateRunInput(RunInput{
		TombstoneFence: &TombstoneFence{ResourceType: "memory", ResourceID: "mem-1"},
	})
	if !errors.Is(err, errTombstoneFenceInvalid) {
		t.Fatalf("err=%v want invalid tombstone fence", err)
	}
}

func TestUnit_MarshalOutboxPayloadAddsProducerProof(t *testing.T) {
	t.Parallel()
	producer := &ProducerMetadata{
		RedactionClass: RedactionClassMetadata, RedactionProofVersion: "redaction/v1",
		ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 7,
		Source: "proxy.session",
	}
	payload, err := marshalOutboxPayload(map[string]any{"event_id": "evt-6"}, RedactionClassMetadata, nil, producer)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(payload, &fields); err != nil {
		t.Fatal(err)
	}
	if string(fields["redaction_proof_version"]) != `"redaction/v1"` || string(fields["source"]) != `"proxy.session"` {
		t.Fatalf("producer proof fields missing: %s", payload)
	}
}

func TestUnit_ValidateRunInputRejectsIncompleteProducerProof(t *testing.T) {
	t.Parallel()
	err := validateRunInput(RunInput{Producer: &ProducerMetadata{RedactionClass: RedactionClassMetadata}})
	if err == nil || !strings.Contains(err.Error(), "producer metadata is incomplete") {
		t.Fatalf("err=%v want incomplete producer metadata", err)
	}
}

func TestUnit_ValidateRunInputRequiresProducerForMetadataClass(t *testing.T) {
	t.Parallel()
	err := validateRunInput(RunInput{RedactionClass: RedactionClassMetadata})
	if err == nil || !strings.Contains(err.Error(), "requires producer metadata") {
		t.Fatalf("err=%v want producer metadata requirement", err)
	}
}

func TestUnit_MarshalOutboxPayloadUsesProducerClassWhenRunClassEmpty(t *testing.T) {
	t.Parallel()
	producer := &ProducerMetadata{
		RedactionClass: RedactionClassMetadata, RedactionProofVersion: "redaction/v1",
		ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 7,
		Source: "proxy.session",
	}
	payload, err := marshalOutboxPayload(map[string]any{"event_id": "evt-7"}, "", nil, producer)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(payload, &fields); err != nil {
		t.Fatal(err)
	}
	if string(fields["redaction_class"]) != `"metadata"` {
		t.Fatalf("redaction_class=%s want metadata", fields["redaction_class"])
	}
}

func TestUnit_EnqueueOutboxPersistsJCSV1Scheme(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	orgID := uuid.New()
	fence := &TombstoneFence{ResourceType: "memory", ResourceID: "mem-1", ResourceVersion: 1}
	payload := map[string]any{"event_id": "evt-1"}
	raw, err := marshalOutboxPayload(payload, RedactionClassMetadata, fence)
	if err != nil {
		t.Fatal(err)
	}
	_, digest, err := canonicaljson.Digest(raw)
	if err != nil {
		t.Fatal(err)
	}

	mock.ExpectBegin()
	tx, err := db.BeginTx(context.Background(), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WithArgs(
		sqlmock.AnyArg(), orgID, sqlmock.AnyArg(), "req-1", int64(1), SchemaVersion,
		EventTypeRunCommitted, raw, digest, PayloadDigestSchemeJCSV1, StatusPending,
	).WillReturnResult(sqlmock.NewResult(0, 1))
	if _, err := enqueueOutbox(context.Background(), tx, outboxWrite{
		OrgID: orgID, AggregateID: "req-1", Seq: 1, EventType: EventTypeRunCommitted,
		RedactionClass: RedactionClassMetadata, TombstoneFence: fence, Payload: payload,
	}); err != nil {
		t.Fatal(err)
	}
	mock.ExpectCommit()
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func TestUnit_EnqueueOutboxRejectsDuplicateNestedJSONNames(t *testing.T) {
	t.Parallel()
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = db.Close() }()
	mock.ExpectBegin()
	tx, err := db.BeginTx(context.Background(), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = tx.Rollback() }()
	_, err = enqueueOutbox(context.Background(), tx, outboxWrite{
		OrgID: uuid.New(), AggregateID: "req-duplicate", Seq: 1,
		EventType: EventTypeRunCommitted, Payload: map[string]json.RawMessage{
			"nested": json.RawMessage(`{"duplicate":1,"duplicate":2}`),
		},
	})
	if err == nil || !strings.Contains(err.Error(), "canonicalize payload") {
		t.Fatalf("err=%v want canonicalization error", err)
	}
	mock.ExpectRollback()
	if err := tx.Rollback(); err != nil {
		t.Fatal(err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func TestUnit_PersistRun_HappyPathMinimal(t *testing.T) {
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

	org := uuid.MustParse("11111111-1111-1111-1111-111111111111")
	digest := "sha256:deadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
	mock.ExpectBegin()
	mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectExec(`SELECT set_config`).WithArgs(org.String()).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(`SELECT r\.id, r\.request_id`).WithArgs(org, "req-1").WillReturnError(sql.ErrNoRows)
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_runs`).
		WithArgs(
			sqlmock.AnyArg(), org, sqlmock.AnyArg(), sqlmock.AnyArg(), "req-1",
			"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", sqlmock.AnyArg(), sqlmock.AnyArg(),
			sqlmock.AnyArg(), sqlmock.AnyArg(), sqlmock.AnyArg(), sqlmock.AnyArg(),
			sqlmock.AnyArg(), sqlmock.AnyArg(), sqlmock.AnyArg(), sqlmock.AnyArg(),
			digest,
			sqlmock.AnyArg(), int64(0), int64(0), int64(0),
		).
		WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectCommit()

	res, err := store.PersistRun(context.Background(), RunInput{
		OrgID:             org,
		RequestID:         "req-1",
		TraceID:           "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		DeployImageDigest: "  " + digest + "  ",
	})
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	if res.RunID == uuid.Nil {
		t.Fatal("empty run id")
	}
	if res.AggregateID != "req-1" {
		t.Fatalf("aggregate=%q want request_id", res.AggregateID)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

func TestUnit_PersistRun_WithChildren(t *testing.T) {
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
	mem := uuid.New()
	rank := 1
	sim := 0.9
	mock.ExpectBegin()
	mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectExec(`SELECT set_config`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(`SELECT r\.id, r\.request_id`).WithArgs(org, "req-2").WillReturnError(sql.ErrNoRows)
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_runs`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_spans`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_assembly_metrics`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_score_candidates`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_directive_snapshots`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_tool_audits`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.session_events`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectExec(`INSERT INTO ibex_core.evidence_outbox`).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectCommit()

	sessionID := uuid.New()
	_, err = store.PersistRun(context.Background(), RunInput{
		OrgID: org, RequestID: "req-2", TraceID: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		RootSpanID: "1111111111111111", MetricsSpanID: "2222222222222222",
		Spans:   []SpanInput{{SpanID: "1111111111111111", OperationKind: "proxy.chat"}},
		Metrics: &AssemblyMetrics{TotalMs: 5},
		Candidates: []ScoreCandidate{
			{MemoryID: mem, RetrievalRank: 1, FinalRank: &rank, Similarity: &sim, Exclusion: "included"},
		},
		Directive: &DirectiveSnapshot{ContentHash: "h"},
		Tools:     []ToolAudit{{ToolName: "search"}},
		SessionEvents: []SessionEventInput{
			{SessionID: sessionID, SequenceNumber: 1, EventType: "evidence_assembly"},
		},
	})
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
}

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

func newReplayRows(runID uuid.UUID, requestID string, row replayRunRow, outboxID uuid.UUID) *sqlmock.Rows {
	return sqlmock.NewRows([]string{
		"id", "request_id", "agent_id", "session_id", "trace_id", "status",
		"error_code", "completeness", "model_id", "input_tokens", "output_tokens",
		"total_tokens", "capture_mode", "sample_decision", "outbox_ids",
	}).AddRow(
		runID, requestID, row.agentID, row.sessionID, row.traceID, row.status,
		row.errorCode, row.completeness, row.modelID, row.inputTokens, row.outputTokens,
		row.totalTokens, row.captureMode, row.sampleDecision, "{"+outboxID.String()+"}",
	)
}

func TestUnit_PersistRun_ReplaysExistingDurableRun(t *testing.T) {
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
	mock.ExpectBegin()
	mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
	mock.ExpectExec(`SELECT set_config`).WithArgs(org.String()).WillReturnResult(sqlmock.NewResult(0, 1))
	mock.ExpectQuery(`SELECT r\.id, r\.request_id`).WithArgs(org, "req-replay").
		WillReturnRows(newReplayRows(runID, "req-replay",
			defaultReplayRunRow("cccccccccccccccccccccccccccccccc"), outboxID))
	mock.ExpectCommit()

	result, err := store.PersistRun(context.Background(), RunInput{
		OrgID: org, RequestID: "req-replay", TraceID: "cccccccccccccccccccccccccccccccc",
	})
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	want := PersistResult{RunID: runID, OutboxIDs: []uuid.UUID{outboxID}, AggregateID: "req-replay", Replayed: true}
	if !reflect.DeepEqual(result, want) {
		t.Fatalf("replay result=%+v want %+v", result, want)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatal(err)
	}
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
				WillReturnRows(newReplayRows(runID, "req-replay", row, outboxID))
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

func TestUnit_PersistRun_TxnSetupFails(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name  string
		setup func(sqlmock.Sqlmock)
	}{
		{
			name: "begin",
			setup: func(mock sqlmock.Sqlmock) {
				mock.ExpectBegin().WillReturnError(context.DeadlineExceeded)
			},
		},
		{
			name: "tenant role",
			setup: func(mock sqlmock.Sqlmock) {
				mock.ExpectBegin()
				mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnError(context.Canceled)
				mock.ExpectRollback()
			},
		},
		{
			name: "rls",
			setup: func(mock sqlmock.Sqlmock) {
				mock.ExpectBegin()
				mock.ExpectExec(`SET LOCAL ROLE ibex_app`).WillReturnResult(sqlmock.NewResult(0, 0))
				mock.ExpectExec(`SELECT set_config`).WillReturnError(context.Canceled)
				mock.ExpectRollback()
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
			tc.setup(mock)
			_, err = store.PersistRun(context.Background(), RunInput{
				OrgID: uuid.New(), RequestID: "r", TraceID: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			})
			if err == nil {
				t.Fatal("expected txn setup error")
			}
			if err := mock.ExpectationsWereMet(); err != nil {
				t.Fatal(err)
			}
		})
	}
}

func TestUnit_DeployImageDigestOrNull(t *testing.T) {
	t.Parallel()
	valid := "sha256:deadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
	cases := []struct {
		name string
		in   string
		want any
	}{
		{name: "empty", in: "", want: nil},
		{name: "whitespace", in: "   ", want: nil},
		{name: "trimmed_valid", in: "  " + valid + "  ", want: valid},
		{name: "latest_tag", in: "latest", want: nil},
		{name: "short_hex", in: "sha256:deadbeef", want: nil},
		{name: "uppercase_hex", in: "sha256:DEADBEEFdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef", want: nil},
		{name: "wrong_algo", in: "sha512:" + strings.Repeat("a", 64), want: nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			got := deployImageDigestOrNull(tc.in)
			if got != tc.want {
				t.Fatalf("deployImageDigestOrNull(%q)=%v want %v", tc.in, got, tc.want)
			}
		})
	}
}
