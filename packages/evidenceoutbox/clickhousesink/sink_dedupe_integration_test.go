//go:build integration

package clickhousesink

import (
	"context"
	"fmt"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

// openDedupeIntegrationStore opens a real ClickHouse connection, skips when
// the store is unconfigured or unreachable, and truncates the projection table
// so each test starts from a clean ReplacingMergeTree state.
//
// This test mutates the shared ibex.evidence_events table and therefore must
// run serialized with `go test -p 1` alongside the relay integration tests.
func openDedupeIntegrationStore(t *testing.T) (context.Context, driver.Conn, func()) {
	t.Helper()
	dsn := os.Getenv("CLICKHOUSE_TEST_NATIVE_DSN")
	if dsn == "" {
		t.Skip("CLICKHOUSE_TEST_NATIVE_DSN is not set")
	}
	options, err := clickhouse.ParseDSN(dsn)
	if err != nil {
		t.Fatal(err)
	}
	conn, err := clickhouse.Open(options)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	if err := conn.Ping(ctx); err != nil {
		cancel()
		_ = conn.Close()
		t.Skipf("ClickHouse at CLICKHOUSE_TEST_NATIVE_DSN is unreachable: %v", err)
	}
	if err := conn.Exec(ctx, "TRUNCATE TABLE ibex.evidence_events"); err != nil {
		cancel()
		_ = conn.Close()
		t.Fatal(err)
	}
	return ctx, conn, func() {
		cancel()
		_ = conn.Close()
	}
}

type rawDedupeRow struct {
	orgID      uuid.UUID
	eventID    uuid.UUID
	seq        int64
	payload    string
	receivedAt time.Time
}

// dedupeStore bundles the shared ClickHouse context and connection so the
// dedupe assertions stay small and readable.
type dedupeStore struct {
	t    *testing.T
	ctx  context.Context
	conn driver.Conn
}

func newDedupeStore(t *testing.T, ctx context.Context, conn driver.Conn) dedupeStore {
	return dedupeStore{t: t, ctx: ctx, conn: conn}
}

func (s dedupeStore) insertRow(row rawDedupeRow, fence evidenceoutbox.TombstoneFence) {
	s.t.Helper()
	if err := s.conn.Exec(s.ctx, insertQuery,
		row.orgID, row.eventID, "req-1", row.seq,
		evidenceoutbox.SchemaVersion, evidenceoutbox.EventTypeRunCommitted,
		evidenceoutbox.RedactionClassMetadata, fence.ResourceType, fence.ResourceID,
		fence.ResourceVersion, row.payload, row.receivedAt); err != nil {
		s.t.Fatalf("insert raw projection for tenant %s: %v", row.orgID, err)
	}
}

type finalRowExpectation struct {
	orgID       uuid.UUID
	eventID     uuid.UUID
	seq         int64
	wantPayload string
}

func (s dedupeStore) assertFinalPayload(want finalRowExpectation) {
	s.t.Helper()
	var count uint64
	if err := s.conn.QueryRow(s.ctx,
		"SELECT count() FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?",
		want.orgID, want.eventID, want.seq).Scan(&count); err != nil {
		s.t.Fatal(err)
	}
	if count != 1 {
		s.t.Fatalf("tenant %s FINAL rows=%d want 1 (event=%s seq=%d)", want.orgID, count, want.eventID, want.seq)
	}
	var payload string
	if err := s.conn.QueryRow(s.ctx,
		"SELECT payload FROM ibex.evidence_events FINAL WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?",
		want.orgID, want.eventID, want.seq).Scan(&payload); err != nil {
		s.t.Fatal(err)
	}
	if payload != want.wantPayload {
		s.t.Fatalf("tenant %s FINAL payload=%q want %q", want.orgID, payload, want.wantPayload)
	}
}

func (s dedupeStore) optimizeFinal() {
	s.t.Helper()
	if err := s.conn.Exec(s.ctx, "OPTIMIZE TABLE ibex.evidence_events FINAL"); err != nil {
		s.t.Fatalf("optimize evidence_events: %v", err)
	}
}

func TestIntegration_FINALCollapsesDuplicatesWithTenantSeparation(t *testing.T) {
	ctx, conn, cleanup := openDedupeIntegrationStore(t)
	defer cleanup()
	store := newDedupeStore(t, ctx, conn)

	fence := evidenceoutbox.TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 1}
	eventID := uuid.New()
	tenantA := uuid.New()
	tenantB := uuid.New()
	const seq = int64(1)

	// Keep both tenant A versions in the same monthly partition and within TTL.
	now := time.Now().UTC()
	monthStart := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	older := monthStart.Add(time.Hour)
	newer := monthStart.Add(2 * time.Hour)

	const olderPayload = `{"marker":"older"}`
	const newerPayload = `{"marker":"newer"}`
	const tenantBPayload = `{"marker":"tenant-b"}`

	store.insertRow(rawDedupeRow{orgID: tenantA, eventID: eventID, seq: seq, payload: olderPayload, receivedAt: older}, fence)
	store.insertRow(rawDedupeRow{orgID: tenantA, eventID: eventID, seq: seq, payload: newerPayload, receivedAt: newer}, fence)
	store.insertRow(rawDedupeRow{orgID: tenantB, eventID: eventID, seq: seq, payload: tenantBPayload, receivedAt: older}, fence)

	store.optimizeFinal()

	store.assertFinalPayload(finalRowExpectation{orgID: tenantA, eventID: eventID, seq: seq, wantPayload: newerPayload})
	store.assertFinalPayload(finalRowExpectation{orgID: tenantB, eventID: eventID, seq: seq, wantPayload: tenantBPayload})
}

