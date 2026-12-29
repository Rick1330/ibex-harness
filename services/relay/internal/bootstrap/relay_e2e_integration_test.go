//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"os"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	ibexconfig "github.com/Rick1330/ibex-harness/packages/config"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	"github.com/Rick1330/ibex-harness/packages/logger"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
	"github.com/Rick1330/ibex-harness/services/relay/internal/relaytest"
	"github.com/google/uuid"
)

func fencedRunInput(orgID, agentID, sessionID uuid.UUID, version int64) evidenceoutbox.RunInput {
	fenceRef := relaytest.NewFence(sessionID, version)
	return evidenceoutbox.RunInput{
		OrgID:          orgID,
		AgentID:        &agentID,
		RequestID:      "req-" + uuid.NewString(),
		TraceID:        strings.ReplaceAll(uuid.NewString(), "-", ""),
		RootSpanID:     "1111111111111111",
		ModelID:        "gpt-4o",
		RedactionClass: evidenceoutbox.RedactionClassMetadata,
		TombstoneFence: &fenceRef,
		Producer: &evidenceoutbox.ProducerMetadata{
			Source: "relay-e2e", RedactionClass: evidenceoutbox.RedactionClassMetadata,
			RedactionProofVersion: "v1",
			ResourceType:          relayfence.SessionResourceType, ResourceID: sessionID.String(), ResourceVersion: version,
		},
	}
}

type recordingFencedDeliverer struct {
	checker *relayfence.SessionFenceChecker
	mu      sync.Mutex
	rows    []string
}

func (d *recordingFencedDeliverer) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, f evidenceoutbox.TombstoneFence) error {
	if err := d.checker.CheckFence(ctx, row.OrgID, f); err != nil {
		return err
	}
	d.mu.Lock()
	defer d.mu.Unlock()
	d.rows = append(d.rows, row.ID.String())
	return nil
}

func (d *recordingFencedDeliverer) delivered() []string {
	d.mu.Lock()
	defer d.mu.Unlock()
	return append([]string(nil), d.rows...)
}

func (d *recordingFencedDeliverer) reset() {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.rows = nil
}

type integrationFencedDeliverer struct {
	inner *recordingFencedDeliverer
}

func (d integrationFencedDeliverer) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	if row.TombstoneFence == nil {
		return errors.New("relay e2e: row is missing tombstone fence")
	}
	return d.inner.DeliverWithTombstoneFence(ctx, row, *row.TombstoneFence)
}

func (d integrationFencedDeliverer) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, f evidenceoutbox.TombstoneFence) error {
	return d.inner.DeliverWithTombstoneFence(ctx, row, f)
}

// relayHarness bundles the admin pool, the role-pinned relay pool, and the
// relay under test for the integration cases.
type relayHarness struct {
	admin    *sql.DB
	pinned   *sql.DB
	store    *evidenceoutbox.Store
	relay    *evidenceoutbox.Relay
	recorder *recordingFencedDeliverer
}

func relayAllowlist(orgID, agentID uuid.UUID) evidenceoutbox.RelayAllowlist {
	return evidenceoutbox.RelayAllowlist{
		OrgIDs:   []uuid.UUID{orgID},
		AgentIDs: []uuid.UUID{agentID},
	}
}

func newRelayHarness(t *testing.T, admin *sql.DB, allowlist evidenceoutbox.RelayAllowlist) *relayHarness {
	t.Helper()
	ctx := context.Background()
	pinned, err := relayfence.OpenDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })
	store, err := evidenceoutbox.NewStore(admin)
	if err != nil {
		t.Fatal(err)
	}
	checker, err := relayfence.NewSessionFenceChecker(pinned, ibexmetrics.NewRelay("test-relay"))
	if err != nil {
		t.Fatal(err)
	}
	recorder := &recordingFencedDeliverer{checker: checker}
	relay, err := evidenceoutbox.NewRelay(pinned, integrationFencedDeliverer{inner: recorder},
		evidenceoutbox.RelayConfig{BatchSize: 16, MaxAttempts: 3, Allowlist: allowlist})
	if err != nil {
		t.Fatal(err)
	}
	return &relayHarness{admin: admin, pinned: pinned, store: store, relay: relay, recorder: recorder}
}

