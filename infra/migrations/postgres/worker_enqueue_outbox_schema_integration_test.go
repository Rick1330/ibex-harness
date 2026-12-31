//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

type workerEnqueueDB struct {
	ctx context.Context
	db  *sql.DB
}

type workerEnqueueDBTenant struct {
	fx     workerEnqueueDB
	tenant workerEnqueueTenant
}

type workerEnqueueSeedCase struct {
	name   string
	mutate func(*workerEnqueueSeed)
}

type workerEnqueueCountCheck struct {
	fx    workerEnqueueDB
	orgID string
	want  int
}

func TestWorkerEnqueueOutbox_SchemaShapeAndRLS(t *testing.T) {
	ctx, db := setupBillingDB(t)
	fx := workerEnqueueDB{ctx: ctx, db: db}
	orgA, orgB := seedTwoOrgsWithAgents(t, ctx, db)
	agentA := lookupAgentID(t, ctx, agentLookup{db: db, orgID: orgA, slug: "agent-a"})
	tenant := workerEnqueueDBTenant{
		fx:     fx,
		tenant: workerEnqueueTenant{orgID: orgA, agentID: agentA},
	}
	requireWorkerEnqueueTableRLS(t, fx)
	seed := workerEnqueueSeed{
		orgID: orgA, agentID: agentA, dedupeKey: "schema-seed",
		payload: `{"kind":"extract"}`,
	}
	if _, err := insertWorkerEnqueueRow(ctx, db, seed); err != nil {
		t.Fatalf("insert worker-enqueue row: %v", err)
	}
	requireWorkerEnqueueOrgIsolation(t, tenant, orgB)
	requireWorkerEnqueueDuplicateRejected(t, tenant, seed)
	requireWorkerEnqueueRejectedSeeds(t, tenant)
	requireWorkerEnqueueEmptyKeyRejected(t, tenant)
	requireWorkerEnqueueBoundariesAccepted(t, tenant)
}

func requireWorkerEnqueueTableRLS(t *testing.T, fx workerEnqueueDB) {
	t.Helper()
	assertCoreTableRLS(t, fx.ctx, coreTableRLSCheck{
		db: fx.db, table: "worker_enqueue_outbox",
		expect: coreTableRLSFlags{enabled: true, forced: true},
	})
}

func requireWorkerEnqueueOrgIsolation(
	t *testing.T, tenant workerEnqueueDBTenant, otherOrgID string,
) {
	t.Helper()
	requireWorkerEnqueuePurgeCount(t, workerEnqueueCountCheck{
		fx: tenant.fx, orgID: tenant.tenant.orgID, want: 1,
	})
	requireWorkerEnqueuePurgeCount(t, workerEnqueueCountCheck{
		fx: tenant.fx, orgID: otherOrgID, want: 0,
	})
}

func requireWorkerEnqueuePurgeCount(t *testing.T, check workerEnqueueCountCheck) {
	t.Helper()
	var count int
	err := withOrgRoleContext(check.fx.ctx, check.fx.db, "ibex_purge", check.orgID, func(tx *sql.Tx) error {
		return tx.QueryRowContext(check.fx.ctx,
			`SELECT count(org_id) FROM ibex_core.worker_enqueue_outbox`).Scan(&count)
	})
	if err != nil {
		t.Fatalf("purge-role count org %s: %v", check.orgID, err)
	}
	if count != check.want {
		t.Fatalf("purge-role org %s count=%d want %d", check.orgID, count, check.want)
	}
}

func requireWorkerEnqueueDuplicateRejected(
	t *testing.T, tenant workerEnqueueDBTenant, seed workerEnqueueSeed,
) {
	t.Helper()
	duplicate := seed
	duplicate.taskID = uuid.NewString()
	_, err := insertWorkerEnqueueRow(tenant.fx.ctx, tenant.fx.db, duplicate)
	if err == nil {
		t.Fatal("duplicate (org_id, agent_id, dedupe_key) succeeded, want 23505")
	}
	requireBudgetSQLState(t, err, "23505")
}

func requireWorkerEnqueueRejectedSeeds(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	for _, tc := range workerEnqueueBadSeedCases() {
		t.Run(tc.name, func(t *testing.T) {
			requireWorkerEnqueueBadSeedRejected(t, tenant, tc)
		})
	}
}

func requireWorkerEnqueueBadSeedRejected(
	t *testing.T, tenant workerEnqueueDBTenant, tc workerEnqueueSeedCase,
) {
	t.Helper()
	bad := workerEnqueueSeed{
		orgID: tenant.tenant.orgID, agentID: tenant.tenant.agentID,
		dedupeKey: "bad-" + uuid.NewString(),
	}
	tc.mutate(&bad)
	_, err := insertWorkerEnqueueRow(tenant.fx.ctx, tenant.fx.db, bad)
	requireBudgetSQLState(t, err, "23514")
}

