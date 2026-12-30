package evidenceoutbox

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/Rick1330/ibex-harness/packages/canonicaljson"
	"github.com/Rick1330/ibex-harness/packages/pgtenant"
	"github.com/google/uuid"
	"github.com/lib/pq"
)

// Store persists evidence rows and outbox records in a single Postgres transaction.
type Store struct {
	db *sql.DB
}

// NewStore constructs a Store. db must be non-nil.
func NewStore(db *sql.DB) (*Store, error) {
	if db == nil {
		return nil, fmt.Errorf("evidenceoutbox: db is required")
	}
	return &Store{db: db}, nil
}

// PersistRun writes the evidence graph + outbox rows atomically under org RLS.
func (s *Store) PersistRun(ctx context.Context, in RunInput) (PersistResult, error) {
	if err := validateRunInput(in); err != nil {
		return PersistResult{}, err
	}
	in.RedactionClass = resolveRedactionClass(in.RedactionClass, in.Producer)
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return PersistResult{}, fmt.Errorf("evidenceoutbox: begin: %w", err)
	}
	//nolint:errcheck // rollback after commit is a no-op
	defer func() { _ = tx.Rollback() }()

	result, err := persistRunTx(ctx, tx, in)
	if err != nil {
		return PersistResult{}, err
	}

	if err := tx.Commit(); err != nil {
		return PersistResult{}, fmt.Errorf("evidenceoutbox: commit: %w", err)
	}
	return result, nil
}

func persistRunTx(ctx context.Context, tx *sql.Tx, in RunInput) (PersistResult, error) {
	if err := setOrgRLS(ctx, tx, in.OrgID); err != nil {
		return PersistResult{}, err
	}
	if result, found, err := findExistingRun(ctx, tx, in); err != nil {
		return PersistResult{}, err
	} else if found {
		return result, nil
	}

	runID, err := insertRun(ctx, tx, in)
	if err != nil {
		return PersistResult{}, err
	}
	w := &runWriter{tx: tx, runID: runID, in: in}
	outboxIDs, err := w.persistAll(ctx)
	if err != nil {
		return PersistResult{}, err
	}
	return PersistResult{RunID: runID, OutboxIDs: outboxIDs, AggregateID: in.RequestID}, nil
}

// runWriter sequences child inserts + outbox rows for one PersistRun transaction.
type runWriter struct {
	tx       *sql.Tx
	runID    uuid.UUID
	in       RunInput
	seq      int64
	outboxID []uuid.UUID
}

func (w *runWriter) persistAll(ctx context.Context) ([]uuid.UUID, error) {
	if err := w.enqueue(ctx, EventTypeRunCommitted, map[string]any{
		"run_id":         w.runID.String(),
		"request_id":     w.in.RequestID,
		"trace_id":       w.in.TraceID,
		"root_span_id":   w.in.RootSpanID,
		"checkpoint_id":  uuidPtrString(w.in.CheckpointID),
		"schema_version": SchemaVersion,
		"completeness":   defaultCompleteness(w.in.Completeness),
		"model_id":       w.in.ModelID,
		"token_usage":    w.in.TokenUsage,
	}); err != nil {
		return nil, err
	}
	if err := w.writeSpans(ctx); err != nil {
		return nil, err
	}
	if err := w.writeMetrics(ctx); err != nil {
		return nil, err
	}
	if err := w.writeCandidates(ctx); err != nil {
		return nil, err
	}
	if err := w.writeDirective(ctx); err != nil {
		return nil, err
	}
	if err := w.writeTools(ctx); err != nil {
		return nil, err
	}
	if err := w.writeSessionEvents(ctx); err != nil {
		return nil, err
	}
	return w.outboxID, nil
}

func (w *runWriter) enqueue(ctx context.Context, eventType string, payload any) error {
	w.seq++
	id, err := enqueueOutbox(ctx, w.tx, outboxWrite{
		OrgID:          w.in.OrgID,
		AggregateID:    w.in.RequestID,
		Seq:            w.seq,
		EventType:      eventType,
		RedactionClass: w.in.RedactionClass,
		TombstoneFence: w.in.TombstoneFence,
		Producer:       w.in.Producer,
		Payload:        payload,
	})
	if err != nil {
		return err
	}
	w.outboxID = append(w.outboxID, id)
	return nil
}

