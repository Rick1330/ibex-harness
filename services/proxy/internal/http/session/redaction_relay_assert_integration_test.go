//go:build integration

package session

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	sessionevidence "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session/evidence"
	"github.com/google/uuid"
)

var e2eEnvelopeFields = map[string]struct{}{
	"redaction_class":         {},
	"tombstone_fence":         {},
	"redaction_proof_version": {},
	"resource_type":           {},
	"resource_id":             {},
	"resource_version":        {},
	"source":                  {},
}

var e2eEventFields = map[string]map[string]struct{}{
	evidenceoutbox.EventTypeRunCommitted: fieldSetE2E(
		"run_id", "request_id", "trace_id", "root_span_id", "checkpoint_id",
		"schema_version", "completeness", "model_id", "token_usage",
	),
	evidenceoutbox.EventTypeSpanCommitted: fieldSetE2E(
		"run_id", "trace_id", "span_id", "parent_span_id", "operation_kind",
		"request_id", "schema_version",
	),
	evidenceoutbox.EventTypeAssemblyMetrics: fieldSetE2E(
		"run_id", "request_id", "trace_id", "metrics",
	),
	evidenceoutbox.EventTypeScoreCandidates: fieldSetE2E(
		"run_id", "request_id", "trace_id", "count",
	),
	evidenceoutbox.EventTypeDirectiveSnap: fieldSetE2E(
		"run_id", "request_id", "trace_id", "directive_version_id", "content_hash",
	),
	evidenceoutbox.EventTypeToolAudit: fieldSetE2E(
		"run_id", "request_id", "trace_id", "tool_name", "idempotency_key",
	),
	evidenceoutbox.EventTypeSessionEvent: fieldSetE2E(
		"session_id", "sequence_number", "event_type", "request_id", "trace_id", "archived_to",
	),
}

func fieldSetE2E(names ...string) map[string]struct{} {
	set := make(map[string]struct{}, len(names))
	for _, name := range names {
		set[name] = struct{}{}
	}
	return set
}

func assertOutboxRowsPresentAndMatchE2E(t *testing.T, rows []e2eOutboxRow, persisted evidenceoutbox.PersistResult) {
	t.Helper()
	if len(rows) == 0 {
		t.Fatal("expected persisted outbox rows")
	}
	assertOutboxRowsMatchPersistedE2E(t, rows, persisted)
}

func assertOutboxRowsMatchPersistedE2E(t *testing.T, rows []e2eOutboxRow, persisted evidenceoutbox.PersistResult) {
	t.Helper()
	if len(rows) != len(persisted.OutboxIDs) {
		t.Fatalf("outbox rows=%d persisted ids=%d", len(rows), len(persisted.OutboxIDs))
	}
	byID := make(map[uuid.UUID]struct{}, len(rows))
	for _, row := range rows {
		byID[row.ID] = struct{}{}
	}
	for _, id := range persisted.OutboxIDs {
		assertPersistedOutboxIDE2E(t, byID, id)
	}
}

func assertPersistedOutboxIDE2E(t *testing.T, byID map[uuid.UUID]struct{}, id uuid.UUID) {
	t.Helper()
	if _, ok := byID[id]; !ok {
		t.Fatalf("persisted outbox id %s not found in loaded rows", id)
	}
}

func assertPayloadRedactionClassE2E(t *testing.T, payload string, want evidenceoutbox.RedactionClass) map[string]json.RawMessage {
	t.Helper()
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(payload), &fields); err != nil {
		t.Fatalf("parse outbox payload: %v", err)
	}
	var got string
	raw, ok := fields["redaction_class"]
	if !ok {
		t.Fatalf("outbox payload missing redaction_class: %s", payload)
	}
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("parse redaction_class: %v", err)
	}
	if got != string(want) {
		t.Fatalf("redaction_class=%q want %q payload=%s", got, want, payload)
	}
	return fields
}

func assertNoMarkerInRowsE2E(t *testing.T, rows []e2eOutboxRow, marker string) {
	t.Helper()
	for _, row := range rows {
		assertRowHasNoMarkerE2E(t, row, marker)
	}
}

