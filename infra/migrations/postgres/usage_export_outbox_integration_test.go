//go:build integration

package postgres

import (
	"context"
	"database/sql"
	"strings"
	"testing"
)

const usageExportInsertSQL = `
	INSERT INTO ibex_core.usage_export_outbox (
		event_id, org_id, agent_id, request_id, provider, model,
		original_model, fallback_model, fallback_reason,
		input_tokens, output_tokens, total_tokens, estimated_cost_cents,
		rate_card_version, completeness, occurred_at
	) VALUES (
		$1::uuid, $2::uuid, $3::uuid, $4, 'openai', 'gpt-4o-mini',
		NULL, NULL, '', 10, 20, 30, 5,
		'1', 'partial', NOW()
	)`

type usageExportSeed struct {
	eventID, orgID, agentID, requestID string
}

func insertUsageExportFixture(
	ctx context.Context, t *testing.T, db *sql.DB, seed usageExportSeed,
) error {
	t.Helper()
	_, err := db.ExecContext(
		ctx, usageExportInsertSQL, seed.eventID, seed.orgID, seed.agentID, seed.requestID,
	)
	return err
}

func TestUsageExportOutbox_SchemaConstraintsAndRLS(t *testing.T) {
	ctx, db := setupBillingDB(t)
	orgA, orgB := seedTwoOrgsWithAgents(t, ctx, db)
	agentA := lookupAgentID(t, ctx, agentLookup{db: db, orgID: orgA, slug: "agent-a"})
	assertCoreTableRLS(t, ctx, coreTableRLSCheck{
		db: db, table: "usage_export_outbox",
		expect: coreTableRLSFlags{enabled: true, forced: true},
	})
	seedA := usageExportSeed{
		eventID: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", orgID: orgA,
		agentID: agentA, requestID: "usage-export-test",
	}
	if err := insertUsageExportFixture(ctx, t, db, seedA); err != nil {
		t.Fatalf("insert usage export row: %v", err)
	}
	var count int
	if err := withOrgRoleContext(ctx, db, "ibex_purge", orgA, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, `SELECT count(org_id) FROM ibex_core.usage_export_outbox`).Scan(&count)
	}); err != nil {
		t.Fatalf("purge-role count org A: %v", err)
	}
	if count != 1 {
		t.Fatalf("purge-role org A count=%d want 1", count)
	}
	if err := withOrgRoleContext(ctx, db, "ibex_purge", orgB, func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, `SELECT count(org_id) FROM ibex_core.usage_export_outbox`).Scan(&count)
	}); err != nil {
		t.Fatalf("purge-role count org B: %v", err)
	}
	if count != 0 {
		t.Fatalf("purge-role org B count=%d want 0 (RLS isolation)", count)
	}
	duplicate := usageExportSeed{
		eventID: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", orgID: orgA,
		agentID: agentA, requestID: seedA.requestID,
	}
	duplicateErr := insertUsageExportFixture(ctx, t, db, duplicate)
	requireBudgetSQLState(t, duplicateErr, "23505")
}

func TestUsageExportOutbox_CheckConstraints(t *testing.T) {
	ctx, db := setupBillingDB(t)
	orgA, _ := seedTwoOrgsWithAgents(t, ctx, db)
	agentA := lookupAgentID(t, ctx, agentLookup{db: db, orgID: orgA, slug: "agent-a"})
	badTotal := `
		INSERT INTO ibex_core.usage_export_outbox (
			event_id, org_id, agent_id, request_id, provider, model,
			input_tokens, output_tokens, total_tokens, estimated_cost_cents,
			rate_card_version, completeness, occurred_at
		) VALUES (
			'cccccccc-cccc-cccc-cccc-cccccccccccc', $1::uuid, $2::uuid,
			'usage-export-bad-total', 'openai', 'gpt-4o-mini',
			10, 20, 31, 5, '1', 'partial', NOW()
		)`
	_, err := db.ExecContext(ctx, badTotal, orgA, agentA)
	requireBudgetSQLState(t, err, "23514")
	badLease := `
		INSERT INTO ibex_core.usage_export_outbox (
			event_id, org_id, agent_id, request_id, provider, model,
			input_tokens, output_tokens, total_tokens, estimated_cost_cents,
			rate_card_version, completeness, occurred_at, status
		) VALUES (
			'dddddddd-dddd-dddd-dddd-dddddddddddd', $1::uuid, $2::uuid,
			'usage-export-bad-lease', 'openai', 'gpt-4o-mini',
			10, 20, 30, 5, '1', 'partial', NOW(), 'in_flight'
		)`
	_, err = db.ExecContext(ctx, badLease, orgA, agentA)
	requireBudgetSQLState(t, err, "23514")
}