func (w *runWriter) writeSpans(ctx context.Context) error {
	for _, sp := range w.in.Spans {
		if err := insertSpan(ctx, w, sp); err != nil {
			return err
		}
		if err := w.enqueue(ctx, EventTypeSpanCommitted, map[string]any{
			"run_id":         w.runID.String(),
			"trace_id":       w.in.TraceID,
			"span_id":        sp.SpanID,
			"parent_span_id": sp.ParentSpanID,
			"operation_kind": sp.OperationKind,
			"request_id":     w.in.RequestID,
			"schema_version": SchemaVersion,
		}); err != nil {
			return err
		}
	}
	return nil
}

func (w *runWriter) writeMetrics(ctx context.Context) error {
	if w.in.Metrics == nil {
		return nil
	}
	if err := insertMetrics(ctx, w, *w.in.Metrics); err != nil {
		return err
	}
	return w.enqueue(ctx, EventTypeAssemblyMetrics, map[string]any{
		"run_id":     w.runID.String(),
		"request_id": w.in.RequestID,
		"trace_id":   w.in.TraceID,
		"metrics":    w.in.Metrics,
	})
}

func (w *runWriter) writeCandidates(ctx context.Context) error {
	if len(w.in.Candidates) == 0 {
		return nil
	}
	if err := insertCandidates(ctx, w, w.in.Candidates); err != nil {
		return err
	}
	return w.enqueue(ctx, EventTypeScoreCandidates, map[string]any{
		"run_id":     w.runID.String(),
		"request_id": w.in.RequestID,
		"trace_id":   w.in.TraceID,
		"count":      len(w.in.Candidates),
	})
}

func (w *runWriter) writeDirective(ctx context.Context) error {
	if w.in.Directive == nil {
		return nil
	}
	if err := insertDirective(ctx, w, *w.in.Directive); err != nil {
		return err
	}
	return w.enqueue(ctx, EventTypeDirectiveSnap, map[string]any{
		"run_id":               w.runID.String(),
		"request_id":           w.in.RequestID,
		"trace_id":             w.in.TraceID,
		"directive_version_id": uuidPtrString(w.in.Directive.DirectiveVersionID),
		"content_hash":         w.in.Directive.ContentHash,
	})
}

func (w *runWriter) writeTools(ctx context.Context) error {
	for _, tool := range w.in.Tools {
		if err := insertTool(ctx, w, tool); err != nil {
			return err
		}
		if err := w.enqueue(ctx, EventTypeToolAudit, map[string]any{
			"run_id":          w.runID.String(),
			"request_id":      w.in.RequestID,
			"trace_id":        w.in.TraceID,
			"tool_name":       tool.ToolName,
			"idempotency_key": tool.IdempotencyKey,
		}); err != nil {
			return err
		}
	}
	return nil
}

func (w *runWriter) writeSessionEvents(ctx context.Context) error {
	for _, se := range w.in.SessionEvents {
		if err := insertSessionEvent(ctx, w, se); err != nil {
			return err
		}
		if err := w.enqueue(ctx, EventTypeSessionEvent, map[string]any{
			"session_id":      se.SessionID.String(),
			"sequence_number": se.SequenceNumber,
			"event_type":      se.EventType,
			"request_id":      w.in.RequestID,
			"trace_id":        w.in.TraceID,
			"archived_to":     se.ArchivedTo,
		}); err != nil {
			return err
		}
	}
	return nil
}

// setOrgRLS pins the tenant role and org selector for this transaction. The
// pin itself lives in pgtenant so there is one implementation; this keeps the
// package's own error prefix.
func setOrgRLS(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
	if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
		return fmt.Errorf("evidenceoutbox: set org rls: %w", err)
	}
	return nil
}

// ErrReplayMismatch means a request_id already has durable evidence whose
// content binding differs from the current call, so replaying it would serve
// stale evidence. Callers must fail closed.
var ErrReplayMismatch = errors.New("evidenceoutbox: replay mismatch")

// runReplayBinding is the deterministic subset of evidence_runs compared on
// replay. Timestamps are excluded because legitimate retries may differ.
type runReplayBinding struct {
	agentID        string
	sessionID      string
	traceID        string
	status         string
	errorCode      string
	completeness   string
	modelID        string
	inputTokens    int64
	outputTokens   int64
	totalTokens    int64
	captureMode    string
	sampleDecision string
}