func assertRowHasNoMarkerE2E(t *testing.T, row e2eOutboxRow, marker string) {
	t.Helper()
	if strings.Contains(row.Payload, marker) {
		t.Fatalf("marker %q leaked into outbox row %s(%s): %s",
			marker, row.ID, row.EventType, row.Payload)
	}
}

func assertJSONStringFieldE2E(t *testing.T, fields map[string]json.RawMessage, key, want string) {
	t.Helper()
	raw, ok := fields[key]
	if !ok {
		t.Fatalf("payload missing field %q", key)
	}
	var got string
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatalf("parse field %q: %v", key, err)
	}
	if got != want {
		t.Fatalf("field %q=%q want %q", key, got, want)
	}
}

type projectedEnvelopeExpectationE2E struct {
	sessionID uuid.UUID
	requestID string
}

func assertProjectedPayloadAllowlistedE2E(t *testing.T, row e2eProjectedRow, exp projectedEnvelopeExpectationE2E) {
	t.Helper()
	eventFields := eventFieldsForProjectedRowE2E(t, row.EventType)
	fields := parseProjectedPayloadFieldsE2E(t, row)
	assertAllFieldsAllowlistedE2E(t, row, fields, eventFields)
	assertEnvelopeFieldsPresentE2E(t, row, fields)
	assertProjectedEnvelopeValuesE2E(t, row, fields, exp)
}

func eventFieldsForProjectedRowE2E(t *testing.T, eventType string) map[string]struct{} {
	t.Helper()
	eventFields, ok := e2eEventFields[eventType]
	if !ok {
		t.Fatalf("unexpected projected event_type %q", eventType)
	}
	return eventFields
}

func parseProjectedPayloadFieldsE2E(t *testing.T, row e2eProjectedRow) map[string]json.RawMessage {
	t.Helper()
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(row.Payload), &fields); err != nil {
		t.Fatalf("parse projected payload (%s): %v", row.EventType, err)
	}
	return fields
}

func assertAllFieldsAllowlistedE2E(t *testing.T, row e2eProjectedRow, fields map[string]json.RawMessage, eventFields map[string]struct{}) {
	t.Helper()
	for key := range fields {
		assertFieldAllowlistedE2E(t, row, key, eventFields)
	}
}

func assertFieldAllowlistedE2E(t *testing.T, row e2eProjectedRow, key string, eventFields map[string]struct{}) {
	t.Helper()
	if !isAllowedProjectedFieldE2E(key, eventFields) {
		t.Fatalf("projected %s payload has non-allowlisted field %q: %s", row.EventType, key, row.Payload)
	}
}

func isAllowedProjectedFieldE2E(key string, eventFields map[string]struct{}) bool {
	if _, envelope := e2eEnvelopeFields[key]; envelope {
		return true
	}
	_, allowed := eventFields[key]
	return allowed
}

func assertEnvelopeFieldsPresentE2E(t *testing.T, row e2eProjectedRow, fields map[string]json.RawMessage) {
	t.Helper()
	for key := range e2eEnvelopeFields {
		assertEnvelopeFieldPresentE2E(t, row, fields, key)
	}
}

func assertEnvelopeFieldPresentE2E(t *testing.T, row e2eProjectedRow, fields map[string]json.RawMessage, key string) {
	t.Helper()
	if _, present := fields[key]; !present {
		t.Fatalf("projected %s payload missing envelope field %q: %s", row.EventType, key, row.Payload)
	}
}

func assertProjectedEnvelopeValuesE2E(t *testing.T, row e2eProjectedRow, fields map[string]json.RawMessage, exp projectedEnvelopeExpectationE2E) {
	t.Helper()
	assertPayloadRedactionClassE2E(t, row.Payload, evidenceoutbox.RedactionClassMetadata)
	assertJSONStringFieldE2E(t, fields, "source", "proxy.session.evidence")
	assertJSONStringFieldE2E(t, fields, "redaction_proof_version", sessionevidence.RedactionProofVersion)
	assertJSONStringFieldE2E(t, fields, "resource_type", "session")
	assertJSONStringFieldE2E(t, fields, "resource_id", exp.sessionID.String())
	assertProjectedTombstoneFenceE2E(t, fields, exp.sessionID)
	assertRunCommittedRequestIDE2E(t, row, fields, exp.requestID)
}

