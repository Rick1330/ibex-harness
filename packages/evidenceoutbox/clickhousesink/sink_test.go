package clickhousesink

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/ClickHouse/clickhouse-go/v2/lib/driver"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

type fakeRow struct {
	count uint64
	err   error
}

func (r fakeRow) Scan(dest ...any) error {
	if r.err != nil {
		return r.err
	}
	*dest[0].(*uint64) = r.count
	return nil
}

func (r fakeRow) Err() error { return r.err }

func (r fakeRow) ScanStruct(any) error { return r.err }

type fakeExec struct {
	query string
	args  []any
	err   error
}

type fakeConn struct {
	count      uint64
	err        error
	exec       int
	execs      []fakeExec
	execErrs   []error
	query      string
	queryCount int
	args       []any
}

func (c *fakeConn) QueryRow(_ context.Context, query string, args ...any) driver.Row {
	c.query, c.args = query, args
	c.queryCount++
	return fakeRow{count: c.count, err: c.err}
}

func (c *fakeConn) Exec(_ context.Context, query string, args ...any) error {
	c.exec++
	c.args = args
	err := c.err
	if len(c.execErrs) > 0 {
		if idx := c.exec - 1; idx < len(c.execErrs) {
			err = c.execErrs[idx]
		} else {
			err = nil
		}
	}
	c.execs = append(c.execs, fakeExec{query: query, args: args, err: err})
	return err
}

func (c *fakeConn) Ping(context.Context) error { return c.err }

func (c *fakeConn) Close() error { return nil }

type fakeFence struct{ err error }

func (f fakeFence) CheckFence(context.Context, uuid.UUID, evidenceoutbox.TombstoneFence) error {
	return f.err
}

type scriptedFence struct {
	errs   []error
	calls  int
	orgIDs []uuid.UUID
	fences []evidenceoutbox.TombstoneFence
}

func (f *scriptedFence) CheckFence(_ context.Context, orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) error {
	f.orgIDs = append(f.orgIDs, orgID)
	f.fences = append(f.fences, fence)
	var err error
	if f.calls < len(f.errs) {
		err = f.errs[f.calls]
	}
	f.calls++
	return err
}

func TestNewRequiresAuthoritativeFenceChecker(t *testing.T) {
	if _, err := New(&fakeConn{}, nil); err == nil {
		t.Fatal("expected fence checker requirement")
	}
}

