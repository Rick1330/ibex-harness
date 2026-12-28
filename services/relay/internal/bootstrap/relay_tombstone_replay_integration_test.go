//go:build integration

package bootstrap

import "testing"

// TestIntegration_RelayTombstoneReplay persists the same (event_id,
// aggregate_seq) under two tenants (allowed because the unique constraints are
// org-scoped), projects both, then replays tenant A after session tombstoning.
// The replay poisons A and compensates only A's exact projection key while
// tenant B's delivered row and projection remain intact.
func TestIntegration_RelayTombstoneReplay(t *testing.T) {
	f := newTombstoneReplayFixture(t)
	f.collideTenantIdentity()
	relay := f.openRelay()
	f.deliverInitial(relay)
	f.softDeleteAndResetA()
	f.requireReplayPoisonedA(relay)
	f.requireTenantBPreserved()
	f.requireNoFurtherClaims(relay)
}