type existingRunRow struct {
	runID                                    uuid.UUID
	requestID                                string
	agentRaw, sessionRaw, errorRaw, modelRaw sql.NullString
	traceID, status, completeness            string
	captureMode, sampleDecision              string
	inputTokens, outputTokens, totalTokens   int64
	outboxIDs                                []string
}

func (r existingRunRow) binding() runReplayBinding {
	return runReplayBinding{
		agentID:        normalizedNullUUIDString(r.agentRaw),
		sessionID:      normalizedNullUUIDString(r.sessionRaw),
		traceID:        r.traceID,
		status:         r.status,
		errorCode:      r.errorRaw.String,
		completeness:   r.completeness,
		modelID:        r.modelRaw.String,
		inputTokens:    r.inputTokens,
		outputTokens:   r.outputTokens,
		totalTokens:    r.totalTokens,
		captureMode:    r.captureMode,
		sampleDecision: r.sampleDecision,
	}
}

func queryExistingRun(ctx context.Context, tx *sql.Tx, in RunInput) (existingRunRow, error) {
	var row existingRunRow
	err := tx.QueryRowContext(ctx, `
SELECT r.id, r.request_id, r.agent_id::text, r.session_id::text, r.trace_id,
       r.status, r.error_code, r.completeness, r.model_id,
       r.input_tokens, r.output_tokens, r.total_tokens,
       r.capture_mode, r.sample_decision,
       COALESCE(array_agg(o.id ORDER BY o.aggregate_seq)::text[], ARRAY[]::text[])
FROM ibex_core.evidence_runs AS r
LEFT JOIN ibex_core.evidence_outbox AS o
  ON o.org_id = r.org_id AND o.aggregate_id = r.request_id
WHERE r.org_id = $1 AND r.request_id = $2
GROUP BY r.id, r.request_id`, in.OrgID, in.RequestID).
		Scan(&row.runID, &row.requestID, &row.agentRaw, &row.sessionRaw, &row.traceID,
			&row.status, &row.errorRaw, &row.completeness, &row.modelRaw,
			&row.inputTokens, &row.outputTokens, &row.totalTokens,
			&row.captureMode, &row.sampleDecision, pq.Array(&row.outboxIDs))
	return row, err
}

func findExistingRun(ctx context.Context, tx *sql.Tx, in RunInput) (PersistResult, bool, error) {
	row, err := queryExistingRun(ctx, tx, in)
	if errors.Is(err, sql.ErrNoRows) {
		return PersistResult{}, false, nil
	}
	if err != nil {
		return PersistResult{}, false, fmt.Errorf("evidenceoutbox: find existing run: %w", err)
	}
	if row.binding() != expectedReplayBinding(in) {
		return PersistResult{}, false, fmt.Errorf("%w for request %q", ErrReplayMismatch, in.RequestID)
	}
	ids, err := parseOutboxIDs(row.outboxIDs)
	if err != nil {
		return PersistResult{}, false, err
	}
	return PersistResult{RunID: row.runID, OutboxIDs: ids, AggregateID: row.requestID, Replayed: true}, true, nil
}

func parseOutboxIDs(rawIDs []string) ([]uuid.UUID, error) {
	ids := make([]uuid.UUID, 0, len(rawIDs))
	for _, rawID := range rawIDs {
		id, err := uuid.Parse(rawID)
		if err != nil {
			return nil, fmt.Errorf("evidenceoutbox: parse existing outbox id: %w", err)
		}
		ids = append(ids, id)
	}
	return ids, nil
}

func expectedReplayBinding(in RunInput) runReplayBinding {
	inputTokens, outputTokens, totalTokens := tokenUsageValues(in.TokenUsage)
	return runReplayBinding{
		agentID:        normalizedUUIDPtr(in.AgentID),
		sessionID:      normalizedUUIDPtr(in.SessionID),
		traceID:        in.TraceID,
		status:         defaultString(in.Status, "ok"),
		errorCode:      in.ErrorCode,
		completeness:   defaultCompleteness(in.Completeness),
		modelID:        in.ModelID,
		inputTokens:    inputTokens,
		outputTokens:   outputTokens,
		totalTokens:    totalTokens,
		captureMode:    defaultString(in.CaptureMode, "metadata"),
		sampleDecision: defaultString(in.SampleDecision, "sampled"),
	}
}