func TestPingReportsConnectionError(t *testing.T) {
	sink, err := New(&fakeConn{}, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	if err := sink.Ping(context.Background()); err != nil {
		t.Fatalf("healthy ping: %v", err)
	}
	down, err := New(&fakeConn{err: errors.New("clickhouse unavailable")}, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	if err := down.Ping(context.Background()); err == nil {
		t.Fatal("expected ping error")
	}
}

func TestDeliverDeduplicatesWithinTenant(t *testing.T) {
	conn := &fakeConn{count: 1}
	sink, err := New(conn, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	row := testRow()
	if err := sink.DeliverWithTombstoneFence(context.Background(), row, testFence()); err != nil {
		t.Fatal(err)
	}
	if conn.exec != 0 {
		t.Fatalf("duplicate was inserted: %d", conn.exec)
	}
	if !strings.Contains(conn.query, "org_id = ?") {
		t.Fatalf("dedupe query lost tenant predicate: %s", conn.query)
	}
}

func TestDeliverChecksFenceBeforeProjection(t *testing.T) {
	conn := &fakeConn{}
	authorityErr := errors.New("authority unavailable")
	sink, err := New(conn, fakeFence{err: authorityErr})
	if err != nil {
		t.Fatal(err)
	}
	err = sink.DeliverWithTombstoneFence(context.Background(), testRow(), testFence())
	if err == nil {
		t.Fatal("expected authoritative fence failure")
	}
	if !errors.Is(err, authorityErr) {
		t.Fatalf("err=%v want wrapped authority error", err)
	}
	if errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("transient fence error matched tombstone: %v", err)
	}
	if conn.exec != 0 {
		t.Fatal("projection ran after fence failure")
	}
	if conn.queryCount != 0 {
		t.Fatalf("dedupe lookup ran after fence failure: %d", conn.queryCount)
	}
}

func TestDeliverInsertsValidatedProjection(t *testing.T) {
	conn := &fakeConn{}
	fences := &scriptedFence{}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	row := testRow()
	fence := testFence()
	if err := sink.DeliverWithTombstoneFence(context.Background(), row, fence); err != nil {
		t.Fatal(err)
	}
	if conn.exec != 1 {
		t.Fatalf("exec=%d want 1", conn.exec)
	}
	assertInsertExec(t, conn.execs[0], row, fence)
	assertNoCompensation(t, conn)
	if fences.calls != 2 {
		t.Fatalf("fence checks=%d want pre-check and post-check", fences.calls)
	}
	for i, orgID := range fences.orgIDs {
		if orgID != row.OrgID {
			t.Fatalf("fence check %d org=%s want %s", i, orgID, row.OrgID)
		}
		if fences.fences[i] != fence {
			t.Fatalf("fence check %d fence=%+v want %+v", i, fences.fences[i], fence)
		}
	}
}

type delivery struct {
	row   evidenceoutbox.OutboxRow
	fence evidenceoutbox.TombstoneFence
}

type compensationCase struct {
	name        string
	dedupeCount uint64
	fenceErrs   []error
	wantQueries int
	wantExecs   []string
}

func TestDeliverTombstoneCompensates(t *testing.T) {
	cases := []compensationCase{
		{
			name:        "pre-check tombstone compensates without insert",
			fenceErrs:   []error{fmt.Errorf("fence: %w", evidenceoutbox.ErrTombstonedResource)},
			wantQueries: 0,
			wantExecs:   []string{deleteProjectionQuery},
		},
		{
			name:        "post-insert tombstone compensates exact key",
			fenceErrs:   []error{nil, evidenceoutbox.ErrTombstonedResource},
			wantQueries: 1,
			wantExecs:   []string{insertQuery, deleteProjectionQuery},
		},
		{
			name:        "dedupe hit post-check tombstone compensates",
			dedupeCount: 1,
			fenceErrs:   []error{nil, evidenceoutbox.ErrTombstonedResource},
			wantQueries: 1,
			wantExecs:   []string{deleteProjectionQuery},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			assertTombstoneCompensation(t, tc)
		})
	}
}

func assertTombstoneCompensation(t *testing.T, tc compensationCase) {
	t.Helper()
	conn := &fakeConn{count: tc.dedupeCount}
	fences := &scriptedFence{errs: tc.fenceErrs}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	d := delivery{row: testRow(), fence: testFence()}
	err = sink.DeliverWithTombstoneFence(context.Background(), d.row, d.fence)
	if !errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("err=%v want ErrTombstonedResource", err)
	}
	if fences.calls != len(tc.fenceErrs) {
		t.Fatalf("fence checks=%d want %d", fences.calls, len(tc.fenceErrs))
	}
	if conn.queryCount != tc.wantQueries {
		t.Fatalf("dedupe lookups=%d want %d", conn.queryCount, tc.wantQueries)
	}
	assertExecSequence(t, conn, tc.wantExecs, d)
}

func assertExecSequence(t *testing.T, conn *fakeConn, want []string, d delivery) {
	t.Helper()
	if len(conn.execs) != len(want) {
		t.Fatalf("execs=%d want %d", len(conn.execs), len(want))
	}
	for i, query := range want {
		switch query {
		case insertQuery:
			assertInsertExec(t, conn.execs[i], d.row, d.fence)
		case deleteProjectionQuery:
			assertCompensationExec(t, conn.execs[i], d.row)
		default:
			t.Fatalf("exec %d query=%q is not an expected mutation", i, conn.execs[i].query)
		}
	}
}

func TestDeliverPostCheckTransientErrorDoesNotCompensate(t *testing.T) {
	conn := &fakeConn{}
	transient := errors.New("authority unavailable")
	fences := &scriptedFence{errs: []error{nil, transient}}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	row := testRow()
	err = sink.DeliverWithTombstoneFence(context.Background(), row, testFence())
	if err == nil {
		t.Fatal("expected post-check error")
	}
	if errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("transient post-check error matched tombstone: %v", err)
	}
	if !errors.Is(err, transient) {
		t.Fatalf("err=%v want wrapped transient error", err)
	}
	if len(conn.execs) != 1 {
		t.Fatalf("execs=%d want insert only", len(conn.execs))
	}
	assertInsertExec(t, conn.execs[0], row, testFence())
	assertNoCompensation(t, conn)
}

type failedCompensation struct {
	conn        *fakeConn
	fences      *scriptedFence
	sink        *Sink
	row         evidenceoutbox.OutboxRow
	fence       evidenceoutbox.TombstoneFence
	mutationErr error
	err         error
}

func newFailedCompensation(t *testing.T) failedCompensation {
	t.Helper()
	mutationErr := errors.New("clickhouse mutation failed")
	f := failedCompensation{
		conn:        &fakeConn{execErrs: []error{nil, mutationErr}},
		fences:      &scriptedFence{errs: []error{nil, evidenceoutbox.ErrTombstonedResource}},
		row:         testRow(),
		fence:       testFence(),
		mutationErr: mutationErr,
	}
	sink, err := New(f.conn, f.fences)
	if err != nil {
		t.Fatal(err)
	}
	f.sink = sink
	f.err = sink.DeliverWithTombstoneFence(context.Background(), f.row, f.fence)
	return f
}

