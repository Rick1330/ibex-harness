//go:build integration

package bootstrap

import "testing"

// TestIntegration_RelayShutdownRecovery proves a drain timeout leaves the
// abandoned claim in_flight (never acknowledged), and a fresh runtime recovers
// that stale claim and delivers it exactly as a restart would.
func TestIntegration_RelayShutdownRecovery(t *testing.T) {
	f := newShutdownFixture(t)
	serve := startBlockedServe(t, f)

	serve.waitEntered()
	f.requireAbandonedClaim("claimed row")

	serve.stopWithDrainTimeout()
	f.requireAbandonedClaim("post-timeout")

	// serveRelay does not expose its loopDone channel, but shutdown has already
	// returned after closing rt1.sink and rt1.db (drain timed out while the gate
	// ignored ctx). Releasing the gate only after serveRelay returned means the
	// unblocked loop can at most attempt bookkeeping against those closed pools,
	// which fails closed and cannot mutate shared state. waitReturned then
	// confirms the blocked delivery goroutine has finished before recovery.
	serve.releaseAndWaitReturned()
	f.backdateClaimedAt()

	rt2, closeRT2 := openRecoveryRuntime(t, f)
	f.requireRecoveryAndDelivery(rt2)
	f.requireNoPostRecoveryClaims(rt2)
	if err := closeRT2(); err != nil {
		t.Fatalf("closeRuntime rt2: %v", err)
	}
}
