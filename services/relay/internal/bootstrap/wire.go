package bootstrap

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net/url"
	"strings"
	"time"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox/clickhousesink"
	ibexmetrics "github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/relay/internal/config"
	"github.com/Rick1330/ibex-harness/services/relay/internal/fence"
	"go.opentelemetry.io/otel"

	// Register the lib/pq "postgres" driver used by sql.Open.
	_ "github.com/lib/pq"
)

// relayRoleName is the NOLOGIN role the daemon must assume for every pooled
// connection; the login role must be a member (deployment prerequisite).
const relayRoleName = "ibex_evidence_relay"

const (
	relayMaxOpenConns = 4
	relayMaxIdleConns = 2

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
	db, err := openRelayDB(ctx, cfg.PostgresDSN.String(), cfg.OperationTimeout)
	if err != nil {
		return nil, err
	}
	checker, err := fence.NewSessionFenceChecker(db, reg)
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

// openRelayDB opens the pool with the relay role pinned per connection via the
// PostgreSQL startup option `-c role=ibex_evidence_relay`. Pinning at connect
// time (rather than a one-off SET ROLE on a pooled connection) keeps every
// pool connection inside the relay role, including after reconnects.
func openRelayDB(ctx context.Context, dsn string, timeout time.Duration) (*sql.DB, error) {
	pinned, err := pinRelayRole(dsn)
	if err != nil {
		return nil, err
	}
	db, err := sql.Open("postgres", pinned)
	if err != nil {
		return nil, fmt.Errorf("relay: open postgres: %w", err)
	}
	db.SetMaxOpenConns(relayMaxOpenConns)
	db.SetMaxIdleConns(relayMaxIdleConns)
	pingCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	if err := db.PingContext(pingCtx); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("relay: postgres ping: %w", err)
	}
	if err := assertRelayRole(pingCtx, db); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

// pinRelayRole returns dsn with the relay role appended as a startup option.
// Error messages intentionally never echo the DSN (it may contain credentials).
func pinRelayRole(dsn string) (string, error) {
	dsn = strings.TrimSpace(dsn)
	if dsn == "" {
		return "", fmt.Errorf("relay: IBEX_RELAY_POSTGRES_DSN is empty")
	}
	option := "-c role=" + relayRoleName
	if strings.Contains(dsn, "://") {
		return pinRelayRoleURL(dsn, option)
	}
	if strings.Contains(dsn, "options=") {
		return "", fmt.Errorf("relay: keyword-form postgres DSN with an existing options parameter is not supported; use a postgres:// URL or remove options")
	}
	return dsn + " options='-c role=" + relayRoleName + "'", nil
}

func pinRelayRoleURL(dsn, option string) (string, error) {
	u, err := url.Parse(dsn)
	if err != nil {
		return "", fmt.Errorf("relay: invalid postgres DSN; use URL form postgres://user:pass@host:port/db")
	}
	q := u.Query()
	if existing := strings.TrimSpace(q.Get("options")); existing != "" {
		q.Set("options", existing+" "+option)
	} else {
		q.Set("options", option)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// assertRelayRole refuses to run unless the connection assumed the relay role.
// A login role that is not a member of ibex_evidence_relay fails here because
// PostgreSQL rejects the startup role change before the ping completes.
func assertRelayRole(ctx context.Context, db *sql.DB) error {
	var current string
	if err := db.QueryRowContext(ctx, `SELECT current_user`).Scan(&current); err != nil {
		return fmt.Errorf("relay: verify role: %w", err)
	}
	if current != relayRoleName {
		return fmt.Errorf("relay: connection assumed role %q, want %q; grant %s to the login role",
			current, relayRoleName, relayRoleName)
	}
	return nil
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