func TestDeliverCompensationFailureIsRetryable(t *testing.T) {
	f := newFailedCompensation(t)
	assertRetryableCompensationError(t, f.err, f.mutationErr)
	if len(f.conn.execs) != 2 {
		t.Fatalf("execs=%d want insert then failed compensation", len(f.conn.execs))
	}
	assertInsertExec(t, f.conn.execs[0], f.row, f.fence)
	assertFailedCompensationExec(t, f.conn.execs[1])
}

func TestDeliverCleanupRetriedAfterFailedCompensation(t *testing.T) {
	f := newFailedCompensation(t)
	if f.err == nil {
		t.Fatal("expected compensation failure")
	}
	// Retry sees the terminal tombstone at pre-check and re-runs exact-key cleanup.
	f.conn.execErrs = nil
	f.fences.calls = 0
	f.fences.errs = []error{evidenceoutbox.ErrTombstonedResource}
	err := f.sink.DeliverWithTombstoneFence(context.Background(), f.row, f.fence)
	if !errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("retry err=%v want ErrTombstonedResource after compensation succeeds", err)
	}
	if len(f.conn.execs) != 3 {
		t.Fatalf("execs=%d want insert, failed compensation, retried compensation", len(f.conn.execs))
	}
	assertCompensationExec(t, f.conn.execs[2], f.row)
}

func assertRetryableCompensationError(t *testing.T, err, mutationErr error) {
	t.Helper()
	if err == nil {
		t.Fatal("expected compensation failure")
	}
	if errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("compensation failure matched tombstone and would dead-letter: %v", err)
	}
	if !errors.Is(err, evidenceoutbox.ErrProjectionCleanupPending) {
		t.Fatalf("err=%v want ErrProjectionCleanupPending so the relay keeps retrying", err)
	}
	if !errors.Is(err, mutationErr) {
		t.Fatalf("err=%v want wrapped mutation error", err)
	}
	if !strings.Contains(err.Error(), "retryable") {
		t.Fatalf("err=%v want retryable context", err)
	}
}

func assertFailedCompensationExec(t *testing.T, exec fakeExec) {
	t.Helper()
	if exec.query != deleteProjectionQuery {
		t.Fatalf("failed cleanup query=%q want compensation mutation", exec.query)
	}
	if exec.err == nil {
		t.Fatal("failed compensation exec recorded no error")
	}
}

func TestDeliverPreCheckTombstoneCompensationFailureIsRetryable(t *testing.T) {
	mutationErr := errors.New("clickhouse mutation failed")
	conn := &fakeConn{execErrs: []error{mutationErr}}
	fences := &scriptedFence{errs: []error{evidenceoutbox.ErrTombstonedResource}}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	row := testRow()
	err = sink.DeliverWithTombstoneFence(context.Background(), row, testFence())
	if err == nil {
		t.Fatal("expected compensation failure")
	}
	if errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("compensation failure matched tombstone: %v", err)
	}
	if !errors.Is(err, evidenceoutbox.ErrProjectionCleanupPending) {
		t.Fatalf("err=%v want ErrProjectionCleanupPending", err)
	}
	if !errors.Is(err, mutationErr) {
		t.Fatalf("err=%v want wrapped mutation error", err)
	}
	if len(conn.execs) != 1 {
		t.Fatalf("execs=%d want failed compensation only", len(conn.execs))
	}
	if conn.execs[0].query != deleteProjectionQuery {
		t.Fatalf("cleanup query=%q want compensation mutation", conn.execs[0].query)
	}
}

func TestCompensationUsesExactKeyPlaceholdersAndBoundArgs(t *testing.T) {
	const wantPredicate = "WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?"
	if !strings.Contains(deleteProjectionQuery, wantPredicate) {
		t.Fatalf("compensation query missing exact-key predicate: %s", deleteProjectionQuery)
	}
	if !strings.Contains(deleteProjectionQuery, "ALTER TABLE ibex.evidence_events DELETE") {
		t.Fatalf("compensation query is not a delete mutation: %s", deleteProjectionQuery)
	}
	if !strings.Contains(deleteProjectionQuery, "SETTINGS mutations_sync = 1") {
		t.Fatalf("compensation query missing synchronous mutation setting: %s", deleteProjectionQuery)
	}
	if strings.Count(deleteProjectionQuery, "?") != 3 {
		t.Fatalf("compensation query placeholders=%d want 3", strings.Count(deleteProjectionQuery, "?"))
	}

	conn := &fakeConn{}
	fences := &scriptedFence{errs: []error{evidenceoutbox.ErrTombstonedResource}}
	sink, err := New(conn, fences)
	if err != nil {
		t.Fatal(err)
	}
	row := testRow()
	if err := sink.DeliverWithTombstoneFence(context.Background(), row, testFence()); !errors.Is(err, evidenceoutbox.ErrTombstonedResource) {
		t.Fatalf("err=%v want ErrTombstonedResource", err)
	}
	if len(conn.execs) != 1 {
		t.Fatalf("execs=%d want 1", len(conn.execs))
	}
	assertCompensationExec(t, conn.execs[0], row)
}