func normalizedUUIDPtr(id *uuid.UUID) string {
	if id == nil || *id == uuid.Nil {
		return ""
	}
	return id.String()
}

func normalizedNullUUIDString(value sql.NullString) string {
	if !value.Valid || value.String == uuid.Nil.String() {
		return ""
	}
	return value.String
}

func defaultString(value, fallback string) string {
	if value == "" {
		return fallback
	}
	return value
}

func marshalJSONObject(v any) ([]byte, error) {
	if v == nil {
		return []byte("{}"), nil
	}
	raw, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	if len(raw) == 0 || string(raw) == "null" {
		return []byte("{}"), nil
	}
	return raw, nil
}

// completenessValues matches ibex_core.evidence_runs.completeness CHECK.
var completenessValues = map[string]struct{}{
	"complete": {}, "partial": {}, "sampled": {}, "late": {},
	"redacted": {}, "expired": {}, "deleted": {}, "simulated": {},
}

func validateRunInput(in RunInput) error {
	if err := validateRunMetadata(in); err != nil {
		return err
	}
	if err := validateRunProducer(in); err != nil {
		return err
	}
	if in.TombstoneFence != nil {
		if err := validateTombstoneFence(in.TombstoneFence); err != nil {
			return err
		}
	}
	if err := validateRunIdentity(in); err != nil {
		return err
	}
	if err := validateRunTraceFields(in); err != nil {
		return err
	}
	if err := validateRunSpans(in.Spans); err != nil {
		return err
	}
	return validateRunToolSpanIDs(in.Tools)
}

func validateRunMetadata(in RunInput) error {
	if in.ModelID != "" && !validModelIdentifier(in.ModelID) {
		return fmt.Errorf("evidenceoutbox: invalid model identifier")
	}
	if in.TokenUsage != nil {
		usage := in.TokenUsage
		if usage.InputTokens < 0 || usage.OutputTokens < 0 || usage.TotalTokens < 0 ||
			usage.InputTokens > 1_000_000_000_000 || usage.OutputTokens > 1_000_000_000_000 ||
			usage.TotalTokens > 1_000_000_000_000 || usage.TotalTokens < usage.InputTokens+usage.OutputTokens {
			return fmt.Errorf("evidenceoutbox: invalid token usage metadata")
		}
	}
	return nil
}

func validModelIdentifier(value string) bool {
	if len(value) == 0 || len(value) > 128 {
		return false
	}
	for _, char := range value {
		switch {
		case char >= 'A' && char <= 'Z':
		case char >= 'a' && char <= 'z':
		case char >= '0' && char <= '9':
		case strings.ContainsRune("._:+/-", char):
		default:
			return false
		}
	}
	return true
}

func validateRunProducer(in RunInput) error {
	if in.Producer == nil {
		if in.RedactionClass == RedactionClassMetadata {
			return fmt.Errorf("evidenceoutbox: metadata redaction class requires producer metadata")
		}
		return nil
	}
	if err := validateProducerMetadata(in.Producer); err != nil {
		return err
	}
	if err := validateProducerRedactionClass(in); err != nil {
		return err
	}
	return validateProducerFence(in.TombstoneFence, in.Producer)
}

func resolveRedactionClass(class RedactionClass, producer *ProducerMetadata) RedactionClass {
	if class == "" && producer != nil {
		return producer.RedactionClass
	}
	return class
}

func validateProducerRedactionClass(in RunInput) error {
	if in.RedactionClass == "" {
		return nil
	}
	if in.RedactionClass == in.Producer.RedactionClass {
		return nil
	}
	return fmt.Errorf("evidenceoutbox: producer redaction class does not match run")
}

func validateProducerFence(fence *TombstoneFence, producer *ProducerMetadata) error {
	if fence == nil {
		return nil
	}
	if fence.ResourceType != producer.ResourceType {
		return fmt.Errorf("evidenceoutbox: producer fence does not match run")
	}
	if fence.ResourceID != producer.ResourceID {
		return fmt.Errorf("evidenceoutbox: producer fence does not match run")
	}
	if fence.ResourceVersion != producer.ResourceVersion {
		return fmt.Errorf("evidenceoutbox: producer fence does not match run")
	}
	return nil
}

