//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"fmt"
	"strings"
	"testing"
)

type workerEnqueueLookupRequest struct {
	gucOrgID  *string
	pOrgID    string
	agentID   string
	dedupeKey string
}

type workerEnqueueLookupCase struct {
	orgID     string
	agentID   string
	dedupeKey string
}

func (c workerEnqueueLookupCase) request(gucOrgID *string) workerEnqueueLookupRequest {
	return workerEnqueueLookupRequest{
		gucOrgID:  gucOrgID,
		pOrgID:    c.orgID,
		agentID:   c.agentID,
		dedupeKey: c.dedupeKey,
	}
}

type workerEnqueueLookupGate struct {
	name     string
	gucOrgID *string
}

func workerEnqueueSetAppRole(ctx context.Context, tx *sql.Tx) error {
	// nosemgrep: go_sql_rule-concat-sqli -- static allowlisted SET statement; no concatenation or formatting.
	if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
		return fmt.Errorf("set role ibex_app: %w", err)
	}
	return nil
}

func workerEnqueueSetAppGUC(ctx context.Context, tx *sql.Tx, gucOrgID *string) error {
	if gucOrgID == nil {
		return nil
	}
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	_, err := tx.ExecContext(ctx,
		`SELECT set_config('app.current_org_id', $1, true)`, *gucOrgID)
	return err
}

func workerEnqueueLookupRows(
	e *workerEnqueueEnv, tx *sql.Tx, request workerEnqueueLookupRequest,
) ([]string, []workerEnqueueLookupRow, error) {
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $N bind parameters; no concatenation or formatting.
	rows, err := tx.QueryContext(e.ctx, `
		SELECT * FROM ibex_core.worker_enqueue_outbox_lookup($1::uuid, $2::uuid, $3)`,
		request.pOrgID, request.agentID, request.dedupeKey)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	columns, err := rows.Columns()
	if err != nil {
		return nil, nil, err
	}
	out, err := scanWorkerEnqueueLookupRows(rows)
	if err != nil {
		return nil, nil, err
	}
	return columns, out, nil
}

