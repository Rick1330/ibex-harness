//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"time"

	"github.com/google/uuid"
)

// workerEnqueueSeed is one outbox row the tests seed. Zero-value strings and
// timestamps resolve to valid defaults in insertWorkerEnqueueRow.
type workerEnqueueSeed struct {
	taskID, orgID, agentID, sessionID string
	dedupeKey, requestHash, payload   string
	status                            string
	attempts                          int
	availableAt, lockedUntil          sql.NullTime
	createdAt, updatedAt              sql.NullTime
	lastError                         sql.NullString
}

type workerEnqueueObserved struct {
	exists                            bool
	taskID, orgID, agentID, sessionID string
	dedupeKey, requestHash, payload   string
	status, lastError                 sql.NullString
	attempts                          int
	availableAt, lockedUntil          sql.NullTime
	createdAt, updatedAt              time.Time
}

type workerEnqueueClaimResult struct {
	taskID, orgID, agentID, sessionID string
	payload                           string
	attempts                          int
}

type workerEnqueueLookupRow struct {
	taskID, status, requestHash string
}

const insertWorkerEnqueueRowSQL = `
	INSERT INTO ibex_core.worker_enqueue_outbox (
		task_id, org_id, agent_id, session_id, dedupe_key, request_hash, payload,
		status, attempts, available_at, locked_until, last_error, created_at, updated_at
	) VALUES (
		$1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, $7::jsonb,
		$8, $9, COALESCE($10::timestamptz, NOW()), $11::timestamptz, $12,
		COALESCE($13::timestamptz, NOW()), COALESCE($14::timestamptz, NOW())
	)`

func nullableTimeArg(value sql.NullTime) any {
	if value.Valid {
		return value.Time
	}
	return nil
}

func nullableStringArg(value sql.NullString) any {
	if value.Valid {
		return value.String
	}
	return nil
}

func normalizeWorkerEnqueueSeed(seed workerEnqueueSeed) workerEnqueueSeed {
	if seed.taskID == "" {
		seed.taskID = uuid.NewString()
	}
	if seed.sessionID == "" {
		seed.sessionID = uuid.NewString()
	}
	if seed.dedupeKey == "" {
		seed.dedupeKey = "key-" + uuid.NewString()
	}
	if seed.requestHash == "" {
		seed.requestHash = strings.Repeat("a", 64)
	}
	if seed.payload == "" {
		seed.payload = `{}`
	}
	if seed.status == "" {
		seed.status = "pending"
	}
	return seed
}

func insertWorkerEnqueueRow(
	ctx context.Context, db *sql.DB, seed workerEnqueueSeed,
) (string, error) {
	seed = normalizeWorkerEnqueueSeed(seed)
	// nosemgrep: go_sql_rule-concat-sqli -- insertWorkerEnqueueRowSQL is a static literal with $1-$14 placeholders; every value is a bound argument.
	_, err := db.ExecContext(ctx, insertWorkerEnqueueRowSQL,
		seed.taskID, seed.orgID, seed.agentID, seed.sessionID, seed.dedupeKey,
		seed.requestHash, seed.payload, seed.status, seed.attempts,
		nullableTimeArg(seed.availableAt), nullableTimeArg(seed.lockedUntil),
		nullableStringArg(seed.lastError), nullableTimeArg(seed.createdAt),
		nullableTimeArg(seed.updatedAt),
	)
	return seed.taskID, err
}

func workerEnqueueMarkOrgDeleted(e *workerEnqueueEnv, orgID string) {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx, `
		UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`, orgID); err != nil {
		e.t.Fatalf("mark org %s deleted: %v", orgID, err)
	}
}

func workerEnqueueMarkOrgCancelled(e *workerEnqueueEnv, orgID string) {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx, `
		UPDATE ibex_core.organizations SET status = 'cancelled' WHERE id = $1::uuid`, orgID); err != nil {
		e.t.Fatalf("mark org %s cancelled: %v", orgID, err)
	}
}

func workerEnqueueInsertHold(e *workerEnqueueEnv, orgID string) {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx, `
		INSERT INTO ibex_core.legal_holds (org_id, scope, reason, set_by)
		VALUES ($1::uuid, 'org', 'outbox test hold', $2::uuid)`,
		orgID, uuid.NewString()); err != nil {
		e.t.Fatalf("insert legal hold for %s: %v", orgID, err)
	}
}

func workerEnqueueClearHold(e *workerEnqueueEnv, orgID string) {
	e.t.Helper()
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx, `
		UPDATE ibex_core.legal_holds SET cleared_at = NOW()
		 WHERE org_id = $1::uuid AND cleared_at IS NULL`, orgID); err != nil {
		e.t.Fatalf("clear legal hold for %s: %v", orgID, err)
	}
}