func validateRunIdentity(in RunInput) error {
	if in.OrgID == uuid.Nil {
		return fmt.Errorf("evidenceoutbox: org_id is required")
	}
	if in.RequestID == "" {
		return fmt.Errorf("evidenceoutbox: request_id is required")
	}
	if in.Completeness == "" {
		return nil
	}
	if _, ok := completenessValues[in.Completeness]; ok {
		return nil
	}
	return fmt.Errorf("evidenceoutbox: completeness %q is not supported", in.Completeness)
}

func validateRunTraceFields(in RunInput) error {
	if err := requireW3CTraceID(in.TraceID); err != nil {
		return err
	}
	if err := optionalW3CSpanID("root_span_id", in.RootSpanID); err != nil {
		return err
	}
	return optionalW3CSpanID("metrics_span_id", in.MetricsSpanID)
}

func validateRunSpans(spans []SpanInput) error {
	for i, sp := range spans {
		if err := requireW3CSpanID(fmt.Sprintf("spans[%d].span_id", i), sp.SpanID); err != nil {
			return err
		}
		label := fmt.Sprintf("spans[%d].parent_span_id", i)
		if err := optionalW3CSpanID(label, sp.ParentSpanID); err != nil {
			return err
		}
	}
	return nil
}

func validateRunToolSpanIDs(tools []ToolAudit) error {
	for i, tool := range tools {
		if err := optionalW3CSpanID(fmt.Sprintf("tools[%d].span_id", i), tool.SpanID); err != nil {
			return err
		}
	}
	return nil
}

func requireW3CTraceID(id string) error {
	if id == "" {
		return fmt.Errorf("evidenceoutbox: trace_id is required")
	}
	if !isW3CHex(id, 32) || isAllZeroHex(id) {
		return fmt.Errorf("evidenceoutbox: trace_id %q is not a valid W3C trace id", id)
	}
	return nil
}

func requireW3CSpanID(label, id string) error {
	if id == "" {
		return fmt.Errorf("evidenceoutbox: %s is required", label)
	}
	if !isW3CHex(id, 16) || isAllZeroHex(id) {
		return fmt.Errorf("evidenceoutbox: %s %q is not a valid W3C span id", label, id)
	}
	return nil
}

func optionalW3CSpanID(label, id string) error {
	if id == "" {
		return nil
	}
	if !isW3CHex(id, 16) || isAllZeroHex(id) {
		return fmt.Errorf("evidenceoutbox: %s %q is not a valid W3C span id", label, id)
	}
	return nil
}

func isW3CHex(s string, length int) bool {
	if len(s) != length {
		return false
	}
	for i := 0; i < len(s); i++ {
		if !isHexDigit(s[i]) {
			return false
		}
	}
	return true
}

func isHexDigit(c byte) bool {
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
}

func isAllZeroHex(s string) bool {
	for i := 0; i < len(s); i++ {
		if s[i] != '0' {
			return false
		}
	}
	return len(s) > 0
}

func defaultCompleteness(v string) string {
	if v == "" {
		return "partial"
	}
	return v
}

func uuidPtrString(id *uuid.UUID) string {
	if id == nil {
		return ""
	}
	return id.String()
}

type outboxWrite struct {
	OrgID          uuid.UUID
	AggregateID    string
	Seq            int64
	EventType      string
	RedactionClass RedactionClass
	TombstoneFence *TombstoneFence
	Producer       *ProducerMetadata
	Payload        any
}