func TestIntegration_OpenRelayDB_PinsRelayRole(t *testing.T) {
	_ = relaytest.OpenMigratedDB(t)
	ctx := context.Background()
	pinned, err := relayfence.OpenDB(ctx, relaytest.DSN(), 5*time.Second)
	if err != nil {
		t.Fatalf("OpenDB: %v", err)
	}
	t.Cleanup(func() { _ = pinned.Close() })

	var currentUser, sessionUser string
	if err := pinned.QueryRowContext(ctx, `SELECT current_user, session_user`).Scan(&currentUser, &sessionUser); err != nil {
		t.Fatal(err)
	}
	if currentUser != relayfence.RoleName {
		t.Fatalf("current_user: got %q want %q", currentUser, relayfence.RoleName)
	}
	if sessionUser == relayfence.RoleName {
		t.Fatal("helper login role must remain the session user")
	}

	var count int
	err = pinned.QueryRowContext(ctx, `SELECT COUNT(*) FROM ibex_core.sessions`).Scan(&count)
	if err == nil {
		t.Fatal("relay role must not read sessions directly")
	}

	var outcome string
	if err := pinned.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_check_session_fence($1, $2, $3)`,
		uuid.New(), uuid.New(), int64(1)).Scan(&outcome); err != nil {
		t.Fatalf("fence helper must be executable: %v", err)
	}
	if outcome != "not_found" {
		t.Fatalf("outcome: got %q want not_found", outcome)
	}
}

func TestIntegration_RelayDeliversFencedRowAndPoisonsTombstoned(t *testing.T) {
	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, "relay-e2e")
	ctx := context.Background()
	h := newRelayHarness(t, admin, relayAllowlist(orgID, agentID))

	persisted, err := h.store.PersistRun(ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		t.Fatalf("persist: %v", err)
	}
	if len(persisted.OutboxIDs) == 0 {
		t.Fatal("expected outbox rows")
	}
	batch, err := h.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("process: %v", err)
	}
	assertDelivered(t, batch, persisted.OutboxIDs, h.recorder)
	h.recorder.reset()

	relaytest.SoftDeleteSession(t, admin, sessionID)
	persisted2, err := h.store.PersistRun(ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		t.Fatalf("persist after tombstone: %v", err)
	}
	batch2, err := h.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("process after tombstone: %v", err)
	}
	assertPoisoned(t, batch2, persisted2.OutboxIDs, h.recorder)
	assertPoisonRows(t, admin, len(persisted2.OutboxIDs))
}

func assertDelivered(t *testing.T, batch evidenceoutbox.RelayBatchResult, ids []uuid.UUID, recorder *recordingFencedDeliverer) {
	t.Helper()
	if batch.Claimed != len(ids) || batch.Delivered != len(ids) {
		t.Fatalf("batch: %+v want claimed=delivered=%d", batch, len(ids))
	}
	if got := len(recorder.delivered()); got != len(ids) {
		t.Fatalf("delivered rows: got %d want %d", got, len(ids))
	}
}

func assertPoisoned(t *testing.T, batch evidenceoutbox.RelayBatchResult, ids []uuid.UUID, recorder *recordingFencedDeliverer) {
	t.Helper()
	if batch.Claimed != len(ids) || batch.Poisoned != len(ids) {
		t.Fatalf("tombstoned batch: %+v want claimed=poisoned=%d", batch, len(ids))
	}
	if got := len(recorder.delivered()); got != 0 {
		t.Fatalf("poisoned rows must not be delivered: got %d deliveries", got)
	}
}

func assertPoisonRows(t *testing.T, admin *sql.DB, want int) {
	t.Helper()
	var poisoned int
	if err := admin.QueryRowContext(context.Background(),
		`SELECT COUNT(*) FROM ibex_core.evidence_outbox WHERE delivery_status = 'poison'`).Scan(&poisoned); err != nil {
		t.Fatal(err)
	}
	if poisoned != want {
		t.Fatalf("poison rows: got %d want %d", poisoned, want)
	}
}

func TestIntegration_RecoverInFlightWithPinnedRole(t *testing.T) {
	admin := relaytest.OpenMigratedDB(t)
	orgID, agentID, sessionID := relaytest.SeedOrgWithSession(t, admin, "relay-recover")
	ctx := context.Background()
	h := newRelayHarness(t, admin, relayAllowlist(orgID, agentID))

	persisted, err := h.store.PersistRun(ctx, fencedRunInput(orgID, agentID, sessionID, 1))
	if err != nil {
		t.Fatalf("persist: %v", err)
	}
	forceInFlightForOrg(t, admin, orgID)

	recovered, err := h.relay.RecoverInFlight(ctx, time.Nanosecond)
	if err != nil {
		t.Fatalf("recover: %v", err)
	}
	if recovered != int64(len(persisted.OutboxIDs)) {
		t.Fatalf("recovered: got %d want %d", recovered, len(persisted.OutboxIDs))
	}
	batch, err := h.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("process: %v", err)
	}
	if batch.Delivered != len(persisted.OutboxIDs) {
		t.Fatalf("delivered after recover: got %d want %d", batch.Delivered, len(persisted.OutboxIDs))
	}
}

// relayRunTarget identifies the tenant subject a fenced run is persisted for.
type relayRunTarget struct {
	orgID     uuid.UUID
	agentID   uuid.UUID
	sessionID uuid.UUID
}

// persistFencedRun persists one fenced evidence run through the harness store.
func (h *relayHarness) persistFencedRun(
	t *testing.T, ctx context.Context, target relayRunTarget,
) evidenceoutbox.PersistResult {
	t.Helper()
	persisted, err := h.store.PersistRun(ctx,
		fencedRunInput(target.orgID, target.agentID, target.sessionID, 1))
	if err != nil {
		t.Fatalf("persist run for org %s: %v", target.orgID, err)
	}
	return persisted
}

// relayOutboxCounts is one organization's outbox row summary.
type relayOutboxCounts struct {
	total              int
	delivered          int
	pendingUnattempted int
}

func readOrgOutboxCounts(
	t *testing.T, ctx context.Context, admin *sql.DB, orgID uuid.UUID,
) relayOutboxCounts {
	t.Helper()
	var counts relayOutboxCounts
	err := admin.QueryRowContext(ctx, `
		SELECT COUNT(*),
		       COUNT(*) FILTER (WHERE delivery_status = 'delivered'),
		       COUNT(*) FILTER (WHERE delivery_status = 'pending' AND attempts = 0)
		FROM ibex_core.evidence_outbox WHERE org_id = $1`, orgID).
		Scan(&counts.total, &counts.delivered, &counts.pendingUnattempted)
	if err != nil {
		t.Fatalf("query outbox counts for org %s: %v", orgID, err)
	}
	return counts
}

func requireOutboxCounts(t *testing.T, got, want relayOutboxCounts) {
	t.Helper()
	if got != want {
		t.Fatalf("outbox counts = %+v, want %+v", got, want)
	}
}

// TestIntegration_RelayAllowlistBoundsClaimsAndDeliveries seeds two tenants,
// persists fenced runs for both, and configures the relay for org/agent A only.
// The batch must claim and deliver A's rows while leaving B's outbox rows
// pending with attempts still zero.
func TestIntegration_RelayAllowlistBoundsClaimsAndDeliveries(t *testing.T) {
	admin := relaytest.OpenMigratedDB(t)
	orgA, agentA, sessionA := relaytest.SeedOrgWithSession(t, admin, "relay-allowlist-a")
	orgB, agentB, sessionB := relaytest.SeedOrgWithSession(t, admin, "relay-allowlist-b")
	ctx := context.Background()
	h := newRelayHarness(t, admin, relayAllowlist(orgA, agentA))

	persistedA := h.persistFencedRun(t, ctx,
		relayRunTarget{orgID: orgA, agentID: agentA, sessionID: sessionA})
	persistedB := h.persistFencedRun(t, ctx,
		relayRunTarget{orgID: orgB, agentID: agentB, sessionID: sessionB})
	if len(persistedA.OutboxIDs) == 0 {
		t.Fatal("expected outbox rows for org A")
	}
	if len(persistedB.OutboxIDs) == 0 {
		t.Fatal("expected outbox rows for org B")
	}

	batch, err := h.relay.ProcessBatch(ctx)
	if err != nil {
		t.Fatalf("process: %v", err)
	}
	assertDelivered(t, batch, persistedA.OutboxIDs, h.recorder)

	requireOutboxCounts(t, readOrgOutboxCounts(t, ctx, admin, orgB), relayOutboxCounts{
		total:              len(persistedB.OutboxIDs),
		pendingUnattempted: len(persistedB.OutboxIDs),
	})
	requireOutboxCounts(t, readOrgOutboxCounts(t, ctx, admin, orgA), relayOutboxCounts{
		total:     len(persistedA.OutboxIDs),
		delivered: len(persistedA.OutboxIDs),
	})
}

// forceInFlightForOrg marks every outbox row for the org as an abandoned
// in-flight claim. The migrated schema is reset per test, so the org's rows are
// exactly those persisted by the test.
func forceInFlightForOrg(t *testing.T, admin *sql.DB, orgID uuid.UUID) {
	t.Helper()
	if _, err := admin.ExecContext(context.Background(),
		`UPDATE ibex_core.evidence_outbox SET delivery_status = 'in_flight', attempts = 1, claimed_at = NOW() - INTERVAL '1 hour' WHERE org_id = $1`,
		orgID); err != nil {
		t.Fatalf("force in-flight: %v", err)
	}
}

// TestIntegration_OpenRuntime_UnreachableClickHouseFailsClosed drives the real
// wiring (role-pinned pool + fence checker) against PostgreSQL and asserts it
// fails closed — and closes the pool — when the ClickHouse pilot sink is
// unreachable. The success path needs a live ClickHouse and is not covered here.
func TestIntegration_OpenRuntime_UnreachableClickHouseFailsClosed(t *testing.T) {
	_ = relaytest.OpenMigratedDB(t)
	orgIDs, agentIDs := testAllowedIDs()
	cfg := config.Config{
		PostgresDSN:      ibexconfig.Secret(relaytest.DSN()),
		ClickHouseDSN:    ibexconfig.Secret("clickhouse://ibex:ibex@127.0.0.1:1/ibex"),
		OperationTimeout: time.Second,
		AllowedOrgIDs:    orgIDs,
		AllowedAgentIDs:  agentIDs,
	}
	rt, err := openRuntime(context.Background(), cfg, ibexmetrics.NewRelay("test-relay"))
	if err == nil {
		_ = closeRuntime(rt)
		t.Fatal("unreachable clickhouse must fail closed")
	}
}

func testAllowedIDs() ([]uuid.UUID, []uuid.UUID) {
	return []uuid.UUID{uuid.MustParse("11111111-1111-4111-8111-111111111111")},
		[]uuid.UUID{uuid.MustParse("22222222-2222-4222-8222-222222222222")}
}

// relayConfig builds the connected-runtime configuration for the success-path
// cases: a long poll interval keeps the loop idle after its first cycle, and
// Port "0" binds an ephemeral health/metrics surface.
func relayConfig(t *testing.T) config.Config {
	t.Helper()
	orgIDs, agentIDs := testAllowedIDs()
	return config.Config{
		PostgresDSN:      ibexconfig.Secret(relaytest.DSN()),
		ClickHouseDSN:    ibexconfig.Secret(relaytest.ClickHouseDSN(t)),
		PollInterval:     time.Hour,
		BatchSize:        16,
		MaxAttempts:      3,
		RecoverAfter:     time.Minute,
		OperationTimeout: 5 * time.Second,
		ErrorBackoff:     time.Second,
		ShutdownTimeout:  10 * time.Second,
		Port:             "0",
		AllowedOrgIDs:    orgIDs,
		AllowedAgentIDs:  agentIDs,
	}
}

// TestIntegration_OpenRuntime_BuildsWithRealDependencies exercises the success
// path of the real wiring (role-pinned pool + fence checker + live ClickHouse
// sink + relay) and asserts closeRuntime releases both dependencies cleanly.
func TestIntegration_OpenRuntime_BuildsWithRealDependencies(t *testing.T) {
	_ = relaytest.OpenMigratedDB(t)
	rt, err := openRuntime(context.Background(), relayConfig(t), ibexmetrics.NewRelay("test-relay"))
	if err != nil {
		t.Fatalf("openRuntime: %v", err)
	}
	if rt.db == nil {
		t.Fatal("openRuntime must populate db")
	}
	if rt.sink == nil {
		t.Fatal("openRuntime must populate sink")
	}
	if rt.relay == nil {
		t.Fatal("openRuntime must populate relay")
	}
	if err := closeRuntime(rt); err != nil {
		t.Fatalf("closeRuntime: %v", err)
	}
}

// TestIntegration_ServeRelay_StartsAndDrainsCleanly drives the full process
// lifecycle against real dependencies: start the loop + HTTP surface, signal
// shutdown, and assert a clean exit code. This covers the connected serveRelay
// and closeRuntime success branches that unit fakes cannot reach.
func TestIntegration_ServeRelay_StartsAndDrainsCleanly(t *testing.T) {
	_ = relaytest.OpenMigratedDB(t)
	cfg := relayConfig(t)
	reg := ibexmetrics.NewRelay("relay-it")
	rt, err := openRuntime(context.Background(), cfg, reg)
	if err != nil {
		t.Fatalf("openRuntime: %v", err)
	}

	signalCh := make(chan os.Signal, 1)
	done := make(chan int, 1)
	go func() { done <- serveRelay(cfg, logger.Discard("relay-it"), reg, rt, signalCh) }()

	// Wait for the loop to complete at least one real recover/claim cycle before
	// signalling. A fixed sleep could let SIGTERM cancel the first cycle on a
	// slow runner while the exit-code check still passed; the batches counter
	// only has a series once a cycle has actually completed.
	waitFor(t, func() bool { return metricSeriesCount(t, reg, "ibex_relay_batches_total") > 0 })
	signalCh <- syscall.SIGTERM

	select {
	case code := <-done:
		if code != 0 {
			t.Fatalf("serveRelay exit code = %d, want 0", code)
		}
	case <-time.After(15 * time.Second):
		t.Fatal("serveRelay did not shut down within deadline")
	}
}