func workerEnqueueBadSeedCases() []workerEnqueueSeedCase {
	return []workerEnqueueSeedCase{
		{"invalid request hash", func(s *workerEnqueueSeed) { s.requestHash = "not-a-hash" }},
		{"non-object payload", func(s *workerEnqueueSeed) { s.payload = `[]` }},
		{"oversized payload", func(s *workerEnqueueSeed) {
			s.payload = `{"x":"` + strings.Repeat("a", 1048576) + `"}`
		}},
		{"oversized dedupe key", func(s *workerEnqueueSeed) { s.dedupeKey = strings.Repeat("k", 257) }},
		{"invalid status", func(s *workerEnqueueSeed) { s.status = "acked" }},
		{"attempts too high", func(s *workerEnqueueSeed) { s.attempts = 9 }},
		{"attempts negative", func(s *workerEnqueueSeed) { s.attempts = -1 }},
		{"oversized last_error", func(s *workerEnqueueSeed) {
			s.lastError = sql.NullString{String: strings.Repeat("e", 257), Valid: true}
		}},
		{"in_flight without lease", func(s *workerEnqueueSeed) {
			s.status = "in_flight"
			s.lockedUntil = sql.NullTime{}
		}},
		{"pending with lease", func(s *workerEnqueueSeed) {
			s.status = "pending"
			s.lockedUntil = sql.NullTime{Time: time.Now().Add(time.Minute), Valid: true}
		}},
	}
}

func requireWorkerEnqueueEmptyKeyRejected(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	// Empty dedupe key needs a raw insert: the fixture helper fills an empty
	// dedupe_key with a generated default.
	_, err := tenant.fx.db.ExecContext(tenant.fx.ctx, `
		INSERT INTO ibex_core.worker_enqueue_outbox (
			task_id, org_id, agent_id, session_id, dedupe_key, request_hash, payload
		) VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, '', $5, '{}'::jsonb)`,
		uuid.NewString(), tenant.tenant.orgID, tenant.tenant.agentID, uuid.NewString(),
		strings.Repeat("a", 64))
	requireBudgetSQLState(t, err, "23514")
}

func requireWorkerEnqueueBoundariesAccepted(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	requireWorkerEnqueueKeyBoundary(t, tenant)
	requireWorkerEnqueueExactMiBPayload(t, tenant)
	requireWorkerEnqueueOversizedPayloadRejected(t, tenant)
}

func requireWorkerEnqueueKeyBoundary(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	boundary := workerEnqueueSeed{
		orgID: tenant.tenant.orgID, agentID: tenant.tenant.agentID,
		dedupeKey: strings.Repeat("k", 256),
		payload:   `{"ok":true}`,
		attempts:  8,
	}
	_, err := insertWorkerEnqueueRow(tenant.fx.ctx, tenant.fx.db, boundary)
	if err != nil {
		t.Fatalf("insert boundary row (256-char key, attempts 8): %v", err)
	}
}

func requireWorkerEnqueueExactMiBPayload(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	// Payload boundary: exactly 1 MiB of serialized JSONB is accepted; one byte
	// over is rejected by the CHECK constraint.
	exactMiBPayload := `{"x": "` + strings.Repeat("a", 1048567) + `"}`
	exactMiBID, err := insertWorkerEnqueueRow(tenant.fx.ctx, tenant.fx.db, workerEnqueueSeed{
		orgID: tenant.tenant.orgID, agentID: tenant.tenant.agentID,
		dedupeKey: "payload-1mib", payload: exactMiBPayload,
	})
	if err != nil {
		t.Fatalf("insert exact 1 MiB payload: %v", err)
	}
	var payloadBytes int
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if err := tenant.fx.db.QueryRowContext(tenant.fx.ctx, `
		SELECT octet_length(payload::text) FROM ibex_core.worker_enqueue_outbox
		 WHERE task_id = $1::uuid`, exactMiBID).Scan(&payloadBytes); err != nil {
		t.Fatalf("read exact payload bytes: %v", err)
	}
	if payloadBytes != 1048576 {
		t.Fatalf("exact payload byte length = %d, want 1048576", payloadBytes)
	}
}

func requireWorkerEnqueueOversizedPayloadRejected(t *testing.T, tenant workerEnqueueDBTenant) {
	t.Helper()
	_, err := insertWorkerEnqueueRow(tenant.fx.ctx, tenant.fx.db, workerEnqueueSeed{
		orgID: tenant.tenant.orgID, agentID: tenant.tenant.agentID,
		dedupeKey: "payload-1mib-plus-1",
		payload:   `{"x": "` + strings.Repeat("a", 1048568) + `"}`,
	})
	requireBudgetSQLState(t, err, "23514")
}
