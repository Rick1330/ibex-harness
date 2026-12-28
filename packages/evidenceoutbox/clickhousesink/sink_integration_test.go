//go:build integration

package clickhousesink

import (
	"context"
	"errors"
	"os"
	"sync"
	"testing"
	"time"

	clickhouse "github.com/ClickHouse/clickhouse-go/v2"
	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

type integrationFence struct{}

func (integrationFence) CheckFence(context.Context, uuid.UUID, evidenceoutbox.TombstoneFence) error {
	return nil
}

type mutableFence struct {
	mu  sync.Mutex
	err error
}

func (f *mutableFence) CheckFence(context.Context, uuid.UUID, evidenceoutbox.TombstoneFence) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.err
}

func (f *mutableFence) setError(err error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.err = err
}

func TestIntegration_DeliverDedupesPerTenant(t *testing.T) {
	ctx, conn, sink, cleanup := openIntegrationSink(t)
	defer cleanup()

	fence := evidenceoutbox.TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 1}
	event := uuid.New()
	row := integrationRow(event)
	deliverIntegrationRows(t, ctx, integrationDelivery{sink: sink, row: row, fence: fence})
	assertIntegrationTenantRows(t, ctx, conn, event)
}

func TestIntegration_DeliverCompensatesExactKeyAfterFenceFlipsToTombstone(t *testing.T) {
	ctx, conn, _, cleanup := openIntegrationSink(t)
	defer cleanup()

	fences := &mutableFence{}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	fence := evidenceoutbox.TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 1}
	row := integrationRow(uuid.New())

	if err := sink.DeliverWithTombstoneFence(ctx, row, fence); err != nil {
		t.Fatalf("initial delivery: %v", err)
	}
	assertIntegrationExactKeyCount(t, ctx, exactKeyCount{conn: conn, row: row, want: 1})

	// A second tenant with the same event identity must survive compensation for
	// the first: ClickHouse has no RLS, so the org predicate is the boundary.
	otherTenant := row
	otherTenant.OrgID = uuid.New()
	insertIntegrationProjection(t, ctx, integrationProjection{conn: conn, row: otherTenant, fence: fence})
	assertIntegrationExactKeyCount(t, ctx, exactKeyCount{conn: conn, row: otherTenant, want: 1})

	// Flip the mutable fence to terminal tombstone before redelivery.
	fences.setError(evidenceoutbox.ErrTombstonedResource)

	err = sink.DeliverWithTombstoneFence(ctx, row, fence)
	if !errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("second delivery err=%v want ErrTombstonedResource", err)
	}
	assertIntegrationExactKeyCount(t, ctx, exactKeyCount{conn: conn, row: row, want: 0})
	assertIntegrationExactKeyCount(t, ctx, exactKeyCount{conn: conn, row: otherTenant, want: 1})
}

// integrationProjection is one direct projection write for a staged tenant row.
type integrationProjection struct {
	conn  driver.Conn
	row   evidenceoutbox.OutboxRow
	fence evidenceoutbox.TombstoneFence
}

// insertIntegrationProjection writes one projection row directly so a test can
// stage another tenant's row with the same event identity.
func insertIntegrationProjection(t *testing.T, ctx context.Context, p integrationProjection) {
	t.Helper()
	if err := p.conn.Exec(ctx, insertQuery,
		p.row.OrgID, p.row.EventID, p.row.AggregateID, p.row.AggregateSeq, p.row.SchemaVersion,
		p.row.EventType, p.row.RedactionClass, p.fence.ResourceType, p.fence.ResourceID,
		p.fence.ResourceVersion, string(p.row.Payload), time.Now().UTC()); err != nil {
		t.Fatalf("insert projection for tenant %s: %v", p.row.OrgID, err)
	}
}

func openIntegrationSink(t *testing.T) (context.Context, driver.Conn, *Sink, func()) {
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
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	if err := conn.Exec(ctx, "TRUNCATE TABLE ibex.evidence_events"); err != nil {
		cancel()
		_ = conn.Close()
		t.Fatal(err)
	}
	sink, err := New(conn, integrationFence{})
	if err != nil {
		cancel()
		_ = conn.Close()
		t.Fatal(err)
	}
	return ctx, conn, sink, func() {
		cancel()
		_ = sink.Close()
	}
}

func integrationRow(event uuid.UUID) evidenceoutbox.OutboxRow {
	return evidenceoutbox.OutboxRow{
		OrgID: uuid.New(), EventID: event, AggregateID: "req-1", AggregateSeq: 1,
		SchemaVersion: evidenceoutbox.SchemaVersion, EventType: evidenceoutbox.EventTypeRunCommitted,
		RedactionClass: evidenceoutbox.RedactionClassMetadata, Payload: []byte(`{"redaction_class":"metadata"}`),
	}
}

type integrationDelivery struct {
	sink  *Sink
	row   evidenceoutbox.OutboxRow
	fence evidenceoutbox.TombstoneFence
}

func deliverIntegrationRows(t *testing.T, ctx context.Context, delivery integrationDelivery) {
	t.Helper()
	if err := delivery.sink.DeliverWithTombstoneFence(ctx, delivery.row, delivery.fence); err != nil {
		t.Fatal(err)
	}
	if err := delivery.sink.DeliverWithTombstoneFence(ctx, delivery.row, delivery.fence); err != nil {
		t.Fatal(err)
	}
	delivery.row.OrgID = uuid.New()
	if err := delivery.sink.DeliverWithTombstoneFence(ctx, delivery.row, delivery.fence); err != nil {
		t.Fatal(err)
	}
}

func assertIntegrationTenantRows(t *testing.T, ctx context.Context, conn driver.Conn, event uuid.UUID) {
	t.Helper()
	var count uint64
	if err := conn.QueryRow(ctx, "SELECT count() FROM ibex.evidence_events WHERE event_id = ?", event).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 2 {
		t.Fatalf("event rows=%d want two tenant-scoped rows", count)
	}
}

// exactKeyCount is one exact-key row-count probe against the projection table.
type exactKeyCount struct {
	conn driver.Conn
	row  evidenceoutbox.OutboxRow
	want uint64
}

func assertIntegrationExactKeyCount(t *testing.T, ctx context.Context, probe exactKeyCount) {
	t.Helper()
	const query = "SELECT count() FROM ibex.evidence_events WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?"
	deadline := time.Now().Add(5 * time.Second)
	var last uint64
	for {
		if err := probe.conn.QueryRow(ctx, query, probe.row.OrgID, probe.row.EventID, probe.row.AggregateSeq).Scan(&last); err != nil {
			t.Fatal(err)
		}
		if last == probe.want {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("exact-key rows=%d want %d after compensation", last, probe.want)
		}
		time.Sleep(50 * time.Millisecond)
	}
}
