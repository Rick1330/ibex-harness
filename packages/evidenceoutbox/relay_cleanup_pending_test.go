package evidenceoutbox

import (
	"errors"
	"fmt"
	"testing"
)

const persistedCleanupPending = "clickhousesink: post-write tombstone compensation failed (retryable): " +
	"evidenceoutbox: projection cleanup pending: clickhouse mutation failed; fence: tombstoned"

// TestUnit_ProcessBatch_CleanupPendingPrecedence locks the durable cleanup
// obligation rules: a pending cleanup keeps a row retrying at the attempt
// ceiling, the persisted flag survives transient errors and non-tombstone
// permanent failures, only a terminal tombstone decision clears it, and
// last_error text is never used to infer the obligation.
func TestUnit_ProcessBatch_CleanupPendingPrecedence(t *testing.T) {
	t.Parallel()
	cases := []deliverFailureCase{
		{
			name: "cleanup_pending_error_retries_at_max", attempts: 2, maxAttempts: 2,
			wantFailed: 1, wantCleanupPending: 1, markStatus: StatusFailed, wantCleanup: true,
			deliverErr:  fmt.Errorf("sink cleanup: %w", ErrProjectionCleanupPending),
			wantErrText: "sink cleanup: evidenceoutbox: projection cleanup pending",
		},
		{
			name: "row_flag_survives_transient_error_at_max", attempts: 2, maxAttempts: 2,
			wantFailed: 1, wantCleanupPending: 1, markStatus: StatusFailed, cleanupPending: true, wantCleanup: true,
			deliverErr: errors.New("sink down"), wantErrText: "sink down",
		},
		{
			name: "row_flag_cleared_by_tombstone", attempts: 2, maxAttempts: 2,
			wantPoisoned: 1, markStatus: StatusPoison, cleanupPending: true, wantCleanup: false,
			deliverErr:  fmt.Errorf("sink fence: %w", ErrTombstonedResource),
			wantErrText: "sink fence: evidenceoutbox: resource is tombstoned or stale",
		},
		{
			name: "row_flag_preserved_by_permanent_failure", attempts: 1, maxAttempts: 5,
			wantPoisoned: 1, wantCleanupPending: 1, markStatus: StatusPoison, cleanupPending: true, wantCleanup: true,
			deliverErr:  fmt.Errorf("relay fence: %w", ErrUnsupportedFenceResource),
			wantErrText: "relay fence: evidenceoutbox: unsupported fence resource type",
		},
		{
			name: "transient_at_max_poisons_without_flag", attempts: 2, maxAttempts: 2,
			wantPoisoned: 1, markStatus: StatusPoison, wantCleanup: false,
			deliverErr: errors.New("sink down"), wantErrText: "sink down",
		},
		{
			name: "last_error_text_does_not_infer_cleanup", attempts: 2, maxAttempts: 2,
			wantPoisoned: 1, markStatus: StatusPoison, lastError: persistedCleanupPending,
			wantCleanup: false, deliverErr: errors.New("sink down"), wantErrText: "sink down",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			runDeliverFailureCase(t, tc)
		})
	}
}
