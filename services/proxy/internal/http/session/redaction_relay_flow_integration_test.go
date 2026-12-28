//go:build integration

package session

import (
	"context"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

type outboxPersistCheckE2E struct {
	orgID     uuid.UUID
	requestID string
	input     evidenceoutbox.RunInput
	class     evidenceoutbox.RedactionClass
	marker    string
}

func persistAndAssertOutboxE2E(t *testing.T, ctx context.Context, fx *producerRedactionE2EFixture, check outboxPersistCheckE2E) []e2eOutboxRow {
	t.Helper()
	persisted, err := fx.store.PersistRun(ctx, check.input)
	if err != nil {
		t.Fatalf("PersistRun: %v", err)
	}
	rows := loadOutboxRowsByRequest(t, outboxQueryE2E{
		ctx: ctx, db: fx.admin, orgID: check.orgID, requestID: check.requestID,
	})
	assertOutboxRowsPresentAndMatchE2E(t, rows, persisted)
	for _, row := range rows {
		assertPayloadRedactionClassE2E(t, row.Payload, check.class)
	}
	assertNoMarkerInRowsE2E(t, rows, check.marker)
	return rows
}

type relayResultWantE2E struct {
	claimed     int
	delivered   int
	failed      int
	poisoned    int
	description string
}

type relayRunScenarioE2E struct {
	orgID     uuid.UUID
	agentID   uuid.UUID
	requestID string
	expected  int
	want      relayResultWantE2E
}

func relayAndAssertResultE2E(t *testing.T, ctx context.Context, fx *producerRedactionE2EFixture, sc relayRunScenarioE2E) []e2eOutboxRow {
	t.Helper()
	relay := fx.newRelay(t, sc.orgID, sc.agentID)
	result := drainRelayE2E(t, ctx, relay, sc.expected)
	assertRelayResultE2E(t, result, sc.want)
	return loadOutboxRowsByRequest(t, outboxQueryE2E{
		ctx: ctx, db: fx.admin, orgID: sc.orgID, requestID: sc.requestID,
	})
}

func assertRelayResultE2E(t *testing.T, got evidenceoutbox.RelayBatchResult, want relayResultWantE2E) {
	t.Helper()
	if got.Claimed != want.claimed {
		t.Fatalf("relay result=%+v want %s", got, want.description)
	}
	if got.Delivered != want.delivered {
		t.Fatalf("relay result=%+v want %s", got, want.description)
	}
	if got.Failed != want.failed {
		t.Fatalf("relay result=%+v want %s", got, want.description)
	}
	if got.Poisoned != want.poisoned {
		t.Fatalf("relay result=%+v want %s", got, want.description)
	}
}
