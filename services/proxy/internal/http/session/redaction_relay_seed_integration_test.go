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

type seedRowKindE2E int

const (
	seedRowOrganization seedRowKindE2E = iota
	seedRowUser
	seedRowAgent
	seedRowSession
)

type seedRowDataE2E struct {
	kind    seedRowKindE2E
	label   string
	orgID   uuid.UUID
	userID  uuid.UUID
	agentID uuid.UUID
	name    string
	slug    string
	email   string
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
	ids.orgID = insertSeedRowE2E(t, ctx, tx, seedRowDataE2E{
		kind:  seedRowOrganization,
		label: "seed organization",
		name:  "producer-redaction-e2e-" + short,
		slug:  slugPrefix + "-" + short,
	})
	ids.userID = insertSeedRowE2E(t, ctx, tx, seedRowDataE2E{
		kind:  seedRowUser,
		label: "seed user",
		orgID: ids.orgID,
		email: suffix + "@example.com",
		name:  "producer-redaction-e2e-user",
	})
	ids.agentID = insertSeedRowE2E(t, ctx, tx, seedRowDataE2E{
		kind:   seedRowAgent,
		label:  "seed agent",
		orgID:  ids.orgID,
		userID: ids.userID,
		name:   "producer-redaction-e2e-agent",
		slug:   "agent-" + short,
	})
	ids.sessionID = insertSeedRowE2E(t, ctx, tx, seedRowDataE2E{
		kind:    seedRowSession,
		label:   "seed session",
		orgID:   ids.orgID,
		agentID: ids.agentID,
	})
	return ids
}

func insertSeedRowE2E(t *testing.T, ctx context.Context, tx *sql.Tx, row seedRowDataE2E) uuid.UUID {
	t.Helper()
	var id uuid.UUID
	var err error
	switch row.kind {
	case seedRowOrganization:
		err = tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.organizations (name, slug) VALUES ($1, $2) RETURNING id`,
			row.name, row.slug).Scan(&id)
	case seedRowUser:
		err = tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.users (org_id, email, name) VALUES ($1, $2, $3) RETURNING id`,
			row.orgID, row.email, row.name).Scan(&id)
	case seedRowAgent:
		err = tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.agents (org_id, created_by, name, slug) VALUES ($1, $2, $3, $4) RETURNING id`,
			row.orgID, row.userID, row.name, row.slug).Scan(&id)
	case seedRowSession:
		err = tx.QueryRowContext(ctx,
			`INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider) VALUES ($1, $2, 'gpt-4o', 'openai') RETURNING id`,
			row.orgID, row.agentID).Scan(&id)
	default:
		t.Fatalf("unknown seed row kind %d", row.kind)
		return uuid.Nil
	}
	if err != nil {
		t.Fatalf("%s: %v", row.label, err)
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

type cleanupStepE2E int

const (
	cleanupSessions cleanupStepE2E = iota
	cleanupAgents
	cleanupUsers
	cleanupOrganizations
)

func (f *producerRedactionE2EFixture) cleanupTenantPostgresE2E(t *testing.T, ctx context.Context, orgID uuid.UUID) {
	for _, step := range []cleanupStepE2E{cleanupSessions, cleanupAgents, cleanupUsers, cleanupOrganizations} {
		f.execTenantCleanupE2E(t, ctx, step, orgID)
	}
}

func (f *producerRedactionE2EFixture) execTenantCleanupE2E(
	t *testing.T, ctx context.Context, step cleanupStepE2E, orgID uuid.UUID,
) {
	var err error
	switch step {
	case cleanupSessions:
		_, err = f.admin.ExecContext(ctx, `DELETE FROM ibex_core.sessions WHERE org_id = $1`, orgID)
	case cleanupAgents:
		_, err = f.admin.ExecContext(ctx, `DELETE FROM ibex_core.agents WHERE org_id = $1`, orgID)
	case cleanupUsers:
		_, err = f.admin.ExecContext(ctx, `DELETE FROM ibex_core.users WHERE org_id = $1`, orgID)
	case cleanupOrganizations:
		_, err = f.admin.ExecContext(ctx, `DELETE FROM ibex_core.organizations WHERE id = $1`, orgID)
	default:
		t.Fatalf("unknown cleanup step %d", step)
	}
	if err != nil {
		t.Logf("cleanup postgres tenant %s: %v", orgID, err)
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
