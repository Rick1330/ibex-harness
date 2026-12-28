//go:build integration

package session

import (
	"context"
	"database/sql"
	"testing"
	"time"

	"github.com/google/uuid"
)

type seededTenantE2E struct {
	orgID     uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

type seedIDsE2E struct {
	orgID     uuid.UUID
	userID    uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

type seedInsertE2E struct {
	label string
	query string
	args  []any
}

type seededSessionKeyE2E struct {
	orgID     uuid.UUID
	sessionID uuid.UUID
}

func (f *producerRedactionE2EFixture) seedOrgWithSession(t *testing.T, slugPrefix string) seededTenantE2E {
	t.Helper()
	ctx := context.Background()
	tx, err := f.admin.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin seed tx: %v", err)
	}
	defer func() { _ = tx.Rollback() }()
	ids := insertTenantRowsE2E(t, ctx, tx, slugPrefix)
	assertSeededSessionFenceE2E(t, ctx, tx, seededSessionKeyE2E{orgID: ids.orgID, sessionID: ids.sessionID})
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit seed tx: %v", err)
	}
	f.registerTenantCleanup(t, ids.orgID)
	return seededTenantE2E{orgID: ids.orgID, agentID: ids.agentID, sessionID: ids.sessionID}
}

func insertTenantRowsE2E(t *testing.T, ctx context.Context, tx *sql.Tx, slugPrefix string) seedIDsE2E {
	t.Helper()
	suffix := uuid.NewString()
	short := suffix[:8]
	ids := seedIDsE2E{}
	ids.orgID = mustInsertReturningIDE2E(t, ctx, tx, seedInsertE2E{
		label: "seed organization",
		query: `INSERT INTO ibex_core.organizations (name, slug) VALUES ($1, $2) RETURNING id`,
		args:  []any{"producer-redaction-e2e-" + short, slugPrefix + "-" + short},
	})
	ids.userID = mustInsertReturningIDE2E(t, ctx, tx, seedInsertE2E{
		label: "seed user",
		query: `INSERT INTO ibex_core.users (org_id, email, name) VALUES ($1, $2, $3) RETURNING id`,
		args:  []any{ids.orgID, suffix + "@example.com", "producer-redaction-e2e-user"},
	})
	ids.agentID = mustInsertReturningIDE2E(t, ctx, tx, seedInsertE2E{
		label: "seed agent",
		query: `INSERT INTO ibex_core.agents (org_id, created_by, name, slug) VALUES ($1, $2, $3, $4) RETURNING id`,
		args:  []any{ids.orgID, ids.userID, "producer-redaction-e2e-agent", "agent-" + short},
	})
	ids.sessionID = mustInsertReturningIDE2E(t, ctx, tx, seedInsertE2E{
		label: "seed session",
		query: `INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider) VALUES ($1, $2, 'gpt-4o', 'openai') RETURNING id`,
		args:  []any{ids.orgID, ids.agentID},
	})
	return ids
}

func mustInsertReturningIDE2E(t *testing.T, ctx context.Context, tx *sql.Tx, insert seedInsertE2E) uuid.UUID {
	t.Helper()
	var id uuid.UUID
	if err := tx.QueryRowContext(ctx, insert.query, insert.args...).Scan(&id); err != nil {
		t.Fatalf("%s: %v", insert.label, err)
	}
	return id
}

func assertSeededSessionFenceE2E(t *testing.T, ctx context.Context, tx *sql.Tx, key seededSessionKeyE2E) {
	t.Helper()
	var fenceVersion int64
	var status string
	var deletedAt sql.NullTime
	if err := tx.QueryRowContext(ctx,
		`SELECT evidence_fence_version, status, deleted_at FROM ibex_core.sessions WHERE org_id = $1 AND id = $2`,
		key.orgID, key.sessionID,
	).Scan(&fenceVersion, &status, &deletedAt); err != nil {
		t.Fatalf("verify seeded session: %v", err)
	}
	if !seededSessionIsActiveE2E(fenceVersion, status, deletedAt) {
		t.Fatalf("seeded session fence/status = %d/%q deleted=%v, want 1/active/false",
			fenceVersion, status, deletedAt.Valid)
	}
}

func seededSessionIsActiveE2E(fenceVersion int64, status string, deletedAt sql.NullTime) bool {
	if fenceVersion != 1 {
		return false
	}
	if status != "active" {
		return false
	}
	return !deletedAt.Valid
}

func (f *producerRedactionE2EFixture) registerTenantCleanup(t *testing.T, orgID uuid.UUID) {
	t.Helper()
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		// Delete only this test's tenant, children first because users/agents
		// restrict organization deletion. Evidence tables cascade from org.
		f.cleanupTenantPostgresE2E(t, ctx, orgID)
		f.cleanupTenantClickHouseE2E(t, ctx, orgID)
	})
}

func (f *producerRedactionE2EFixture) cleanupTenantPostgresE2E(t *testing.T, ctx context.Context, orgID uuid.UUID) {
	statements := []string{
		`DELETE FROM ibex_core.sessions WHERE org_id = $1`,
		`DELETE FROM ibex_core.agents WHERE org_id = $1`,
		`DELETE FROM ibex_core.users WHERE org_id = $1`,
		`DELETE FROM ibex_core.organizations WHERE id = $1`,
	}
	for _, statement := range statements {
		if _, err := f.admin.ExecContext(ctx, statement, orgID); err != nil {
			t.Logf("cleanup postgres tenant %s: %v", orgID, err)
		}
	}
}

func (f *producerRedactionE2EFixture) cleanupTenantClickHouseE2E(t *testing.T, ctx context.Context, orgID uuid.UUID) {
	if err := f.chConn.Exec(ctx,
		`ALTER TABLE ibex.evidence_events DELETE WHERE org_id = ? SETTINGS mutations_sync = 1`,
		orgID,
	); err != nil {
		t.Logf("cleanup clickhouse tenant %s: %v", orgID, err)
	}
}