func TestLiveProjectionIsNeverDeleted(t *testing.T) {
	conn := &fakeConn{count: 1}
	sink, err := New(conn, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	if err := sink.DeliverWithTombstoneFence(context.Background(), testRow(), testFence()); err != nil {
		t.Fatal(err)
	}
	assertNoCompensation(t, conn)

	conn = &fakeConn{}
	sink, err = New(conn, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	if err := sink.DeliverWithTombstoneFence(context.Background(), testRow(), testFence()); err != nil {
		t.Fatal(err)
	}
	assertNoCompensation(t, conn)
}

func assertInsertExec(t *testing.T, exec fakeExec, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) {
	t.Helper()
	if exec.query != insertQuery {
		t.Fatalf("query=%q want insert projection", exec.query)
	}
	if len(exec.args) != 12 {
		t.Fatalf("insert args=%d want 12", len(exec.args))
	}
	want := []struct {
		index int
		value any
	}{
		{index: 0, value: row.OrgID},
		{index: 1, value: row.EventID},
		{index: 3, value: row.AggregateSeq},
		{index: 7, value: fence.ResourceType},
		{index: 8, value: fence.ResourceID},
		{index: 9, value: fence.ResourceVersion},
	}
	for _, w := range want {
		if exec.args[w.index] != w.value {
			t.Fatalf("insert arg %d=%v want %v (args=%+v)", w.index, exec.args[w.index], w.value, exec.args)
		}
	}
}

func assertCompensationExec(t *testing.T, exec fakeExec, row evidenceoutbox.OutboxRow) {
	t.Helper()
	if exec.query != deleteProjectionQuery {
		t.Fatalf("query=%q want exact-key compensation mutation", exec.query)
	}
	if !strings.Contains(exec.query, "DELETE WHERE org_id = ? AND event_id = ? AND aggregate_seq = ?") {
		t.Fatalf("compensation query predicate drifted: %s", exec.query)
	}
	if strings.Contains(exec.query, row.OrgID.String()) || strings.Contains(exec.query, row.EventID.String()) {
		t.Fatalf("compensation query interpolated key values: %s", exec.query)
	}
	want := []any{row.OrgID, row.EventID, row.AggregateSeq}
	if len(exec.args) != len(want) {
		t.Fatalf("compensation args=%d want %d", len(exec.args), len(want))
	}
	for i := range want {
		if exec.args[i] != want[i] {
			t.Fatalf("compensation arg %d=%v want %v", i, exec.args[i], want[i])
		}
	}
}

func assertNoCompensation(t *testing.T, conn *fakeConn) {
	t.Helper()
	for i, exec := range conn.execs {
		if exec.query == deleteProjectionQuery || strings.Contains(exec.query, "DELETE") {
			t.Fatalf("exec %d ran compensation on live projection: %s", i, exec.query)
		}
	}
}

func TestDeliverRejectsInvalidFence(t *testing.T) {
	conn := &fakeConn{}
	sink, err := New(conn, fakeFence{})
	if err != nil {
		t.Fatal(err)
	}
	if err := sink.DeliverWithTombstoneFence(context.Background(), testRow(), evidenceoutbox.TombstoneFence{}); err == nil {
		t.Fatal("expected invalid fence")
	}
}

func testRow() evidenceoutbox.OutboxRow {
	return evidenceoutbox.OutboxRow{
		OrgID: uuid.New(), EventID: uuid.New(), AggregateID: "request-1", AggregateSeq: 1,
		SchemaVersion: evidenceoutbox.SchemaVersion, EventType: evidenceoutbox.EventTypeRunCommitted,
		Payload: []byte(`{"redaction_class":"metadata"}`),
	}
}

func testFence() evidenceoutbox.TombstoneFence {
	return evidenceoutbox.TombstoneFence{ResourceType: "evidence_run", ResourceID: "run-1", ResourceVersion: 1}
}