// scanBarrier holds every wrapped dedupe scan until the expected number of
// scans arrive, with a timeout and explicit release on error so a partial
// failure cannot deadlock the other delivery.
type scanBarrier struct {
	mu        sync.Mutex
	arrived   int
	expected  int
	timeout   time.Duration
	released  chan struct{}
	closeOnce sync.Once
}

func newScanBarrier(expected int, timeout time.Duration) *scanBarrier {
	return &scanBarrier{expected: expected, timeout: timeout, released: make(chan struct{})}
}

func (b *scanBarrier) arriveAndMaybeRelease() {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.arrived++
	if b.arrived >= b.expected {
		b.release()
	}
}

func (b *scanBarrier) release() {
	b.closeOnce.Do(func() { close(b.released) })
}

func (b *scanBarrier) wait() error {
	b.arriveAndMaybeRelease()
	timer := time.NewTimer(b.timeout)
	defer timer.Stop()
	select {
	case <-b.released:
		return nil
	case <-timer.C:
		b.release()
		return fmt.Errorf("dedupe scan barrier timed out after %s", b.timeout)
	}
}

// barrierConn wraps a real driver.Conn, pauses only dedupe count lookups after
// their scan completes, and counts projection INSERT attempts so the test can
// prove both concurrent deliveries reached the write path.
type barrierConn struct {
	driver.Conn
	barrier        *scanBarrier
	insertAttempts atomic.Int64
}

func (c *barrierConn) QueryRow(ctx context.Context, query string, args ...any) driver.Row {
	row := c.Conn.QueryRow(ctx, query, args...)
	if !isDedupeLookup(query) {
		return row
	}
	return &barrierRow{Row: row, barrier: c.barrier}
}

func (c *barrierConn) Exec(ctx context.Context, query string, args ...any) error {
	if isProjectionInsert(query) {
		c.insertAttempts.Add(1)
	}
	return c.Conn.Exec(ctx, query, args...)
}

func normalizeQuery(query string) string {
	return strings.Join(strings.Fields(strings.ToLower(query)), " ")
}

// isDedupeLookup recognizes only the plain dedupe count lookup and never
// FINAL queries, tolerating whitespace and case differences in the query text.
func isDedupeLookup(query string) bool {
	normalized := normalizeQuery(query)
	return strings.HasPrefix(normalized, "select count() from ibex.evidence_events ") &&
		!strings.Contains(normalized, "final")
}

func isProjectionInsert(query string) bool {
	return strings.HasPrefix(normalizeQuery(query), "insert into ibex.evidence_events ")
}

type barrierRow struct {
	driver.Row
	barrier *scanBarrier
}

func (r *barrierRow) Scan(dest ...any) error {
	if err := r.Row.Scan(dest...); err != nil {
		r.barrier.release()
		return err
	}
	return r.barrier.wait()
}

func TestIntegration_ConcurrentDuplicateDeliveryCollapsesPerTenant(t *testing.T) {
	ctx, conn, cleanup := openDedupeIntegrationStore(t)
	defer cleanup()
	store := newDedupeStore(t, ctx, conn)

	fence := evidenceoutbox.TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 1}
	eventID := uuid.New()
	tenantA := uuid.New()
	tenantB := uuid.New()
	const seq = int64(1)
	const payloadA = `{"marker":"tenant-a-delivered"}`
	const payloadB = `{"marker":"tenant-b-preexisting"}`

	store.insertRow(rawDedupeRow{orgID: tenantB, eventID: eventID, seq: seq, payload: payloadB, receivedAt: time.Now().UTC()}, fence)

	barrier := newScanBarrier(2, 5*time.Second)
	wrapped := &barrierConn{Conn: conn, barrier: barrier}
	sinkOne, err := New(wrapped, integrationFence{})
	if err != nil {
		t.Fatal(err)
	}
	sinkTwo, err := New(wrapped, integrationFence{})
	if err != nil {
		t.Fatal(err)
	}
	row := evidenceoutbox.OutboxRow{
		OrgID: tenantA, EventID: eventID, AggregateID: "req-1", AggregateSeq: seq,
		SchemaVersion: evidenceoutbox.SchemaVersion, EventType: evidenceoutbox.EventTypeRunCommitted,
		RedactionClass: evidenceoutbox.RedactionClassMetadata, Payload: []byte(payloadA),
	}

	var wg sync.WaitGroup
	errs := make([]error, 2)
	wg.Add(2)
	go func() {
		defer wg.Done()
		errs[0] = sinkOne.DeliverWithTombstoneFence(ctx, row, fence)
	}()
	go func() {
		defer wg.Done()
		errs[1] = sinkTwo.DeliverWithTombstoneFence(ctx, row, fence)
	}()
	wg.Wait()

	for i, err := range errs {
		if err != nil {
			t.Fatalf("delivery %d: %v", i, err)
		}
	}

	// Both deliveries passed the barrier after seeing zero rows, so both must
	// have executed an INSERT. Asserting the insert count proves concurrency
	// deterministically; raw ClickHouse row counts depend on merge timing.
	if got := wrapped.insertAttempts.Load(); got != 2 {
		t.Fatalf("projection insert attempts=%d want 2 (both concurrent deliveries must insert)", got)
	}

	store.optimizeFinal()

	store.assertFinalPayload(finalRowExpectation{orgID: tenantA, eventID: eventID, seq: seq, wantPayload: payloadA})
	store.assertFinalPayload(finalRowExpectation{orgID: tenantB, eventID: eventID, seq: seq, wantPayload: payloadB})
}
