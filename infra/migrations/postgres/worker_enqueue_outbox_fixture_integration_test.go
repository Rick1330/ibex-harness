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

// 000102 (ADR-0105) is the database surface of the durable worker-enqueue
// outbox: the table, its RLS policy and grants, the ibex_enqueue_dispatch
// capability role, the six bounded dispatch functions, and the replay lookup
// definer granted only to ibex_app.
const (
	workerEnqueueOutboxVersion = 102
	workerEnqueueDispatchRole  = "ibex_enqueue_dispatch"
)

var workerEnqueueRequestHash = strings.Repeat("a", 64)

// workerEnqueueEnv bundles the test fixture handles so helpers take one context
// argument instead of repeatedly passing t, ctx, and db.
type workerEnqueueEnv struct {
	t    *testing.T
	ctx  context.Context
	db   *sql.DB
	dsn  string
	head uint
}

func newWorkerEnqueueEnv(t *testing.T) *workerEnqueueEnv {
	t.Helper()
	body := newMigrationFixture(t, workerEnqueueOutboxVersion)
	return &workerEnqueueEnv{
		t: t, ctx: context.Background(), db: body.db, dsn: body.dsn, head: body.head,
	}
}

type workerEnqueueTenant struct {
	orgID, agentID string
}

type workerEnqueueOrgRequest struct {
	name, slug, email string
}

type workerEnqueueOrg struct {
	orgID, agentID string
}

func workerEnqueueSeedOrg(e *workerEnqueueEnv, label string) (string, string) {
	e.t.Helper()
	org, err := workerEnqueueCreateOrg(e, label)
	if err != nil {
		e.t.Fatalf("seed worker-enqueue org %s: %v", label, err)
	}
	return org.orgID, org.agentID
}

func workerEnqueueCreateOrg(e *workerEnqueueEnv, label string) (workerEnqueueOrg, error) {
	slug := label + "-" + uuid.NewString()[:8]
	request := workerEnqueueOrgRequest{
		name:  "Outbox " + label,
		slug:  slug,
		email: slug + "@example.com",
	}
	var org workerEnqueueOrg
	err := withServiceAccount(e.ctx, e.db, func(tx *sql.Tx) error {
		var createErr error
		org, createErr = workerEnqueueCreateOrgTx(e, tx, request)
		return createErr
	})
	return org, err
}

func workerEnqueueCreateOrgTx(
	e *workerEnqueueEnv, tx *sql.Tx, request workerEnqueueOrgRequest,
) (workerEnqueueOrg, error) {
	orgID, err := insertOrg(e.ctx, tx, request.name, request.slug)
	if err != nil {
		return workerEnqueueOrg{}, err
	}
	err = insertUserAndAgent(e.ctx, tx, orgID, userAgentSeed{
		email: request.email,
		name:  "Outbox User",
		agent: "Outbox Agent",
		slug:  request.slug,
	})
	if err != nil {
		return workerEnqueueOrg{}, err
	}
	var agentID string
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	err = tx.QueryRowContext(e.ctx, `
		SELECT id::text FROM ibex_core.agents
		WHERE org_id = $1::uuid AND slug = $2`, orgID, request.slug).Scan(&agentID)
	if err != nil {
		return workerEnqueueOrg{}, err
	}
	return workerEnqueueOrg{orgID: orgID, agentID: agentID}, nil
}

func workerEnqueueInsert(e *workerEnqueueEnv, seed workerEnqueueSeed) (string, error) {
	return insertWorkerEnqueueRow(e.ctx, e.db, seed)
}

func workerEnqueueMustInsert(e *workerEnqueueEnv, seed workerEnqueueSeed) string {
	e.t.Helper()
	taskID, err := workerEnqueueInsert(e, seed)
	if err != nil {
		e.t.Fatalf("insert worker-enqueue row: %v", err)
	}
	return taskID
}

func workerEnqueueRead(e *workerEnqueueEnv, taskID string) workerEnqueueObserved {
	e.t.Helper()
	var row workerEnqueueObserved
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	err := e.db.QueryRowContext(e.ctx, `
		SELECT task_id::text, org_id::text, agent_id::text, session_id::text,
		       dedupe_key, request_hash, payload::text, status, attempts,
		       available_at, locked_until, last_error, created_at, updated_at
		  FROM ibex_core.worker_enqueue_outbox
		 WHERE task_id = $1::uuid`, taskID).Scan(
		&row.taskID, &row.orgID, &row.agentID, &row.sessionID,
		&row.dedupeKey, &row.requestHash, &row.payload, &row.status, &row.attempts,
		&row.availableAt, &row.lockedUntil, &row.lastError, &row.createdAt, &row.updatedAt,
	)
	if err == sql.ErrNoRows {
		return workerEnqueueObserved{}
	}
	if err != nil {
		e.t.Fatalf("read worker-enqueue row %s: %v", taskID, err)
	}
	row.status.Valid = true
	row.exists = true
	return row
}

func workerEnqueueNow(e *workerEnqueueEnv) time.Time {
	e.t.Helper()
	return dbNow(e.t, e.ctx, e.db)
}

type workerEnqueueOrgState struct {
	name string
	mark func(*workerEnqueueEnv, string)
}

// workerEnqueueOrgStates covers the two inactive org transitions that every
// worker-enqueue surface must treat identically.
var workerEnqueueOrgStates = []workerEnqueueOrgState{
	{name: "deleted", mark: workerEnqueueMarkOrgDeleted},
	{name: "cancelled", mark: workerEnqueueMarkOrgCancelled},
}
