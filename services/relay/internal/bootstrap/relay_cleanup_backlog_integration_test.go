//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"fmt"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

// requireCleanupBacklog asserts the relay's real PostgreSQL cleanup-backlog
// count against the expected value.
func (f *cleanupObligationFixture) requireCleanupBacklog(
	relay *evidenceoutbox.Relay, want int64, label string,
) {
	f.t.Helper()
	got, err := relay.CleanupBacklog(f.ctx)
	if err != nil {
		f.t.Fatalf("%s: CleanupBacklog: %v", label, err)
	}
	if got != want {
		f.t.Fatalf("%s: CleanupBacklog = %d, want %d", label, got, want)
	}
}

// persistFixtureRow persists one outbox row for an arbitrary tenant/agent
// binding and returns its outbox row ID.
func (f *cleanupObligationFixture) persistFixtureRow(
	orgID, agentID, sessionID uuid.UUID, label string,
) uuid.UUID {
	f.t.Helper()
	store, err := evidenceoutbox.NewStore(f.admin)
	if err != nil {
		f.t.Fatal(err)
	}
	persisted, err := store.PersistRun(f.ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		f.t.Fatalf("%s: persist run: %v", label, err)
	}
	return requireSingleOutboxID(f.t, persisted)
}

func flagCleanupPending(t *testing.T, admin *sql.DB, id uuid.UUID) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(), `
		UPDATE ibex_core.evidence_outbox
		SET projection_cleanup_pending = TRUE
		WHERE id = $1`, id); err != nil {
		t.Fatalf("flag cleanup pending id=%s: %v", id, err)
	}
}

// seedSameOrgOtherAgent inserts a second agent and session under orgID so a
// cleanup-backlog test can seed a row bound to an unlisted agent in an allowed
// organization.
func seedSameOrgOtherAgent(
	t *testing.T, admin *sql.DB, orgID uuid.UUID,
) (agentID, sessionID uuid.UUID) {
	t.Helper()
	var userID uuid.UUID
	if err := admin.QueryRowContext(context.Background(),
		`SELECT id FROM ibex_core.users WHERE org_id = $1 LIMIT 1`, orgID).Scan(&userID); err != nil {
		t.Fatalf("seed other agent user lookup: %v", err)
	}
	if err := admin.QueryRowContext(context.Background(),
		`INSERT INTO ibex_core.agents (org_id, created_by, name, slug)
		 VALUES ($1, $2, $3, $4) RETURNING id`,
		orgID, userID, "relay-test-agent-other", uuid.NewString()[:8]).Scan(&agentID); err != nil {
		t.Fatalf("seed other agent: %v", err)
	}
	if err := admin.QueryRowContext(context.Background(),
		`INSERT INTO ibex_core.sessions (org_id, agent_id, model, provider)
		 VALUES ($1, $2, 'gpt-4o', 'openai') RETURNING id`,
		orgID, agentID).Scan(&sessionID); err != nil {
		t.Fatalf("seed other agent session: %v", err)
	}
	return agentID, sessionID
}

// TestIntegration_RelayCleanupBacklogClearedOnDelivery drives the real
// PostgreSQL cleanup-backlog count through a pending-cleanup failure and a
// subsequent successful delivery.
func TestIntegration_RelayCleanupBacklogClearedOnDelivery(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-backlog-delivered")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, nil}}
	relay := f.newScriptedRelay(scripted, 2)

	f.requireCleanupBacklog(relay, 0, "initial")
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())
	f.requireCleanupBacklog(relay, 1, "after cleanup failure")

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1}, "deliver after cleanup")
	requireCleanupPending(t, f.admin, f.rowID, false)
	f.requireCleanupBacklog(relay, 0, "after delivery")
	f.requireCleanupBacklog(relay, 0, "after delivery repeat")
}

// TestIntegration_RelayCleanupBacklogClearedByTombstone verifies a tombstoned
// resource poisons the row and clears its cleanup-backlog obligation.
func TestIntegration_RelayCleanupBacklogClearedByTombstone(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-backlog-tombstone")
	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	tombstoneErr := fmt.Errorf("fence: %w", evidenceoutbox.ErrTombstonedResource)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, tombstoneErr}}
	relay := f.newScriptedRelay(scripted, 2)

	f.requireCleanupBacklog(relay, 0, "initial")
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())
	f.requireCleanupBacklog(relay, 1, "after cleanup failure")

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{Claimed: 1, Poisoned: 1}, "tombstoned")
	f.requirePoisonRow(poisonRowExpectation{
		attempts: 2, lastError: tombstoneErr.Error(), cleanup: false,
	})
	f.requireCleanupBacklog(relay, 0, "after tombstone")
}

// TestIntegration_RelayCleanupBacklogScopedToAllowlist verifies flagged rows
// outside the pinned relay allowlist (another tenant, and another agent in the
// same org) are excluded from CleanupBacklog and left untouched by the relay.
func TestIntegration_RelayCleanupBacklogScopedToAllowlist(t *testing.T) {
	f := newCleanupObligationFixture(t, "relay-backlog-allowlist")
	otherOrg, otherAgent, otherSession := relaytest.SeedOrgWithSession(t, f.admin, "relay-backlog-other")
	unlistedOrgRow := f.persistFixtureRow(otherOrg, otherAgent, otherSession, "other org")
	flagCleanupPending(t, f.admin, unlistedOrgRow)

	otherAgentSameOrg, otherSessionSameOrg := seedSameOrgOtherAgent(t, f.admin, f.orgID)
	unlistedAgentRow := f.persistFixtureRow(
		f.orgID, otherAgentSameOrg, otherSessionSameOrg, "same org other agent")
	flagCleanupPending(t, f.admin, unlistedAgentRow)

	cleanupErr := fmt.Errorf("clickhouse: %w", evidenceoutbox.ErrProjectionCleanupPending)
	scripted := &scriptedRelayDeliverer{errs: []error{cleanupErr, nil}}
	relay := f.newScriptedRelay(scripted, 2)

	f.requireCleanupBacklog(relay, 0, "initial unlisted only")
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{
		Claimed: 1, Failed: 1, CleanupPending: 1,
	}, "cleanup pending")
	f.requireFailedCleanupRow(1, cleanupErr.Error())
	f.requireCleanupBacklog(relay, 1, "allowed row flagged only")

	backdateOutboxAvailable(t, f.admin, f.rowID)
	f.requireBatch(relay, evidenceoutbox.RelayBatchResult{Claimed: 1, Delivered: 1}, "deliver after cleanup")
	f.requireCleanupBacklog(relay, 0, "after delivery")

	for _, id := range []uuid.UUID{unlistedOrgRow, unlistedAgentRow} {
		requireCleanupPending(t, f.admin, id, true)
		requireOutboxState(t, f.admin, id, outboxStateExpectation{status: "pending"})
	}
}
