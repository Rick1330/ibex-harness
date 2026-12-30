//go:build integration

package session

import (
	"context"
	"database/sql"
	"fmt"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

type sessionFenceStateE2E struct {
	fenceVersion int64
	deletedAt    sql.NullTime
}

func TestIntegration_ProducerRedactionE2ETombstonedSessionPoisonsWithoutProjection(t *testing.T) {
	fx := newProducerRedactionE2EFixture(t)
	tenant := fx.seedOrgWithSession(t)
	ctx := context.Background()
	reqID := "req-e2e-tombstone-" + uuid.NewString()
	marker := newE2EMarker("SECRET_MARKER")
	in := buildMetadataCertifiedRunE2E(t, ctx, fx.fenceRead, metadataRunScenarioE2E{
		tenant: tenant, reqID: reqID, marker: marker,
	})
	rows := persistAndAssertOutboxE2E(t, ctx, fx, outboxPersistCheckE2E{
		orgID: tenant.orgID, requestID: reqID, input: in,
		class: evidenceoutbox.RedactionClassMetadata, marker: marker,
	})
	assertActiveSessionFenceE2E(t, ctx, fx.admin, tenant)
	softDeleteSessionE2E(t, ctx, fx.admin, tenant)
	assertTombstonedSessionFenceE2E(t, ctx, fx.admin, tenant)

	rowsAfter := relayAndAssertResultE2E(t, ctx, fx, relayRunScenarioE2E{
		orgID: tenant.orgID, agentID: tenant.agentID, requestID: reqID, expected: len(rows),
		want: relayResultWantE2E{
			claimed: len(rows), poisoned: len(rows),
			description: fmt.Sprintf("claimed=poisoned=%d", len(rows)),
		},
	})
	assertTombstonedRowsE2E(t, rowsAfter, rows, tenant.sessionID)
	waitForProjectionCountE2E(t, ctx, aggregateProjectionCountQueryE2E(
		fx.chConn, tenant.orgID, reqID, 0,
	))
	runCommitted := findOutboxRowByTypeE2E(t, rowsAfter, evidenceoutbox.EventTypeRunCommitted)
	waitForProjectionCountE2E(t, ctx, exactKeyProjectionCountQueryE2E(exactKeyProjectionRequestE2E{
		conn: fx.chConn, orgID: tenant.orgID, eventID: runCommitted.EventID,
		seq: runCommitted.AggregateSeq, want: 0,
	}))
}

func assertActiveSessionFenceE2E(t *testing.T, ctx context.Context, db *sql.DB, tenant seededTenantE2E) {
	t.Helper()
	state := readSessionFenceStateE2E(t, ctx, db, tenant)
	if state.fenceVersion != 1 || state.deletedAt.Valid {
		t.Fatalf("active session fence=%d deleted=%v, want 1/false",
			state.fenceVersion, state.deletedAt.Valid)
	}
}

func assertTombstonedSessionFenceE2E(t *testing.T, ctx context.Context, db *sql.DB, tenant seededTenantE2E) {
	t.Helper()
	state := readSessionFenceStateE2E(t, ctx, db, tenant)
	if state.fenceVersion != 2 || !state.deletedAt.Valid {
		t.Fatalf("tombstoned session fence=%d deleted=%v, want 2/true",
			state.fenceVersion, state.deletedAt.Valid)
	}
}

func readSessionFenceStateE2E(t *testing.T, ctx context.Context, db *sql.DB, tenant seededTenantE2E) sessionFenceStateE2E {
	t.Helper()
	var state sessionFenceStateE2E
	if err := db.QueryRowContext(ctx,
		`SELECT evidence_fence_version, deleted_at FROM ibex_core.sessions WHERE org_id = $1 AND id = $2`,
		tenant.orgID, tenant.sessionID,
	).Scan(&state.fenceVersion, &state.deletedAt); err != nil {
		t.Fatalf("read session fence state: %v", err)
	}
	return state
}

func softDeleteSessionE2E(t *testing.T, ctx context.Context, db *sql.DB, tenant seededTenantE2E) {
	t.Helper()
	res, err := db.ExecContext(ctx,
		`UPDATE ibex_core.sessions SET deleted_at = NOW() WHERE org_id = $1 AND id = $2`,
		tenant.orgID, tenant.sessionID)
	if err != nil {
		t.Fatalf("soft-delete session: %v", err)
	}
	affected, err := res.RowsAffected()
	if err != nil {
		t.Fatalf("soft-delete session rows affected: %v", err)
	}
	if affected != 1 {
		t.Fatalf("soft-delete session affected=%d want 1", affected)
	}
}

func assertTombstonedRowsE2E(t *testing.T, rows, expected []e2eOutboxRow, sessionID uuid.UUID) {
	t.Helper()
	assertSameOutboxRowIDsE2E(t, rows, expected)
	for _, row := range rows {
		assertPoisonedRowE2E(t, row, poisonedRowCheckE2E{
			rowLabel:          "tombstoned",
			wantErrorContains: "is soft-deleted",
			errorDescription:  "tombstoned session fence error",
		})
		assertTombstoneErrorMessageE2E(t, row, sessionID)
	}
}

func assertTombstoneErrorMessageE2E(t *testing.T, row e2eOutboxRow, sessionID uuid.UUID) {
	t.Helper()
	if !strings.Contains(row.LastError, "tombstoned or stale") {
		t.Fatalf("tombstoned row %s last_error=%q want terminal tombstone error", row.ID, row.LastError)
	}
	if !strings.Contains(row.LastError, sessionID.String()) {
		t.Fatalf("tombstoned row %s last_error=%q want session id %s", row.ID, row.LastError, sessionID)
	}
}