func enqueueOutbox(ctx context.Context, tx *sql.Tx, w outboxWrite) (uuid.UUID, error) {
	raw, err := marshalOutboxPayload(w.Payload, w.RedactionClass, w.TombstoneFence, w.Producer)
	if err != nil {
		return uuid.Nil, fmt.Errorf("evidenceoutbox: marshal payload: %w", err)
	}
	eventID := uuid.New()
	rowID := uuid.New()
	// Evidence digests use RFC 8785 JCS (jcs/v1). The payload remains
	// PostgreSQL jsonb for storage/query semantics; relay validation applies
	// the same JCS transform after reading it back.
	_, digest, err := canonicaljson.Digest(raw)
	if err != nil {
		return uuid.Nil, fmt.Errorf("evidenceoutbox: canonicalize payload: %w", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- the statement is a literal with $1-$11 placeholders; raw is a payload built by fmt.Sprintf in addProducerMetadata and passed as the $8::jsonb bound argument, never concatenated into the SQL text.
	_, err = tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_outbox (
	id, org_id, event_id, aggregate_id, aggregate_seq, schema_version,
	event_type, payload, payload_digest, payload_digest_scheme, delivery_status, attempts, available_at
) VALUES (
	$1, $2, $3, $4, $5, $6,
	$7, $8::jsonb, $9, $10, $11, 0, NOW()
)`, rowID, w.OrgID, eventID, w.AggregateID, w.Seq, SchemaVersion,
		w.EventType, raw, digest, PayloadDigestSchemeJCSV1, StatusPending)
	if err != nil {
		return uuid.Nil, fmt.Errorf("evidenceoutbox: enqueue %s: %w", w.EventType, err)
	}
	return rowID, nil
}

func insertRun(ctx context.Context, tx *sql.Tx, in RunInput) (uuid.UUID, error) {
	id := uuid.New()
	started := in.StartedAt
	if started.IsZero() {
		started = time.Now().UTC()
	}
	var ended any
	if !in.EndedAt.IsZero() {
		ended = in.EndedAt.UTC()
	}
	capture := defaultString(in.CaptureMode, "metadata")
	sample := defaultString(in.SampleDecision, "sampled")
	status := defaultString(in.Status, "ok")
	digest := deployImageDigestOrNull(in.DeployImageDigest)
	inputTokens, outputTokens, totalTokens := tokenUsageValues(in.TokenUsage)
	_, err := tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_runs (
	id, org_id, agent_id, session_id, request_id, trace_id, checkpoint_id, turn_id,
	schema_version, completeness, status, error_code, capture_mode, sample_decision,
	started_at, ended_at, deploy_image_digest, model_id, input_tokens, output_tokens, total_tokens
) VALUES (
	$1, $2, $3, $4, $5, $6, $7, $8,
	$9, $10, $11, $12, $13, $14,
	$15, $16, $17, $18, $19, $20, $21
)`, id, in.OrgID, in.AgentID, in.SessionID, in.RequestID, in.TraceID, in.CheckpointID, in.TurnID,
		SchemaVersion, defaultCompleteness(in.Completeness), status, nullEmpty(in.ErrorCode),
		capture, sample, started.UTC(), ended, digest, nullEmpty(in.ModelID), inputTokens, outputTokens, totalTokens)
	if err != nil {
		return uuid.Nil, fmt.Errorf("evidenceoutbox: insert run: %w", err)
	}
	return id, nil
}

func tokenUsageValues(usage *TokenUsage) (input, output, total int64) {
	if usage == nil {
		return 0, 0, 0
	}
	return usage.InputTokens, usage.OutputTokens, usage.TotalTokens
}

// deployImageDigestOrNull trims whitespace, allows empty (pre-4.P.5), and
// omits non-empty values that are not sha256:<64 lowercase hex>.
func deployImageDigestOrNull(raw string) any {
	s := strings.TrimSpace(raw)
	if s == "" {
		return nil
	}
	const prefix = "sha256:"
	if !strings.HasPrefix(s, prefix) {
		return nil
	}
	hexPart := s[len(prefix):]
	if len(hexPart) != 64 {
		return nil
	}
	for i := 0; i < len(hexPart); i++ {
		c := hexPart[i]
		switch {
		case c >= '0' && c <= '9', c >= 'a' && c <= 'f':
		default:
			return nil
		}
	}
	return s
}

func insertSpan(ctx context.Context, w *runWriter, sp SpanInput) error {
	attrs, err := marshalJSONObject(sp.Attributes)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: marshal span attrs: %w", err)
	}
	started := sp.StartedAt
	if started.IsZero() {
		started = time.Now().UTC()
	}
	var ended any
	if !sp.EndedAt.IsZero() {
		ended = sp.EndedAt.UTC()
	}
	status := sp.Status
	if status == "" {
		status = "ok"
	}
	var parent any
	if sp.ParentSpanID != "" {
		parent = sp.ParentSpanID
	}
	_, err = w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_spans (
	id, org_id, run_id, trace_id, span_id, parent_span_id, request_id,
	session_id, checkpoint_id, operation_kind, status, error_code, attributes,
	started_at, ended_at
) VALUES (
	$1, $2, $3, $4, $5, $6, $7,
	$8, $9, $10, $11, $12, $13::jsonb,
	$14, $15
)`, uuid.New(), w.in.OrgID, w.runID, w.in.TraceID, sp.SpanID, parent, w.in.RequestID,
		w.in.SessionID, w.in.CheckpointID, sp.OperationKind, status, nullEmpty(sp.ErrorCode), attrs,
		started.UTC(), ended)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert span: %w", err)
	}
	return nil
}

func insertMetrics(ctx context.Context, w *runWriter, m AssemblyMetrics) error {
	_, err := w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_assembly_metrics (
	id, org_id, run_id, request_id, trace_id, span_id,
	budget_calculation_ms, directive_load_ms, hot_memory_retrieval_ms, cold_memory_retrieval_ms,
	ranking_ms, packing_ms, formatting_ms, total_ms, candidates_evaluated
) VALUES (
	$1, $2, $3, $4, $5, $6,
	$7, $8, $9, $10,
	$11, $12, $13, $14, $15
)`, uuid.New(), w.in.OrgID, w.runID, w.in.RequestID, w.in.TraceID, nullEmpty(firstNonEmptyStr(w.in.MetricsSpanID, w.in.RootSpanID)),
		m.BudgetCalculationMs, m.DirectiveLoadMs, m.HotMemoryRetrievalMs, m.ColdMemoryRetrievalMs,
		m.RankingMs, m.PackingMs, m.FormattingMs, m.TotalMs, m.CandidatesEvaluated)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert metrics: %w", err)
	}
	return nil
}

