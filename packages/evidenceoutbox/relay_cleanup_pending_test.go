package evidenceoutbox

import (
	"fmt"
	"testing"
)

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