// assertQueryZero scans one count query and requires zero.
func assertQueryZero(t *testing.T, db *sql.DB, query, label string) {
	t.Helper()
	var got int
	if err := db.QueryRowContext(context.Background(), query).Scan(&got); err != nil {
		t.Fatalf("query %s: %v", label, err)
	}
	if got != 0 {
		t.Fatalf("%s = %d, want 0", label, got)
	}
}

// downUntilOutboxGone steps down from the current head until 000081's down
// migration has run. One Down() call only unwinds the newest migration, and
// this test is about 000081, not about whichever migration is currently last.
func downUntilOutboxGone(t *testing.T, db *sql.DB) {
	t.Helper()
	for range 10 {
		var present sql.NullString
		if err := db.QueryRowContext(
			context.Background(),
			"SELECT to_regclass('ibex_core.usage_export_outbox')::text",
		).Scan(&present); err != nil {
			t.Fatalf("probe outbox table: %v", err)
		}
		if !present.Valid {
			return
		}
		if err := Down(testDSN()); err != nil {
			t.Fatalf("Down(): %v", err)
		}
	}
	t.Fatal("usage_export_outbox still present after 10 down steps")
}

func TestUsageExportOutbox_EmptyDownRemovesObjects(t *testing.T) {
	_, db := setupBillingDB(t)
	t.Cleanup(func() {
		resetSchema(t, db)
		if err := Up(testDSN()); err != nil {
			t.Errorf("restore migrated schema: %v", err)
		}
	})
	downUntilOutboxGone(t, db)
	assertQueryZero(t, db,
		`SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
		 WHERE n.nspname = 'ibex_core' AND c.relname = 'usage_export_outbox'`,
		"outbox table count")
	assertQueryZero(t, db, `
		SELECT count(*) FROM pg_proc p
		JOIN pg_namespace n ON n.oid = p.pronamespace
		WHERE n.nspname = 'ibex_core'
		  AND p.proname IN (
		    'usage_export_outbox_claim_pending',
		    'usage_export_outbox_begin_delivery',
		    'usage_export_outbox_ack_delivered',
		    'usage_export_outbox_mark_failure',
		    'usage_export_outbox_prune_poison'
		  )`, "outbox function count")
	assertQueryZero(t, db, `
		SELECT count(*) FROM information_schema.columns
		WHERE table_schema = 'ibex_core'
		  AND table_name = 'budget_reservations'
		  AND column_name IN ('provider', 'model', 'rate_card_version')`,
		"claim-time column count")
	assertQueryZero(t, db,
		`SELECT count(*) FROM pg_roles WHERE rolname = 'ibex_usage_export'`,
		"usage-export role count")
}

func TestUsageExportOutbox_MigrationDownRefusesWhileRowsExist(t *testing.T) {
	ctx, db := setupBillingDB(t)
	t.Cleanup(func() {
		resetSchema(t, db)
		if err := Up(testDSN()); err != nil {
			t.Errorf("restore migrated schema: %v", err)
		}
	})
	seed := usageExportSeed{
		eventID:   "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
		orgID:     "11111111-1111-1111-1111-111111111111",
		agentID:   "22222222-2222-2222-2222-222222222222",
		requestID: "usage-export-down-guard",
	}
	if err := insertUsageExportFixture(ctx, t, db, seed); err != nil {
		t.Fatalf("seed usage export row: %v", err)
	}
	// Down applies exactly one migration and later migrations sit above
	// 000081, so step down until the 000081 guard refuses.
	var err error
	for range 10 {
		if err = Down(testDSN()); err != nil {
			break
		}
	}
	if err == nil || !strings.Contains(err.Error(), "refusing destructive 000081 rollback") {
		t.Fatalf("Down() error = %v, want refusing destructive 000081 rollback", err)
	}
}