func insertCandidates(ctx context.Context, w *runWriter, cands []ScoreCandidate) error {
	for _, c := range cands {
		if err := insertOneCandidate(ctx, w, c); err != nil {
			return err
		}
	}
	return nil
}

func insertOneCandidate(ctx context.Context, w *runWriter, c ScoreCandidate) error {
	schema := c.ScoreSchema
	if schema == "" {
		schema = ScoreSchemaInterim
	}
	excl := c.Exclusion
	if excl == "" {
		excl = "included"
	}
	comps, err := marshalJSONObject(c.ScoreComponents)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: marshal score components: %w", err)
	}
	_, err = w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_score_candidates (
	id, org_id, run_id, request_id, trace_id, memory_id,
	retrieval_rank, final_rank, delta_rank, similarity, confidence, composite_score,
	score_schema, score_components, exclusion, token_estimate, category
) VALUES (
	$1, $2, $3, $4, $5, $6,
	$7, $8, $9, $10, $11, $12,
	$13, $14::jsonb, $15, $16, $17
)`, uuid.New(), w.in.OrgID, w.runID, w.in.RequestID, w.in.TraceID, c.MemoryID,
		c.RetrievalRank, c.FinalRank, c.DeltaRank, c.Similarity, c.Confidence, c.CompositeScore,
		schema, comps, excl, c.TokenEstimate, nullEmpty(c.Category))
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert candidate: %w", err)
	}
	return nil
}

func insertDirective(ctx context.Context, w *runWriter, d DirectiveSnapshot) error {
	_, err := w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_directive_snapshots (
	id, org_id, run_id, request_id, trace_id, directive_version_id, content_hash, schema_version
) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
		uuid.New(), w.in.OrgID, w.runID, w.in.RequestID, w.in.TraceID,
		d.DirectiveVersionID, nullEmpty(d.ContentHash), SchemaVersion)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert directive: %w", err)
	}
	return nil
}

func insertTool(ctx context.Context, w *runWriter, t ToolAudit) error {
	args, err := marshalJSONObject(t.SanitizedArgs)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: marshal tool args: %w", err)
	}
	status := t.Status
	if status == "" {
		status = "ok"
	}
	_, err = w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.evidence_tool_audits (
	id, org_id, run_id, request_id, trace_id, span_id,
	tool_name, idempotency_key, sanitized_args, status, error_code
) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11)`,
		uuid.New(), w.in.OrgID, w.runID, w.in.RequestID, w.in.TraceID, nullEmpty(t.SpanID),
		t.ToolName, nullEmpty(t.IdempotencyKey), args, status, nullEmpty(t.ErrorCode))
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert tool: %w", err)
	}
	return nil
}