func assertProjectedTombstoneFenceE2E(t *testing.T, fields map[string]json.RawMessage, sessionID uuid.UUID) {
	t.Helper()
	var fence evidenceoutbox.TombstoneFence
	if err := json.Unmarshal(fields["tombstone_fence"], &fence); err != nil {
		t.Fatalf("parse projected tombstone_fence: %v", err)
	}
	if !projectedFenceMatchesE2E(fence, sessionID) {
		t.Fatalf("projected tombstone_fence=%+v", fence)
	}
}

func projectedFenceMatchesE2E(fence evidenceoutbox.TombstoneFence, sessionID uuid.UUID) bool {
	if fence.ResourceType != "session" {
		return false
	}
	if fence.ResourceID != sessionID.String() {
		return false
	}
	return fence.ResourceVersion == 1
}

func assertRunCommittedRequestIDE2E(t *testing.T, row e2eProjectedRow, fields map[string]json.RawMessage, requestID string) {
	t.Helper()
	if row.EventType == evidenceoutbox.EventTypeRunCommitted {
		assertJSONStringFieldE2E(t, fields, "request_id", requestID)
	}
}

func assertProducerProofExistsE2E(t *testing.T, proof *evidenceoutbox.ProducerMetadata, wantClass evidenceoutbox.RedactionClass) {
	t.Helper()
	if proof == nil {
		t.Fatalf("producer proof=%+v", proof)
	}
	if proof.RedactionProofVersion != sessionevidence.RedactionProofVersion {
		t.Fatalf("producer proof=%+v", proof)
	}
	if proof.RedactionClass != wantClass {
		t.Fatalf("producer proof=%+v", proof)
	}
}

func assertMetadataProducerProofE2E(t *testing.T, proof *evidenceoutbox.ProducerMetadata) {
	t.Helper()
	assertProducerProofExistsE2E(t, proof, evidenceoutbox.RedactionClassMetadata)
	if proof.Source != "proxy.session.evidence" {
		t.Fatalf("producer proof=%+v", proof)
	}
}

type poisonedRowCheckE2E struct {
	rowLabel          string
	wantErrorContains string
	errorDescription  string
}

func assertPoisonedRowsE2E(t *testing.T, rows, expected []e2eOutboxRow, check poisonedRowCheckE2E) {
	t.Helper()
	assertSameOutboxRowIDsE2E(t, rows, expected)
	for _, row := range rows {
		assertPoisonedRowE2E(t, row, check)
	}
}

func assertSameOutboxRowIDsE2E(t *testing.T, rows, expected []e2eOutboxRow) {
	t.Helper()
	if len(expected) == 0 {
		t.Fatal("expected at least one outbox row id")
	}
	if len(rows) != len(expected) {
		t.Fatalf("reloaded outbox rows=%d want %d", len(rows), len(expected))
	}
	gotIDs := make(map[uuid.UUID]struct{}, len(rows))
	for _, row := range rows {
		gotIDs[row.ID] = struct{}{}
	}
	for _, want := range expected {
		if _, ok := gotIDs[want.ID]; !ok {
			t.Fatalf("reloaded outbox rows missing expected id %s", want.ID)
		}
	}
}

func assertPoisonedRowE2E(t *testing.T, row e2eOutboxRow, check poisonedRowCheckE2E) {
	t.Helper()
	if row.Status != evidenceoutbox.StatusPoison {
		t.Fatalf("%s row %s status=%q want poison (err=%q)", check.rowLabel, row.ID, row.Status, row.LastError)
	}
	if !strings.Contains(row.LastError, check.wantErrorContains) {
		t.Fatalf("%s row %s last_error=%q want %s", check.rowLabel, row.ID, row.LastError, check.errorDescription)
	}
}

type rawPayloadCheckE2E struct {
	class            evidenceoutbox.RedactionClass
	marker           string
	forbiddenField   string
	forbiddenMessage string
}

func assertRawClassPayloadE2E(t *testing.T, row e2eOutboxRow, check rawPayloadCheckE2E) {
	t.Helper()
	fields := assertPayloadRedactionClassE2E(t, row.Payload, check.class)
	assertJSONStringFieldE2E(t, fields, "model_id", check.marker)
	if _, present := fields[check.forbiddenField]; present {
		t.Fatalf("%s: %s", check.forbiddenMessage, row.Payload)
	}
}
