//go:build integration

package session

import (
	"context"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/provider"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

type metadataRunScenarioE2E struct {
	tenant seededTenantE2E
	reqID  string
	marker string
}

type metadataProjectionScenarioE2E struct {
	tenant seededTenantE2E
	reqID  string
	marker string
	rows   []e2eOutboxRow
}

func TestIntegration_ProducerRedactionE2EMetadataPathProjectsAllowlistedEnvelope(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	tenant := fx.seedOrgWithSession(t, "producer-redaction-meta")
	ctx := context.Background()
	reqID := "req-e2e-meta-" + uuid.NewString()
	marker := newE2EMarker("SECRET_MARKER")
	in := buildMetadataCertifiedRunE2E(t, ctx, fx.fenceRead, metadataRunScenarioE2E{
		tenant: tenant, reqID: reqID, marker: marker,
	})
	rows := persistAndAssertOutboxE2E(t, ctx, fx, outboxPersistCheckE2E{
		orgID: tenant.orgID, requestID: reqID, input: in,
		class: evidenceoutbox.RedactionClassMetadata, marker: marker,
	})
	rowsAfter := relayAndAssertResultE2E(t, ctx, fx, relayRunScenarioE2E{
		orgID: tenant.orgID, agentID: tenant.agentID, requestID: reqID, expected: len(rows),
		want: relayResultWantE2E{
			claimed: len(rows), delivered: len(rows),
			description: fmt.Sprintf("claimed=delivered=%d", len(rows)),
		},
	})
	assertDeliveredRowsE2E(t, rowsAfter)
	assertMetadataProjectionE2E(t, ctx, fx, metadataProjectionScenarioE2E{
		tenant: tenant, reqID: reqID, marker: marker, rows: rowsAfter,
	})
}

func buildMetadataCertifiedRunE2E(t *testing.T, ctx context.Context, fenceRead *pkgsession.PostgresStore, sc metadataRunScenarioE2E) evidenceoutbox.RunInput {
	t.Helper()
	snap := metadataAssembleInputE2E(sc)
	extras := EvidenceExtras{
		Metrics:        &evidenceoutbox.AssemblyMetrics{TotalMs: 12},
		AssembleSpanID: "1122334455667788",
		Producer:       metadataProducerE2E(sc.tenant.sessionID),
	}
	in, err := BuildCertifiedEvidenceRun(ctx, fenceRead, snap, SnapshotMeta{}, extras)
	if err != nil {
		t.Fatalf("BuildCertifiedEvidenceRun: %v", err)
	}
	assertMetadataCertifiedRunE2E(t, in)
	return in
}

func metadataAssembleInputE2E(sc metadataRunScenarioE2E) httptrace.AssembleInput {
	now := time.Now().UTC()
	sessionID := sc.tenant.sessionID
	return httptrace.AssembleInput{
		RequestID: sc.reqID, OrgID: sc.tenant.orgID, AgentID: sc.tenant.agentID,
		SessionID: &sessionID, TraceID: newE2ETraceID(),
		RootSpanID: "1111111111111111", Model: "gpt-4o",
		Usage:        &provider.Usage{InputTokens: 12, OutputTokens: 8},
		Completeness: "complete",
		Timings:      httptrace.RequestTimings{RequestedAt: now, CompletedAt: now},
		Outcome: httptrace.RequestOutcome{
			StatusCode: 200, IsComplete: true,
			// Free-form error code is cleared by BuildCertifiedEvidenceRun before
			// the positive-list sanitizer sees it, keeping this row metadata.
			// This mirrors TestUnit_BuildCertifiedEvidenceRun_ErrorOutcomeRemainsMetadata.
			ErrorCode: sc.marker,
		},
	}
}

func assertMetadataCertifiedRunE2E(t *testing.T, in evidenceoutbox.RunInput) {
	t.Helper()
	if in.RedactionClass != evidenceoutbox.RedactionClassMetadata {
		t.Fatalf("redaction class=%q want metadata (dropped=%v)", in.RedactionClass, in)
	}
	assertMetadataProducerProofE2E(t, in.Producer)
	if in.ErrorCode != "" {
		t.Fatalf("free-form error code survived certification: %q", in.ErrorCode)
	}
	assertSpansHaveNoErrorCodeE2E(t, in.Spans)
}

func assertSpansHaveNoErrorCodeE2E(t *testing.T, spans []evidenceoutbox.SpanInput) {
	t.Helper()
	for _, span := range spans {
		assertSpanHasNoErrorCodeE2E(t, span)
	}
}

func assertSpanHasNoErrorCodeE2E(t *testing.T, span evidenceoutbox.SpanInput) {
	t.Helper()
	if span.ErrorCode != "" {
		t.Fatalf("span free-form error code survived certification: %q", span.ErrorCode)
	}
}

func assertDeliveredRowsE2E(t *testing.T, rows []e2eOutboxRow) {
	t.Helper()
	for _, row := range rows {
		assertDeliveredRowE2E(t, row)
	}
}

func assertDeliveredRowE2E(t *testing.T, row e2eOutboxRow) {
	t.Helper()
	if row.Status != evidenceoutbox.StatusDelivered {
		t.Fatalf("outbox row %s status=%q want delivered (err=%q)", row.ID, row.Status, row.LastError)
	}
}

func assertMetadataProjectionE2E(t *testing.T, ctx context.Context, fx *producerRedactionE2EFixture, sc metadataProjectionScenarioE2E) {
	t.Helper()
	runCommitted := findOutboxRowByTypeE2E(t, sc.rows, evidenceoutbox.EventTypeRunCommitted)
	waitForProjectionCountE2E(t, ctx, newProjectionCountQueryE2E(fx.chConn, 1, projectionQuerySpecE2E{
		query:      projectionExactKeyCountSQLE2E,
		args:       []any{sc.tenant.orgID, runCommitted.EventID, runCommitted.AggregateSeq},
		errorLabel: "exact key",
		rowLabel:   "exact-key",
		detail:     fmt.Sprintf("org=%s event=%s seq=%d", sc.tenant.orgID, runCommitted.EventID, runCommitted.AggregateSeq),
	}))
	waitForProjectionCountE2E(t, ctx, aggregateProjectionCountQueryE2E(
		fx.chConn, sc.tenant.orgID, sc.reqID, uint64(len(sc.rows)),
	))
	projected := loadProjectedRowsE2E(t, ctx, fx.chConn, sc.tenant.orgID)
	if len(projected) != len(sc.rows) {
		t.Fatalf("projected rows=%d want %d", len(projected), len(sc.rows))
	}
	for _, row := range projected {
		assertProjectedRowUnmarkedAllowlistedE2E(t, row, projectedEnvelopeExpectationE2E{
			sessionID: sc.tenant.sessionID, requestID: sc.reqID,
		}, sc.marker)
	}
}

func findOutboxRowByTypeE2E(t *testing.T, rows []e2eOutboxRow, eventType string) e2eOutboxRow {
	t.Helper()
	for _, row := range rows {
		if row.EventType == eventType {
			return row
		}
	}
	t.Fatal("run committed outbox row not found")
	return e2eOutboxRow{}
}

func assertProjectedRowUnmarkedAllowlistedE2E(t *testing.T, row e2eProjectedRow, exp projectedEnvelopeExpectationE2E, marker string) {
	t.Helper()
	if strings.Contains(row.Payload, marker) {
		t.Fatalf("marker %q leaked into projected payload: %s", marker, row.Payload)
	}
	assertProjectedPayloadAllowlistedE2E(t, row, exp)
}