func insertSessionEvent(ctx context.Context, w *runWriter, se SessionEventInput) error {
	data, err := marshalJSONObject(se.Data)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: marshal session event: %w", err)
	}
	_, err = w.tx.ExecContext(ctx, `
INSERT INTO ibex_core.session_events (
	session_id, org_id, sequence_number, event_type, data, archived_to,
	trace_id, span_id, request_id, checkpoint_id
) VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9, $10)`,
		se.SessionID, w.in.OrgID, se.SequenceNumber, se.EventType, data, nullEmpty(se.ArchivedTo),
		w.in.TraceID, nullEmpty(w.in.RootSpanID), w.in.RequestID, w.in.CheckpointID)
	if err != nil {
		return fmt.Errorf("evidenceoutbox: insert session_event: %w", err)
	}
	return nil
}

func nullEmpty(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func firstNonEmptyStr(values ...string) string {
	for _, v := range values {
		if v != "" {
			return v
		}
	}
	return ""
}
func marshalOutboxPayload(payload any, class RedactionClass, fence *TombstoneFence, producers ...*ProducerMetadata) ([]byte, error) {
	var producer *ProducerMetadata
	if len(producers) > 0 {
		producer = producers[0]
	}
	class = resolveRedactionClass(class, producer)
	if strings.TrimSpace(string(class)) == "" {
		class = RedactionClassUnclassified
	}
	if !isSupportedRedactionClass(class) {
		return nil, fmt.Errorf("evidenceoutbox: unsupported redaction class %q", class)
	}
	fields, err := marshalPayloadToFields(payload)
	if err != nil {
		return nil, err
	}
	if err := addProducerMetadata(fields, class, fence, producer); err != nil {
		return nil, err
	}
	return json.Marshal(fields)
}

func marshalPayloadToFields(payload any) (map[string]json.RawMessage, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	return decodePayloadFields(raw)
}

func decodePayloadFields(raw []byte) (map[string]json.RawMessage, error) {
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(raw, &fields); err != nil {
		return nil, err
	}
	if fields == nil {
		return nil, fmt.Errorf("evidenceoutbox: payload must be a JSON object")
	}
	return fields, nil
}

func addProducerMetadata(fields map[string]json.RawMessage, class RedactionClass, fence *TombstoneFence, producer *ProducerMetadata) error {
	if err := rejectProducerAssignedFields(fields); err != nil {
		return err
	}
	// The class has already been checked against the closed set of ASCII tokens.
	fields["redaction_class"] = json.RawMessage(fmt.Sprintf("%q", class))
	if err := addFenceMetadata(fields, fence); err != nil {
		return err
	}
	return addProducerProof(fields, producer)
}

func rejectProducerAssignedFields(fields map[string]json.RawMessage) error {
	if _, exists := fields["redaction_class"]; exists {
		return fmt.Errorf("evidenceoutbox: redaction_class is assigned by the producer")
	}
	if _, exists := fields["tombstone_fence"]; exists {
		return fmt.Errorf("evidenceoutbox: tombstone_fence is assigned by the producer")
	}
	return nil
}

func addFenceMetadata(fields map[string]json.RawMessage, fence *TombstoneFence) error {
	if fence == nil {
		return nil
	}
	if err := validateTombstoneFence(fence); err != nil {
		return err
	}
	fenceJSON, err := json.Marshal(fence)
	if err != nil {
		return err
	}
	fields["tombstone_fence"] = fenceJSON
	return nil
}

func addProducerProof(fields map[string]json.RawMessage, producer *ProducerMetadata) error {
	if producer == nil {
		return nil
	}
	if err := validateProducerMetadata(producer); err != nil {
		return err
	}
	producerJSON, err := json.Marshal(producer)
	if err != nil {
		return err
	}
	var producerFields map[string]json.RawMessage
	if err := json.Unmarshal(producerJSON, &producerFields); err != nil {
		return err
	}
	for key, value := range producerFields {
		if key != "redaction_class" {
			fields[key] = value
		}
	}
	return nil
}
