//go:build integration

package session

import (
	"context"
	"fmt"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/provider"
	pkgsession "github.com/Rick1330/ibex-harness/packages/session"
	httptrace "github.com/Rick1330/ibex-harness/services/proxy/internal/http/trace"
	"github.com/google/uuid"
)

type redactedRunScenarioE2E struct {
	tenant seededTenantE2E
	reqID  string
	marker string
}

func TestIntegration_ProducerRedactionE2ERedactedPathPoisonsWithoutProjection(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	tenant := fx.seedOrgWithSession(t, "producer-redaction-redacted")
	ctx := context.Background()
	reqID := "req-e2e-redacted-" + uuid.NewString()
	marker := newE2EMarker("SECRET_MARKER")
	in := buildRedactedCertifiedRunE2E(t, ctx, fx.fenceRead, redactedRunScenarioE2E{
		tenant: tenant, reqID: reqID, marker: marker,
	})
	rows := persistAndAssertOutboxE2E(t, ctx, fx, outboxPersistCheckE2E{
		orgID: tenant.orgID, requestID: reqID, input: in,
		class: evidenceoutbox.RedactionClassRedacted, marker: marker,
	})
	rowsAfter := relayAndAssertResultE2E(t, ctx, fx, relayRunScenarioE2E{
		orgID: tenant.orgID, agentID: tenant.agentID, requestID: reqID, expected: len(rows),
		want: relayResultWantE2E{
			claimed: len(rows), poisoned: len(rows),
			description: fmt.Sprintf("claimed=poisoned=%d", len(rows)),
		},
	})
	assertPoisonedRowsE2E(t, rowsAfter, poisonedRowCheckE2E{
		rowLabel:          "outbox",
		wantErrorContains: "redacted payload is not projectable",
		errorDescription:  "non-projectable redacted error",
	})
	waitForProjectionCountE2E(t, ctx, aggregateProjectionCountQueryE2E(
		fx.chConn, tenant.orgID, reqID, 0,
	))
}

func buildRedactedCertifiedRunE2E(t *testing.T, ctx context.Context, fenceRead *pkgsession.PostgresStore, sc redactedRunScenarioE2E) evidenceoutbox.RunInput {
	t.Helper()
	now := time.Now().UTC()
	sessionID := sc.tenant.sessionID
	snap := httptrace.AssembleInput{
		RequestID: sc.reqID, OrgID: sc.tenant.orgID, AgentID: sc.tenant.agentID,
		SessionID: &sessionID, TraceID: newE2ETraceID(),
		RootSpanID: "1111111111111111",
		// The space is disallowed by the allowlist; the marker only exists in
		// this field so the sanitizer must drop it and downgrade the row.
		Model:        "gpt-4o " + sc.marker,
		Usage:        &provider.Usage{InputTokens: 7, OutputTokens: 5},
		Completeness: "complete",
		Timings:      httptrace.RequestTimings{RequestedAt: now, CompletedAt: now},
		Outcome:      httptrace.RequestOutcome{StatusCode: 200, IsComplete: true},
	}
	extras := EvidenceExtras{
		Metrics:  &evidenceoutbox.AssemblyMetrics{TotalMs: 4},
		Producer: metadataProducerE2E(sc.tenant.sessionID),
	}
	in, err := BuildCertifiedEvidenceRun(ctx, fenceRead, snap, SnapshotMeta{}, extras)
	if err != nil {
		t.Fatalf("BuildCertifiedEvidenceRun: %v", err)
	}
	assertRedactedCertifiedRunE2E(t, in)
	return in
}

func assertRedactedCertifiedRunE2E(t *testing.T, in evidenceoutbox.RunInput) {
	t.Helper()
	if in.RedactionClass != evidenceoutbox.RedactionClassRedacted {
		t.Fatalf("redaction class=%q want redacted", in.RedactionClass)
	}
	if in.Completeness != "redacted" {
		t.Fatalf("completeness=%q want redacted", in.Completeness)
	}
	if in.ModelID != "" {
		t.Fatalf("disallowed model id survived sanitizer: %q", in.ModelID)
	}
	assertProducerProofExistsE2E(t, in.Producer, evidenceoutbox.RedactionClassRedacted)
}
