//go:build integration

package session

import (
	"context"
	"fmt"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
)

// Test-local interface-fit wrapper around the real clickhousesink.Sink.
// Production uses metricsDeliverer in services/relay/internal/bootstrap/wire.go
// for the same Deliverer + TombstoneFencedDeliverer pair; this package cannot
// import the relay's internal package. The fence checker itself is the
// production relayfence.SessionFenceChecker; this wrapper is not role or fence
// mapping authority.
type fencedSinkDelivererE2E struct {
	next evidenceoutbox.TombstoneFencedDeliverer
}

func (d fencedSinkDelivererE2E) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	if row.TombstoneFence == nil {
		return fmt.Errorf("producer redaction e2e: delivery requires a tombstone fence")
	}
	return d.DeliverWithTombstoneFence(ctx, row, *row.TombstoneFence)
}

func (d fencedSinkDelivererE2E) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	return d.next.DeliverWithTombstoneFence(ctx, row, fence)
}
