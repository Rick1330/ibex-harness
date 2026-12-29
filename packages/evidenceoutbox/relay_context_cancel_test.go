package evidenceoutbox

import (
	"context"
	"errors"
	"fmt"
	"testing"
)

func TestUnit_ProcessClaimed_CanceledContextStopsBeforeDelivery(t *testing.T) {
	t.Parallel()
	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	deliverer := &funcDeliverer{}
	out := &RelayBatchResult{Claimed: 1}
	errs := (&Relay{deliverer: deliverer}).processClaimed(ctx, []OutboxRow{{}}, out)

	if len(errs) != 1 || !errors.Is(errs[0], context.Canceled) {
		t.Fatalf("errs=%v want one wrapping context.Canceled", errs)
	}
	if deliverer.calls != 0 {
		t.Fatalf("deliveries=%d want 0", deliverer.calls)
	}
	if *out != (RelayBatchResult{Claimed: 1}) {
		t.Fatalf("result=%+v want Claimed only", *out)
	}
}

func TestUnit_AppendIfDistinct_DistinctContextErrAppended(t *testing.T) {
	t.Parallel()
	base := []error{errors.New("boom")}
	out := appendIfDistinct(base, context.Canceled, errors.New("sink down"))

	if len(out) != 2 || !errors.Is(out[1], context.Canceled) {
		t.Fatalf("out=%v want appended context.Canceled", out)
	}
}

func TestUnit_AppendIfDistinct_WrappedContextErrNotDuplicated(t *testing.T) {
	t.Parallel()
	base := []error{errors.New("boom")}
	wrapped := fmt.Errorf("delivery: %w", context.Canceled)
	out := appendIfDistinct(base, context.Canceled, wrapped)

	if len(out) != 1 || out[0] != base[0] {
		t.Fatalf("out=%v want unchanged single error", out)
	}
}
