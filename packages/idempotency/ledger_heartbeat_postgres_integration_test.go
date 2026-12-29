//go:build integration

package idempotency

import (
	"context"
	"database/sql"
	"errors"
	"testing"
	"time"

	"github.com/google/uuid"
)

func heartbeatFixture(t *testing.T, db *sql.DB, org Principal, lease time.Duration) ledgerFixture {
	t.Helper()
	return newLedgerFixtureFor(t, db, org, lease)
}

func TestIntegration_PostgresLedger_HeartbeatRevivesExpiredClaimWithoutVersionBump(t *testing.T) {
	db := openLedgerDB(t)
	org, other := seedPrincipal(t, db)
	t.Cleanup(func() { cleanupLedgerOrgs(t, db, org, other) })
	const lease = 400 * time.Millisecond
	f := heartbeatFixture(t, db, org, lease)
	ctx := context.Background()
	hash := HashRequest([]byte("heartbeat-revive"))

	claimed := f.claim("hb-revive", hash)
	f.requireKind(claimed, ClaimOwned)
	time.Sleep(lease + 150*time.Millisecond)

	ok, err := f.ledger.Heartbeat(ctx, claimed.Claim)
	if err != nil || !ok {
		t.Fatalf("heartbeat on expired unreclaimed claim = (%v, %v), want (true, nil)", ok, err)
	}
	// Same token still matches: heartbeat must not bump version.
	ok, err = f.ledger.Heartbeat(ctx, claimed.Claim)
	if err != nil || !ok {
		t.Fatalf("second heartbeat with same token = (%v, %v), want (true, nil)", ok, err)
	}
	// The revived row is live again, so a second claimant sees in-progress.
	f.requireKind(f.claim("hb-revive", hash), ClaimInProgress)
	// The original token still finalizes, proving the version stayed unchanged.
	f.finalize(claimed.Claim, 200, `{"ok":true}`)
	f.requireReplay(f.claim("hb-revive", hash), 200, `{"ok":true}`)

	ok, err = f.ledger.Heartbeat(ctx, claimed.Claim)
	if err != nil || ok {
		t.Fatalf("heartbeat after finalize = (%v, %v), want (false, nil)", ok, err)
	}
}

func TestIntegration_PostgresLedger_HeartbeatRejectsStaleAndTerminalClaims(t *testing.T) {
	db := openLedgerDB(t)
	org, other := seedPrincipal(t, db)
	t.Cleanup(func() { cleanupLedgerOrgs(t, db, org, other) })
	f := heartbeatFixture(t, db, org, 2*time.Minute)
	ctx := context.Background()

	t.Run("invalid token", func(t *testing.T) {
		ok, err := f.ledger.Heartbeat(ctx, ClaimToken{})
		if ok || !errors.Is(err, ErrInvalidLedgerClaim) {
			t.Fatalf("invalid heartbeat = (%v, %v), want ErrInvalidLedgerClaim", ok, err)
		}
		claimed := f.claim("hb-invalid-version", HashRequest([]byte("invalid")))
		token := claimed.Claim
		token.Version = 0
		if ok, err := f.ledger.Heartbeat(ctx, token); ok || !errors.Is(err, ErrInvalidLedgerClaim) {
			t.Fatalf("zero-version heartbeat = (%v, %v), want ErrInvalidLedgerClaim", ok, err)
		}
	})

	t.Run("wrong version", func(t *testing.T) {
		claimed := f.claim("hb-stale-version", HashRequest([]byte("version")))
		token := claimed.Claim
		token.Version++
		assertHeartbeatFalse(t, f, token)
	})

	t.Run("wrong org", func(t *testing.T) {
		claimed := f.claim("hb-stale-org", HashRequest([]byte("org")))
		token := claimed.Claim
		token.Principal.OrgID = other.OrgID
		assertHeartbeatFalse(t, f, token)
	})

	t.Run("wrong agent", func(t *testing.T) {
		claimed := f.claim("hb-stale-agent", HashRequest([]byte("agent")))
		token := claimed.Claim
		token.Principal.AgentID = uuid.New()
		assertHeartbeatFalse(t, f, token)
	})

	t.Run("wrong key", func(t *testing.T) {
		claimed := f.claim("hb-stale-key", HashRequest([]byte("key")))
		token := claimed.Claim
		token.Key = "hb-stale-key-other"
		assertHeartbeatFalse(t, f, token)
	})

	t.Run("wrong hash", func(t *testing.T) {
		claimed := f.claim("hb-stale-hash", HashRequest([]byte("hash")))
		token := claimed.Claim
		token.RequestHash = HashRequest([]byte("other-hash"))
		assertHeartbeatFalse(t, f, token)
	})

	t.Run("finalized", func(t *testing.T) {
		claimed := f.claim("hb-finalized", HashRequest([]byte("finalized")))
		f.finalize(claimed.Claim, 200, `{"ok":true}`)
		assertHeartbeatFalse(t, f, claimed.Claim)
	})

	t.Run("released", func(t *testing.T) {
		claimed := f.claim("hb-released", HashRequest([]byte("released")))
		f.release(claimed.Claim)
		assertHeartbeatFalse(t, f, claimed.Claim)
	})

	t.Run("reclaimed", func(t *testing.T) {
		short := heartbeatFixture(t, db, org, 150*time.Millisecond)
		hash := HashRequest([]byte("reclaimed"))
		first := short.claim("hb-reclaimed", hash)
		short.requireKind(first, ClaimOwned)
		time.Sleep(250 * time.Millisecond)
		second := short.claim("hb-reclaimed", hash)
		short.requireKind(second, ClaimOwned)
		if second.Claim.Version <= first.Claim.Version {
			t.Fatalf("reclaim version = %d, want > %d", second.Claim.Version, first.Claim.Version)
		}
		assertHeartbeatFalse(t, short, first.Claim)
		ok, err := short.ledger.Heartbeat(ctx, second.Claim)
		if err != nil || !ok {
			t.Fatalf("current owner heartbeat = (%v, %v), want (true, nil)", ok, err)
		}
	})
}

func assertHeartbeatFalse(t *testing.T, f ledgerFixture, token ClaimToken) {
	t.Helper()
	ok, err := f.ledger.Heartbeat(context.Background(), token)
	if err != nil || ok {
		t.Fatalf("heartbeat = (%v, %v), want (false, nil)", ok, err)
	}
}

func TestIntegration_PostgresLedger_HeartbeatCrossTenantRLSCannotMatch(t *testing.T) {
	db := openLedgerDB(t)
	orgA, orgB := seedPrincipal(t, db)
	t.Cleanup(func() { cleanupLedgerOrgs(t, db, orgA, orgB) })
	f := heartbeatFixture(t, db, orgA, 2*time.Minute)
	ctx := context.Background()

	claimed := f.claim("hb-shared-key", HashRequest([]byte("cross-tenant")))
	f.requireKind(claimed, ClaimOwned)

	foreign := claimed.Claim
	foreign.Principal.OrgID = orgB.OrgID
	assertHeartbeatFalse(t, f, foreign)

	foreignBoth := claimed.Claim
	foreignBoth.Principal = orgB
	assertHeartbeatFalse(t, f, foreignBoth)

	ok, err := f.ledger.Heartbeat(ctx, claimed.Claim)
	if err != nil || !ok {
		t.Fatalf("owner heartbeat = (%v, %v), want (true, nil)", ok, err)
	}
}
