package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/relayfence"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
	"go.opentelemetry.io/otel"
)

const (
	// minPersistenceReserve/maxPersistenceReserve bound the slice of the
	// operation timeout held back so a delivery that exhausts its deadline
	// still has budget to record the failure or ack.
	minPersistenceReserve = 500 * time.Millisecond
	maxPersistenceReserve = 5 * time.Second
)

// deliveryDeadlineFor returns the per-delivery deadline: the operation timeout
// minus a bounded reserve kept for failure/ack persistence.
func deliveryDeadlineFor(operationTimeout time.Duration) time.Duration {
	if operationTimeout <= 0 {
		return 0
	}
	reserve := operationTimeout / 4
	if reserve < minPersistenceReserve {
		reserve = minPersistenceReserve
	}
	if reserve > maxPersistenceReserve {
		reserve = maxPersistenceReserve
	}
	return operationTimeout - reserve
}

// runtime bundles the constructed relay dependencies for the process lifetime.
type runtime struct {
	db    *sql.DB
	sink  *clickhousesink.Sink
	relay *evidenceoutbox.Relay
}

// openRuntime constructs PG (role-pinned), the ClickHouse pilot sink, the
// authoritative session fence checker, and the relay. Failures are returned
// with partial resources closed; the caller must fail closed (non-zero exit).
func openRuntime(ctx context.Context, cfg config.Config, reg *ibexmetrics.RelayRegistry) (*runtime, error) {
	db, err := relayfence.OpenDB(ctx, cfg.PostgresDSN.String(), cfg.OperationTimeout)
	if err != nil {
		return nil, err
	}
	checker, err := relayfence.NewSessionFenceChecker(db, reg)
	if err != nil {
		_ = db.Close()
		return nil, err
	}
	chCtx, chCancel := context.WithTimeout(ctx, cfg.OperationTimeout)
	sink, err := clickhousesink.Open(chCtx, cfg.ClickHouseDSN.String(), checker)
	chCancel()
	if err != nil {
		_ = db.Close()
		return nil, err
	}
	rt := &runtime{db: db, sink: sink}
	relay, err := evidenceoutbox.NewRelay(db, newMetricsDeliverer(sink, reg, deliveryDeadlineFor(cfg.OperationTimeout)), evidenceoutbox.RelayConfig{
		BatchSize:   cfg.BatchSize,
		MaxAttempts: cfg.MaxAttempts,
		Allowlist: evidenceoutbox.RelayAllowlist{
			OrgIDs:   cfg.AllowedOrgIDs,
			AgentIDs: cfg.AllowedAgentIDs,
		},
	})
	if err != nil {
		_ = sink.Close()
		_ = db.Close()
		return nil, err
	}
	rt.relay = relay
	return rt, nil
}

// metricsDeliverer records delivery duration/outcome around the pilot sink and
// bounds each delivery so persistence always keeps a slice of the operation
// timeout.
type metricsDeliverer struct {
	next    evidenceoutbox.TombstoneFencedDeliverer
	metrics *ibexmetrics.RelayRegistry
	timeout time.Duration
}

func newMetricsDeliverer(next evidenceoutbox.TombstoneFencedDeliverer, reg *ibexmetrics.RelayRegistry, timeout time.Duration) *metricsDeliverer {
	return &metricsDeliverer{next: next, metrics: reg, timeout: timeout}
}

// DeliverWithTombstoneFence implements evidenceoutbox.TombstoneFencedDeliverer.
func (d *metricsDeliverer) DeliverWithTombstoneFence(ctx context.Context, row evidenceoutbox.OutboxRow, f evidenceoutbox.TombstoneFence) error {
	ctx, span := otel.Tracer(tracerName).Start(ctx, "relay.deliver")
	defer span.End()
	start := time.Now()
	deliverCtx := ctx
	if d.timeout > 0 {
		var cancel context.CancelFunc
		deliverCtx, cancel = context.WithTimeout(ctx, d.timeout)
		defer cancel()
	}
	err := d.next.DeliverWithTombstoneFence(deliverCtx, row, f)
	result := ibexmetrics.RelayDeliveryOK
	if err != nil {
		result = ibexmetrics.RelayDeliveryError
	}
	d.metrics.ObserveDelivery(result, time.Since(start).Seconds())
	return err
}

// Deliver satisfies the legacy evidenceoutbox.Deliverer interface. Relay only
// invokes the tombstone-fenced path; this exists solely for interface fit and
// still fails closed without a fence.
func (d *metricsDeliverer) Deliver(ctx context.Context, row evidenceoutbox.OutboxRow) error {
	if row.TombstoneFence == nil {
		return fmt.Errorf("relay: delivery requires a tombstone fence")
	}
	return d.DeliverWithTombstoneFence(ctx, row, *row.TombstoneFence)
}

func closeRuntime(rt *runtime) error {
	if rt == nil {
		return nil
	}
	return errors.Join(closeSink(rt.sink), closeDB(rt.db))
}

func closeSink(sink *clickhousesink.Sink) error {
	if sink == nil {
		return nil
	}
	if err := sink.Close(); err != nil {
		return fmt.Errorf("close clickhouse sink: %w", err)
	}
	return nil
}

func closeDB(db *sql.DB) error {
	if db == nil {
		return nil
	}
	if err := db.Close(); err != nil {
		return fmt.Errorf("close postgres: %w", err)
	}
	return nil
}
