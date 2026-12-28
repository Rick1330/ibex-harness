//go:build integration

package session

import (
	"context"
	"database/sql"
	"fmt"
	"strings"

	"github.com/Rick1330/ibex-harness/packages/evidenceoutbox"
	"github.com/google/uuid"
)

// Test-local copy of services/relay/internal/fence/session_fence.go
// SessionFenceChecker. It executes the same authoritative SQL helper and maps
// outcomes the same way for this integration test; it is not proof of the
// production checker's mapping.
type localSessionFenceCheckerE2E struct {
	db *sql.DB
}

func (c localSessionFenceCheckerE2E) CheckFence(ctx context.Context, orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) error {
	resourceID, err := validSessionFenceIdentityE2E(orgID, fence)
	if err != nil {
		return err
	}
	var outcome string
	if err := c.db.QueryRowContext(ctx,
		`SELECT ibex_core.evidence_outbox_check_session_fence($1, $2, $3)`,
		orgID, resourceID, fence.ResourceVersion,
	).Scan(&outcome); err != nil {
		// Database errors are deliberately not wrapped in a terminal sentinel so
		// the relay retries them, matching production.
		return fmt.Errorf("test fence: check session fence: %w", err)
	}
	return mapSessionFenceOutcomeE2E(outcome, resourceID)
}

func validSessionFenceIdentityE2E(orgID uuid.UUID, fence evidenceoutbox.TombstoneFence) (uuid.UUID, error) {
	if orgID == uuid.Nil {
		return uuid.Nil, unsupportedSessionFenceIdentityE2E()
	}
	if fence.ResourceType != "session" {
		return uuid.Nil, fmt.Errorf("%w: resource_type %q", evidenceoutbox.ErrUnsupportedFenceResource, fence.ResourceType)
	}
	return parseSessionFenceResourceE2E(fence)
}

func unsupportedSessionFenceIdentityE2E() error {
	return fmt.Errorf("%w: invalid session fence identity", evidenceoutbox.ErrUnsupportedFenceResource)
}

func parseSessionFenceResourceE2E(fence evidenceoutbox.TombstoneFence) (uuid.UUID, error) {
	resourceID, err := uuid.Parse(strings.TrimSpace(fence.ResourceID))
	if err != nil {
		return uuid.Nil, unsupportedSessionFenceIdentityE2E()
	}
	if resourceID == uuid.Nil {
		return uuid.Nil, unsupportedSessionFenceIdentityE2E()
	}
	if fence.ResourceVersion <= 0 {
		return uuid.Nil, unsupportedSessionFenceIdentityE2E()
	}
	return resourceID, nil
}

func mapSessionFenceOutcomeE2E(outcome string, resourceID uuid.UUID) error {
	switch outcome {
	case "alive":
		return nil
	case "tombstoned", "stale_version", "not_found":
		return fmt.Errorf("%w: session %s outcome %s", evidenceoutbox.ErrTombstonedResource, resourceID, outcome)
	default:
		return fmt.Errorf("%w: unexpected fence outcome %q", evidenceoutbox.ErrUnsupportedFenceResource, outcome)
	}
}

// Test-local interface-fit wrapper around the real clickhousesink.Sink.
// Production uses metricsDeliverer in services/relay/internal/bootstrap/wire.go
// for the same Deliverer + TombstoneFencedDeliverer pair; this package cannot
// import the relay's internal package.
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
