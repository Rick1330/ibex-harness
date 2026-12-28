//go:build integration

package session

import (
	"context"
	"fmt"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

type rawClassRunScenarioE2E struct {
	tenant    seededTenantE2E
	requestID string
	label     string
	class     evidenceoutbox.RedactionClass
	marker    string
}

func TestIntegration_ProducerRedactionE2EProhibitedAndUnclassifiedPoisonWithoutProjection(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	tenant := fx.seedOrgWithSession(t)
	ctx := context.Background()
	marker := newE2EMarker("RAW_MARKER")
	reqProhibited := "req-e2e-prohibited-" + uuid.NewString()
	reqUnclassified := "req-e2e-unclassified-" + uuid.NewString()

	prohibitedRows := persistRawClassRunE2E(t, ctx, fx, rawClassRunScenarioE2E{
		tenant: tenant, requestID: reqProhibited, label: "prohibited",
		class: evidenceoutbox.RedactionClassProhibited, marker: marker,
	})
	unclassifiedRows := persistRawClassRunE2E(t, ctx, fx, rawClassRunScenarioE2E{
		tenant: tenant, requestID: reqUnclassified, label: "unclassified",
		class: "", marker: marker,
	})
	assertRawClassRunRowsPresentE2E(t, prohibitedRows, unclassifiedRows)
	assertRawClassPayloadE2E(t, prohibitedRows[0], rawPayloadCheckE2E{
		class: evidenceoutbox.RedactionClassProhibited, marker: marker,
		forbiddenField:   "source",
		forbiddenMessage: "direct prohibited payload unexpectedly has producer proof",
	})
	assertRawClassPayloadE2E(t, unclassifiedRows[0], rawPayloadCheckE2E{
		class: evidenceoutbox.RedactionClassUnclassified, marker: marker,
		forbiddenField:   "tombstone_fence",
		forbiddenMessage: "direct unclassified payload unexpectedly has a fence",
	})

	expected := len(prohibitedRows) + len(unclassifiedRows)
	prohibitedAfter := relayAndAssertResultE2E(t, ctx, fx, relayRunScenarioE2E{
		orgID: tenant.orgID, agentID: tenant.agentID, requestID: reqProhibited,
		expected: expected,
		want: relayResultWantE2E{
			claimed: expected, poisoned: expected,
			description: fmt.Sprintf("claimed=poisoned=%d", expected),
		},
	})
	unclassifiedAfter := loadOutboxRowsByRequest(t, outboxQueryE2E{
		ctx: ctx, db: fx.admin, orgID: tenant.orgID, requestID: reqUnclassified,
	})
	assertPoisonedRowsE2E(t, prohibitedAfter, prohibitedRows, poisonedRowCheckE2E{
		rowLabel:          "prohibited",
		wantErrorContains: "payload redaction class is prohibited",
		errorDescription:  "prohibited class error",
	})
	assertPoisonedRowsE2E(t, unclassifiedAfter, unclassifiedRows, poisonedRowCheckE2E{
		rowLabel:          "unclassified",
		wantErrorContains: "payload redaction class is unclassified",
		errorDescription:  "unclassified class error",
	})
	waitForProjectionCountE2E(t, ctx, aggregateProjectionCountQueryE2E(
		fx.chConn, tenant.orgID, reqProhibited, 0,
	))
	waitForProjectionCountE2E(t, ctx, aggregateProjectionCountQueryE2E(
		fx.chConn, tenant.orgID, reqUnclassified, 0,
	))
}

func rawClassRunInputE2E(sc rawClassRunScenarioE2E) evidenceoutbox.RunInput {
	now := time.Now().UTC()
	agentID := sc.tenant.agentID
	sessionID := sc.tenant.sessionID
	return evidenceoutbox.RunInput{
		OrgID: sc.tenant.orgID, AgentID: &agentID, SessionID: &sessionID,
		RequestID: sc.requestID, TraceID: newE2ETraceID(),
		RootSpanID: "1111111111111111", ModelID: sc.marker,
		Completeness: "complete", Status: "ok",
		CaptureMode: "metadata", SampleDecision: "included",
		// Producer is nil so PersistRun permits the explicit prohibited and
		// empty/unclassified classes; SanitizeRunInput is deliberately not
		// invoked for these direct producer writes.
		RedactionClass: sc.class,
		StartedAt:      now, EndedAt: now,
	}
}

func persistRawClassRunE2E(t *testing.T, ctx context.Context, fx *producerRedactionE2EFixture, sc rawClassRunScenarioE2E) []e2eOutboxRow {
	t.Helper()
	persisted, err := fx.store.PersistRun(ctx, rawClassRunInputE2E(sc))
	if err != nil {
		t.Fatalf("PersistRun %s: %v", sc.label, err)
	}
	rows := loadOutboxRowsByRequest(t, outboxQueryE2E{
		ctx: ctx, db: fx.admin, orgID: sc.tenant.orgID, requestID: sc.requestID,
	})
	assertOutboxRowsPresentAndMatchE2E(t, rows, persisted)
	return rows
}

func assertRawClassRunRowsPresentE2E(t *testing.T, prohibitedRows, unclassifiedRows []e2eOutboxRow) {
	t.Helper()
	if len(prohibitedRows) == 0 {
		t.Fatal("expected persisted outbox rows for prohibited and unclassified runs")
	}
	if len(unclassifiedRows) == 0 {
		t.Fatal("expected persisted outbox rows for prohibited and unclassified runs")
	}
}
