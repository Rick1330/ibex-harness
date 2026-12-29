package evidenceoutbox

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
)

const cleanupBacklogQuery = `evidence_outbox_count_cleanup_pending\(\$1, \$2\)`

func newCleanupBacklogRelay(t *testing.T) (*Relay, sqlmock.Sqlmock) {
	t.Helper()
	return newAllowlistRelay(t, RelayConfig{Allowlist: testRelayAllowlist()})
}

func TestUnit_CleanupBacklog_ReturnsCount(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name string
		rows *sqlmock.Rows
		want int64
	}{
		{name: "nonzero", rows: sqlmock.NewRows([]string{"n"}).AddRow(5), want: 5},
		{name: "zero", rows: sqlmock.NewRows([]string{"n"}).AddRow(0), want: 0},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			relay, mock := newCleanupBacklogRelay(t)
			orgArg, agentArg := allowlistSQLArgs()
			// No ExpectBegin: the backlog query must be read-only with no transaction.
			mock.ExpectQuery(cleanupBacklogQuery).
				WithArgs(orgArg, agentArg).WillReturnRows(tc.rows)
			got, err := relay.CleanupBacklog(context.Background())
			if err != nil {
				t.Fatalf("CleanupBacklog error = %v", err)
			}
			if got != tc.want {
				t.Fatalf("CleanupBacklog = %d, want %d", got, tc.want)
			}
			assertMockExpectations(t, mock)
		})
	}
}

func TestUnit_CleanupBacklog_QueryError(t *testing.T) {
	t.Parallel()
	relay, mock := newCleanupBacklogRelay(t)
	orgArg, agentArg := allowlistSQLArgs()
	sentinel := errors.New("connection refused")
	mock.ExpectQuery(cleanupBacklogQuery).
		WithArgs(orgArg, agentArg).WillReturnError(sentinel)
	got, err := relay.CleanupBacklog(context.Background())
	if got != 0 {
		t.Fatalf("CleanupBacklog = %d, want 0", got)
	}
	if !errors.Is(err, sentinel) {
		t.Fatalf("error = %v, want wrapped %v", err, sentinel)
	}
	if !strings.Contains(err.Error(), "evidenceoutbox: cleanup backlog") {
		t.Fatalf("error = %q, want prefix %q", err, "evidenceoutbox: cleanup backlog")
	}
	assertMockExpectations(t, mock)
}

func TestUnit_CleanupBacklog_ScanError(t *testing.T) {
	t.Parallel()
	relay, mock := newCleanupBacklogRelay(t)
	orgArg, agentArg := allowlistSQLArgs()
	mock.ExpectQuery(cleanupBacklogQuery).
		WithArgs(orgArg, agentArg).
		WillReturnRows(sqlmock.NewRows([]string{"n"}).AddRow("not-a-count"))
	got, err := relay.CleanupBacklog(context.Background())
	if got != 0 {
		t.Fatalf("CleanupBacklog = %d, want 0", got)
	}
	if err == nil {
		t.Fatal("expected scan error")
	}
	if !strings.Contains(err.Error(), "evidenceoutbox: cleanup backlog") {
		t.Fatalf("error = %q, want prefix %q", err, "evidenceoutbox: cleanup backlog")
	}
	assertMockExpectations(t, mock)
}