func scanWorkerEnqueueLookupRows(rows *sql.Rows) ([]workerEnqueueLookupRow, error) {
	var out []workerEnqueueLookupRow
	for rows.Next() {
		var row workerEnqueueLookupRow
		if err := rows.Scan(&row.taskID, &row.status, &row.requestHash); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func (e *workerEnqueueEnv) lookupApp(
	request workerEnqueueLookupRequest,
) ([]string, []workerEnqueueLookupRow, error) {
	tx, err := e.db.BeginTx(e.ctx, nil)
	if err != nil {
		return nil, nil, err
	}
	defer func() { _ = tx.Rollback() }()
	if err := workerEnqueueSetAppRole(e.ctx, tx); err != nil {
		return nil, nil, err
	}
	if err := workerEnqueueSetAppGUC(e.ctx, tx, request.gucOrgID); err != nil {
		return nil, nil, err
	}
	columns, out, err := workerEnqueueLookupRows(e, tx, request)
	if err != nil {
		return nil, nil, err
	}
	return columns, out, tx.Commit()
}

func TestWorkerEnqueueOutbox_LookupDefiner(t *testing.T) {
	e := newWorkerEnqueueEnv(t)
	orgA, agentA := workerEnqueueSeedOrg(e, "lookup-a")
	orgB, agentB := workerEnqueueSeedOrg(e, "lookup-b")
	key := "lookup-key"
	hash := strings.Repeat("b", 64)
	taskID := workerEnqueueMustInsert(e, workerEnqueueSeed{
		orgID: orgA, agentID: agentA, dedupeKey: key, requestHash: hash,
		payload: `{"secret":"must-not-be-returned"}`, status: "failed",
	})
	gucA := orgA
	gucB := orgB
	fixture := workerEnqueueLookupCase{orgID: orgA, agentID: agentA, dedupeKey: key}
	columns, rows, err := e.lookupApp(fixture.request(&gucA))
	if err != nil {
		t.Fatalf("lookup as ibex_app: %v", err)
	}
	requireWorkerEnqueueLookupColumns(t, columns)
	requireWorkerEnqueueLookupRow(t, rows, workerEnqueueLookupRow{
		taskID: taskID, status: "failed", requestHash: hash,
	})
	requireWorkerEnqueueLookupGUCGates(t, e, workerEnqueueLookupGateFixture{
		fixture: fixture, gucB: &gucB,
	})
	crossTenant := workerEnqueueLookupRequest{
		gucOrgID: &gucB, pOrgID: orgB, agentID: agentB, dedupeKey: key,
	}
	requireWorkerEnqueueLookupOutcome(t, e, workerEnqueueLookupCheck{
		label: "lookup cross-tenant", request: crossTenant,
	})
	requireWorkerEnqueueLookupInactiveOrg(t, e, fixture, &gucA)
}

type workerEnqueueLookupGateFixture struct {
	fixture workerEnqueueLookupCase
	gucB    *string
}

func requireWorkerEnqueueLookupColumns(t *testing.T, columns []string) {
	t.Helper()
	want := []string{"task_id", "status", "request_hash"}
	if len(columns) != len(want) {
		t.Fatalf("lookup columns = %v, want %v", columns, want)
	}
	for i, column := range want {
		if columns[i] != column {
			t.Fatalf("lookup columns = %v, want %v", columns, want)
		}
	}
}

func requireWorkerEnqueueLookupRow(
	t *testing.T, rows []workerEnqueueLookupRow, want workerEnqueueLookupRow,
) {
	t.Helper()
	if len(rows) != 1 {
		t.Fatalf("lookup returned %d rows, want 1: %+v", len(rows), rows)
	}
	if rows[0] != want {
		t.Fatalf("lookup row = %+v, want %+v", rows[0], want)
	}
}

func requireWorkerEnqueueLookupGUCGates(
	t *testing.T, e *workerEnqueueEnv, gates workerEnqueueLookupGateFixture,
) {
	empty := ""
	malformed := "not-a-uuid"
	for _, gate := range []workerEnqueueLookupGate{
		{name: "mismatched org GUC", gucOrgID: gates.gucB},
		{name: "empty org GUC", gucOrgID: &empty},
		{name: "missing org GUC", gucOrgID: nil},
		{name: "malformed org GUC", gucOrgID: &malformed},
	} {
		t.Run(gate.name, func(t *testing.T) {
			requireWorkerEnqueueLookupOutcome(t, e, workerEnqueueLookupCheck{
				label: "lookup " + gate.name, request: gates.fixture.request(gate.gucOrgID),
				sqlState: "42501",
			})
		})
	}
}

type workerEnqueueLookupCheck struct {
	label    string
	request  workerEnqueueLookupRequest
	sqlState string
}

func requireWorkerEnqueueLookupOutcome(
	t *testing.T, e *workerEnqueueEnv, check workerEnqueueLookupCheck,
) {
	t.Helper()
	_, rows, err := e.lookupApp(check.request)
	if check.sqlState != "" {
		requireSQLState(t, err, check.sqlState, check.label)
	} else if err != nil {
		t.Fatalf("%s: %v", check.label, err)
	}
	if len(rows) != 0 {
		t.Fatalf("%s returned %d rows, want 0", check.label, len(rows))
	}
}

func requireWorkerEnqueueLookupInactiveOrg(
	t *testing.T, e *workerEnqueueEnv, fixture workerEnqueueLookupCase, guc *string,
) {
	t.Helper()
	workerEnqueueMarkOrgDeleted(e, fixture.orgID)
	requireWorkerEnqueueLookupOutcome(t, e, workerEnqueueLookupCheck{
		label: "lookup deleted org", request: fixture.request(guc),
	})
	// nosemgrep: go_sql_rule-concat-sqli -- static SQL literal with $1 bind parameter; no concatenation or formatting.
	if _, err := e.db.ExecContext(e.ctx, `
		UPDATE ibex_core.organizations SET deleted_at = NULL, status = 'cancelled'
		 WHERE id = $1::uuid`, fixture.orgID); err != nil {
		t.Fatalf("mark org cancelled: %v", err)
	}
	requireWorkerEnqueueLookupOutcome(t, e, workerEnqueueLookupCheck{
		label: "lookup cancelled org", request: fixture.request(guc),
	})
}
