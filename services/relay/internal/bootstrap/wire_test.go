package bootstrap

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/google/uuid"
)

type fakeFencedDeliverer struct {
	calls int
	err   error
	fence evidenceoutbox.TombstoneFence
}

func (f *fakeFencedDeliverer) DeliverWithTombstoneFence(_ context.Context, _ evidenceoutbox.OutboxRow, fence evidenceoutbox.TombstoneFence) error {
	f.calls++
	f.fence = fence
	return f.err
}

func TestMetricsDeliverer_RecordsSuccessAndFailure(t *testing.T) {
	reg := ibexmetrics.NewRelay("test-relay")
	inner := &fakeFencedDeliverer{}
	d := newMetricsDeliverer(inner, reg, 0)
	row := evidenceoutbox.OutboxRow{OrgID: uuid.New()}
	fence := evidenceoutbox.TombstoneFence{ResourceType: "session", ResourceID: uuid.New().String(), ResourceVersion: 1}

	if err := d.DeliverWithTombstoneFence(context.Background(), row, fence); err != nil {
		t.Fatalf("delivery: %v", err)
	}
	inner.err = errors.New("sink down")
	if err := d.DeliverWithTombstoneFence(context.Background(), row, fence); err == nil {
		t.Fatal("expected delivery error")
	}
	if inner.calls != 2 || inner.fence != fence {
		t.Fatalf("inner calls=%d fence=%+v", inner.calls, inner.fence)
	}
	if got := metricSeriesCount(t, reg, "ibex_relay_delivery_duration_seconds"); got != 2 {
		t.Fatalf("delivery duration series: got %d want 2", got)
	}
}

func TestMetricsDeliverer_BoundsDeliveryDeadline(t *testing.T) {
	reg := ibexmetrics.NewRelay("test-relay")
	d := newMetricsDeliverer(blockingFencedDeliverer{}, reg, 40*time.Millisecond)
	fence := evidenceoutbox.TombstoneFence{ResourceType: "session", ResourceID: uuid.New().String(), ResourceVersion: 1}
	err := d.DeliverWithTombstoneFence(context.Background(), evidenceoutbox.OutboxRow{OrgID: uuid.New()}, fence)
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("want deadline exceeded, got %v", err)
	}
}

func TestDeliveryDeadlineFor_ReservesPersistenceBudget(t *testing.T) {
	cases := []struct {
		op   time.Duration
		want time.Duration
	}{
		{0, 0},
		{time.Second, 500 * time.Millisecond},
		{10 * time.Second, 7500 * time.Millisecond},
		{time.Minute, 55 * time.Second},
	}
	for _, tc := range cases {
		if got := deliveryDeadlineFor(tc.op); got != tc.want {
			t.Fatalf("deliveryDeadlineFor(%s) = %s, want %s", tc.op, got, tc.want)
		}
		if tc.op > 0 && deliveryDeadlineFor(tc.op) >= tc.op {
			t.Fatalf("delivery deadline for %s must leave a reserve", tc.op)
		}
	}
}

type blockingFencedDeliverer struct{}

func (blockingFencedDeliverer) DeliverWithTombstoneFence(ctx context.Context, _ evidenceoutbox.OutboxRow, _ evidenceoutbox.TombstoneFence) error {
	<-ctx.Done()
	return ctx.Err()
}

func TestMetricsDeliverer_LegacyDeliverFailsClosedWithoutFence(t *testing.T) {
	reg := ibexmetrics.NewRelay("test-relay")
	d := newMetricsDeliverer(&fakeFencedDeliverer{}, reg, 0)
	if err := d.Deliver(context.Background(), evidenceoutbox.OutboxRow{}); err == nil {
		t.Fatal("fence-less delivery must fail closed")
	}
	row := evidenceoutbox.OutboxRow{TombstoneFence: &evidenceoutbox.TombstoneFence{
		ResourceType: "session", ResourceID: uuid.New().String(), ResourceVersion: 1,
	}}
	if err := d.Deliver(context.Background(), row); err != nil {
		t.Fatalf("fenced legacy delivery: %v", err)
	}
}

func TestCloseRuntime_NilAndEmptyRuntimeAreNoops(t *testing.T) {
	if err := closeRuntime(nil); err != nil {
		t.Fatalf("closeRuntime(nil): %v", err)
	}
	if err := closeSink(nil); err != nil {
		t.Fatalf("closeSink(nil): %v", err)
	}
	if err := closeDB(nil); err != nil {
		t.Fatalf("closeDB(nil): %v", err)
	}
}
