package extractionenqueue_test

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/services/proxy/internal/extractionenqueue"
	"github.com/google/uuid"
)

// claimMACMatches reports whether parts[6] is the HMAC of the signing fields
// under secret.
func claimMACMatches(parts []string, secret string) bool {
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(strings.Join(parts[:6], ":")))
	return hmac.Equal([]byte(parts[6]), []byte(hex.EncodeToString(mac.Sum(nil))))
}

// assertClaimMAC recomputes the HMAC over the six signing fields and compares it
// with the signature field, so a claim that signs the wrong bytes fails.
func assertClaimMAC(t *testing.T, parts []string, secret string) {
	t.Helper()
	if !claimMACMatches(parts, secret) {
		t.Fatal("mac does not cover the claimed fields")
	}
}

// assertClaimMACNotUnder proves the claim MAC was not signed with secret.
func assertClaimMACNotUnder(t *testing.T, parts []string, secret string) {
	t.Helper()
	if claimMACMatches(parts, secret) {
		t.Fatalf("mac must not be valid under %q", secret)
	}
}

func TestUnit_ClientSignsClaimWithClaimKeyNotBearer(t *testing.T) {
	t.Parallel()
	var gotAuth, gotClaim string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotAuth = r.Header.Get("Authorization")
		gotClaim = r.Header.Get(extractionenqueue.ClaimHeader)
		w.WriteHeader(http.StatusAccepted)
	}))
	t.Cleanup(srv.Close)
	c := extractionenqueue.New(extractionenqueue.Config{
		BaseURL: srv.URL, Token: "bearer-sekrit", ClaimKey: "claim-sekrit",
	})
	if err := c.Enqueue(context.Background(), extractionenqueue.Request{
		OrgID: uuid.New(), AgentID: uuid.New(), SessionID: uuid.New(),
		Turns: []extractionenqueue.Turn{{TurnIndex: 0, Role: "user", Content: "hi"}},
	}); err != nil {
		t.Fatal(err)
	}
	if gotAuth != "Bearer bearer-sekrit" {
		t.Fatalf("auth=%q want Bearer bearer-sekrit", gotAuth)
	}
	parts := claimParts(t, gotClaim)
	assertClaimMAC(t, parts, "claim-sekrit")
	assertClaimMACNotUnder(t, parts, "bearer-sekrit")
}

func TestUnit_ClientDisabledWithoutClaimKey(t *testing.T) {
	t.Parallel()
	for _, claimKey := range []string{"", "   "} {
		hits := 0
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			hits++
			w.WriteHeader(http.StatusAccepted)
		}))
		c := extractionenqueue.New(extractionenqueue.Config{
			BaseURL: srv.URL, Token: "bearer-sekrit", ClaimKey: claimKey,
		})
		if c.Enabled() {
			t.Fatalf("claim key %q: expected disabled", claimKey)
		}
		err := c.Enqueue(context.Background(), extractionenqueue.Request{
			OrgID: uuid.New(), AgentID: uuid.New(), SessionID: uuid.New(),
			Turns: []extractionenqueue.Turn{{TurnIndex: 0, Role: "user", Content: "hi"}},
		})
		if err == nil || err.Error() != "extractionenqueue: disabled" {
			t.Fatalf("claim key %q: err=%v want extractionenqueue: disabled", claimKey, err)
		}
		if hits != 0 {
			t.Fatalf("claim key %q: hits=%d want 0", claimKey, hits)
		}
		srv.Close()
	}
}

func TestUnit_ClientRejectsClaimKeyEqualToToken(t *testing.T) {
	t.Parallel()
	const secret = "shared-secret-value-never-log"
	for _, tc := range []struct {
		token, claimKey string
	}{
		{token: secret, claimKey: secret},
		{token: secret, claimKey: "  " + secret + "  "},
	} {
		hits := 0
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			hits++
			w.WriteHeader(http.StatusAccepted)
		}))
		c := extractionenqueue.New(extractionenqueue.Config{
			BaseURL: srv.URL, Token: tc.token, ClaimKey: tc.claimKey,
		})
		if c.Enabled() {
			t.Fatalf("claim key %q equal to token must disable client", tc.claimKey)
		}
		err := c.Enqueue(context.Background(), extractionenqueue.Request{
			OrgID: uuid.New(), AgentID: uuid.New(), SessionID: uuid.New(),
			Turns: []extractionenqueue.Turn{{TurnIndex: 0, Role: "user", Content: "hi"}},
		})
		if err == nil || !strings.Contains(err.Error(), "claim key must differ from bearer token") {
			t.Fatalf("claim key %q: err=%v want distinct-key error", tc.claimKey, err)
		}
		if strings.Contains(err.Error(), secret) {
			t.Fatalf("error leaked secret value: %v", err)
		}
		if hits != 0 {
			t.Fatalf("claim key %q: hits=%d want 0", tc.claimKey, hits)
		}
		srv.Close()
	}
}
