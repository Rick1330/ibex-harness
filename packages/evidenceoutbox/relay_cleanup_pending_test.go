package evidenceoutbox

import (
	"errors"
	"fmt"
	"testing"
)

const persistedCleanupPending = "clickhousesink: post-write tombstone compensation failed (retryable): " +
	"evidenceoutbox: projection cleanup pending: clickhouse mutation failed; fence: tombstoned"

// TestUnit_ProcessBatch_CleanupPendingRetriesAtMax locks the one exception to
// the attempt ceiling: a projection whose compensating delete failed must keep
// retrying, because a poison row is terminal and would strand the projection.
func TestUnit_ProcessBatch_CleanupPendingRetriesAtMax(t *testing.T) {
	t.Parallel()
	runDeliverFailureCase(t, deliverFailureCase{
		name: "cleanup_pending_retries_at_max", attempts: 2, maxAttempts: 2,
		wantFailed: 1, markStatus: StatusFailed,
		deliverErr:  fmt.Errorf("sink cleanup: %w", ErrProjectionCleanupPending),
		wantErrText: "sink cleanup: evidenceoutbox: projection cleanup pending",
	})
}

// TestUnit_ProcessBatch_CleanupObligationSurvivesTransientError proves the
// cleanup obligation persisted in last_error keeps retrying even when the next
// attempt fails with an ordinary transient error at the attempt ceiling.
func TestUnit_ProcessBatch_CleanupObligationSurvivesTransientError(t *testing.T) {
	t.Parallel()
	runDeliverFailureCase(t, deliverFailureCase{
		name: "cleanup_obligation_survives_transient_error", attempts: 2, maxAttempts: 2,
		wantFailed: 1, markStatus: StatusFailed,
		lastError:   persistedCleanupPending,
		deliverErr:  errors.New("sink down"),
		wantErrText: "sink down",
	})
}

// TestUnit_ProcessBatch_CleanupObligationEndsOnTombstone proves a terminal
// tombstone decision (compensation completed) poisons the row even when a
// previous cleanup attempt is still recorded as pending.
func TestUnit_ProcessBatch_CleanupObligationEndsOnTombstone(t *testing.T) {
	t.Parallel()
	runDeliverFailureCase(t, deliverFailureCase{
		name: "cleanup_obligation_ends_on_tombstone", attempts: 2, maxAttempts: 2,
		wantPoisoned: 1, markStatus: StatusPoison,
		lastError:   persistedCleanupPending,
		deliverErr:  fmt.Errorf("sink fence: %w", ErrTombstonedResource),
		wantErrText: "sink fence: evidenceoutbox: resource is tombstoned or stale",
	})
}
