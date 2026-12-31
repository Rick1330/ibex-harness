package http

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/x509"
	"encoding/pem"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/policysnapshot"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/google/uuid"
)

var (
	policyTestKeyOnce sync.Once
	policyTestKey     *rsa.PrivateKey
)

func policyTestKeyPair(t *testing.T) *rsa.PrivateKey {
	t.Helper()
	policyTestKeyOnce.Do(func() {
		key, err := rsa.GenerateKey(rand.Reader, 2048)
		if err != nil {
			t.Error(err)
			return
		}
		policyTestKey = key
	})
	if policyTestKey == nil {
		t.Fatal("policy test key unavailable")
	}
	return policyTestKey
}

func policyPrivatePEM(t *testing.T, key *rsa.PrivateKey) string {
	t.Helper()
	return string(pem.EncodeToMemory(&pem.Block{
		Type: "RSA PRIVATE KEY", Bytes: x509.MarshalPKCS1PrivateKey(key),
	}))
}

func newPolicyIssuer(t *testing.T, key *rsa.PrivateKey, keyID string, epoch int64, clock func() time.Time) *policysnapshot.Issuer {
	t.Helper()
	iss, err := policysnapshot.NewIssuer(policysnapshot.IssuerConfig{
		PrivateKeyPEM: policyPrivatePEM(t, key), KeyID: keyID, Epoch: epoch, Clock: clock,
	})
	if err != nil {
		t.Fatalf("NewIssuer: %v", err)
	}
	return iss
}

func newPolicyVerifier(t *testing.T, key *rsa.PrivateKey, keyID string, minEpoch int64) *policysnapshot.Verifier {
	t.Helper()
	keys, err := policysnapshot.NewKeySet(map[string]*rsa.PublicKey{keyID: &key.PublicKey})
	if err != nil {
		t.Fatalf("NewKeySet: %v", err)
	}
	ver, err := policysnapshot.NewVerifier(policysnapshot.VerifierConfig{Keys: keys, MinEpoch: minEpoch})
	if err != nil {
		t.Fatalf("NewVerifier: %v", err)
	}
	return ver
}

const (
	policyTestSubjectID   = "user-policy-subject"
	policyTestPermissions = int64(3)
	policyTestTokenID     = "token-policy-subject"
)

func policyTestAuth() *auth.ValidateResult {
	return &auth.ValidateResult{
		OrgID:       agentTestOrgUUID,
		Permissions: policyTestPermissions,
		UserID:      policyTestSubjectID,
		TokenID:     policyTestTokenID,
	}
}

func issuePolicyEnvelope(t *testing.T, iss *policysnapshot.Issuer, orgID, agentID string) policysnapshot.Envelope {
	t.Helper()
	env, err := iss.Issue(policysnapshot.IssueParams{
		OrgID: orgID, SubjectID: policyTestSubjectID, AgentID: agentID, Permissions: policyTestPermissions,
	})
	if err != nil {
		t.Fatalf("Issue: %v", err)
	}
	return env
}

type mockPolicyFetcher struct {
	envelope *policysnapshot.Envelope
	err      error
	calls    int
	gotAgent string
}

func (m *mockPolicyFetcher) Issue(_ context.Context, _, agentID string) (*policysnapshot.Envelope, error) {
	m.calls++
	m.gotAgent = agentID
	if m.err != nil {
		return nil, m.err
	}
	return m.envelope, nil
}

type recordingPolicyMetrics struct {
	results []string
}

func (m *recordingPolicyMetrics) IncPolicySnapshot(result string) {
	m.results = append(m.results, result)
}

func (m *recordingPolicyMetrics) last() string {
	if len(m.results) == 0 {
		return ""
	}
	return m.results[len(m.results)-1]
}

type policyTerminalCapture struct {
	claims      policysnapshot.Claims
	hasClaims   bool
	principal   *authv1.PrincipalContext
	envelope    *authv1.PolicySnapshotEnvelope
	hasEnvelope bool
}

type policyChainOptions struct {
	class policysnapshot.Class
	auth  *auth.ValidateResult
}

// runPolicyChain runs agent verification -> policy snapshot -> terminal using a
// real agent middleware so the enriched principal context is exercised.
func runPolicyChain(
	t *testing.T,
	fetcher PolicySnapshotFetcher,
	verifier *policysnapshot.Verifier,
	opts policyChainOptions,
) (*httptest.ResponseRecorder, *policyTerminalCapture, *recordingPolicyMetrics) {
	t.Helper()
	authRes := opts.auth
	if authRes == nil {
		authRes = policyTestAuth()
	}
	metrics := &recordingPolicyMetrics{}
	capture := &policyTerminalCapture{}
	policyHandler := PolicySnapshotMiddleware(policySnapshotConfig{
		fetcher: fetcher, verifier: verifier, class: opts.class,
		metrics: metrics, logger: logger.Discard("proxy"),
	})(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			capture.claims, capture.hasClaims = PolicySnapshotClaimsFromContext(r.Context())
			capture.envelope, capture.hasEnvelope = PolicySnapshotEnvelopeFromContext(r.Context())
			if principal, ok := PrincipalContextFromContext(r.Context()); ok {
				capture.principal = principal
			}
			w.WriteHeader(http.StatusOK)
		}),
	)
	handler := AgentVerificationMiddleware(&mockAgentVerifier{}, logger.Discard("proxy"))(policyHandler)

	req := httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil)
	req.Header.Set("Authorization", "Bearer ibex_pat_test")
	req.Header.Set(validation.HeaderAgentID, agentTestAgentID())
	req = req.WithContext(auth.WithContext(req.Context(), authRes))
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	return rec, capture, metrics
}

func assertPolicyCode(t *testing.T, rec *httptest.ResponseRecorder, status int, code apierror.Code) {
	t.Helper()
	if rec.Code != status {
		t.Fatalf("status = %d want %d body=%s", rec.Code, status, rec.Body.String())
	}
	if !strings.Contains(rec.Body.String(), string(code)) {
		t.Fatalf("body missing %s: %s", code, rec.Body.String())
	}
}

func TestUnit_PolicySnapshot_RoundTripEnrichesPrincipal(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, nil)
	ver := newPolicyVerifier(t, key, "v1", 1)
	env := issuePolicyEnvelope(t, iss, agentTestOrgID(), agentTestAgentID())
	original := policysnapshot.Envelope{
		Algorithm: env.Algorithm, KeyID: env.KeyID,
		Payload: append([]byte(nil), env.Payload...), Signature: append([]byte(nil), env.Signature...),
	}
	fetcher := &mockPolicyFetcher{envelope: &env}

	rec, capture, metrics := runPolicyChain(t, fetcher, ver, policyChainOptions{class: policysnapshot.ClassMutation})
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d body=%s", rec.Code, rec.Body.String())
	}
	assertFetcherCall(t, fetcher)
	assertCapturedClaims(t, capture)
	assertCapturedEnvelope(t, capture, original)
	assertPrincipalEnriched(t, capture)
	// Captured envelope bytes must be independent of the fetcher's slices.
	env.Payload[0] ^= 0xFF
	env.Signature[0] ^= 0xFF
	assertCapturedEnvelope(t, capture, original)
	if metrics.last() != policysnapshot.MetricIssued {
		t.Fatalf("metric = %q want issued", metrics.last())
	}
}

func assertFetcherCall(t *testing.T, fetcher *mockPolicyFetcher) {
	t.Helper()
	if fetcher.calls != 1 || fetcher.gotAgent != agentTestAgentID() {
		t.Fatalf("fetcher calls=%d agent=%q", fetcher.calls, fetcher.gotAgent)
	}
}

func assertCapturedClaims(t *testing.T, capture *policyTerminalCapture) {
	t.Helper()
	if !capture.hasClaims {
		t.Fatal("claims missing from context")
	}
	if capture.claims.OrgID != agentTestOrgID() || capture.claims.AgentID != agentTestAgentID() {
		t.Fatalf("claims = %+v", capture.claims)
	}
}

func assertPrincipalEnriched(t *testing.T, capture *policyTerminalCapture) {
	t.Helper()
	if capture.principal == nil {
		t.Fatalf("principal missing, claims=%+v", capture.claims)
	}
	if capture.principal.GetAuthzSnapshotId() != capture.claims.SnapshotID {
		t.Fatalf("principal snapshot id = %q want %q", capture.principal.GetAuthzSnapshotId(), capture.claims.SnapshotID)
	}
	if capture.principal.GetAuthzSnapshotDigest() != capture.claims.Digest {
		t.Fatalf("principal snapshot digest = %q want %q", capture.principal.GetAuthzSnapshotDigest(), capture.claims.Digest)
	}
	if capture.principal.GetPermissions() != capture.claims.Permissions {
		t.Fatalf("principal permissions = %d want %d from verified snapshot", capture.principal.GetPermissions(), capture.claims.Permissions)
	}
}

func assertCapturedEnvelope(t *testing.T, capture *policyTerminalCapture, env policysnapshot.Envelope) {
	t.Helper()
	if !capture.hasEnvelope || capture.envelope == nil {
		t.Fatal("policy snapshot envelope missing from context")
	}
	if got := capture.envelope.GetAlgorithm(); got != env.Algorithm {
		t.Fatalf("envelope algorithm = %q want %q", got, env.Algorithm)
	}
	if got := capture.envelope.GetKeyId(); got != env.KeyID {
		t.Fatalf("envelope key_id = %q want %q", got, env.KeyID)
	}
	if !bytes.Equal(capture.envelope.GetPayload(), env.Payload) {
		t.Fatalf("envelope payload mismatch: got %q want %q", capture.envelope.GetPayload(), env.Payload)
	}
	if !bytes.Equal(capture.envelope.GetSignature(), env.Signature) {
		t.Fatalf("envelope signature mismatch: got %q want %q", capture.envelope.GetSignature(), env.Signature)
	}
}

func TestUnit_PolicySnapshot_IssueFailures(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	ver := newPolicyVerifier(t, key, "v1", 1)

	cases := []struct {
		name       string
		err        error
		wantStatus int
		wantCode   apierror.Code
		wantMetric string
	}{
		{"invalid token", auth.ErrInvalidToken, http.StatusUnauthorized, apierror.CodeInvalidToken, policysnapshot.MetricInvalidToken},
		{"denied", auth.ErrPolicySnapshotDenied, http.StatusForbidden, apierror.CodeAgentNotAuthorized, policysnapshot.MetricDenied},
		{"unavailable", auth.ErrPolicySnapshotUnavailable, http.StatusServiceUnavailable, apierror.CodeSnapshotUnavailable, policysnapshot.MetricUnavailable},
		{"unknown error", errors.New("boom"), http.StatusServiceUnavailable, apierror.CodeSnapshotUnavailable, policysnapshot.MetricUnavailable},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			rec, _, metrics := runPolicyChain(t, &mockPolicyFetcher{err: tc.err}, ver, policyChainOptions{class: policysnapshot.ClassMutation})
			assertPolicyCode(t, rec, tc.wantStatus, tc.wantCode)
			if metrics.last() != tc.wantMetric {
				t.Fatalf("metric = %q want %q", metrics.last(), tc.wantMetric)
			}
		})
	}
}

func TestUnit_PolicySnapshot_VerifyFailures(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	now := time.Now().UTC()
	staleIss := newPolicyIssuer(t, key, "v1", 1, func() time.Time { return now.Add(-2 * time.Minute) })
	otherOrgIss := newPolicyIssuer(t, key, "v1", 1, nil)

	validEnv := issuePolicyEnvelope(t, newPolicyIssuer(t, key, "v1", 1, nil), agentTestOrgID(), agentTestAgentID())
	tamperedSig := validEnv
	tamperedSig.Signature = append([]byte(nil), validEnv.Signature...)
	tamperedSig.Signature[0] ^= 0xFF
	unknownKey := validEnv
	unknownKey.KeyID = "rotated-out"

	cases := []struct {
		name       string
		envelope   policysnapshot.Envelope
		wantStatus int
		wantCode   apierror.Code
		wantMetric string
	}{
		{
			name:       "expired",
			envelope:   issuePolicyEnvelope(t, staleIss, agentTestOrgID(), agentTestAgentID()),
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotExpired, wantMetric: policysnapshot.MetricExpired,
		},
		{
			name:       "org mismatch",
			envelope:   issuePolicyEnvelope(t, otherOrgIss, uuid.NewString(), agentTestAgentID()),
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotOrgMismatch, wantMetric: policysnapshot.MetricOrgMismatch,
		},
		{
			name:       "agent mismatch",
			envelope:   issuePolicyEnvelope(t, otherOrgIss, agentTestOrgID(), uuid.NewString()),
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotAgentMismatch, wantMetric: policysnapshot.MetricAgentMismatch,
		},
		{
			name:       "unknown key",
			envelope:   unknownKey,
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotKeyUnknown, wantMetric: policysnapshot.MetricKeyUnknown,
		},
		{
			name:       "tampered signature",
			envelope:   tamperedSig,
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotSignatureInvalid, wantMetric: policysnapshot.MetricSignatureInvalid,
		},
		{
			name:       "malformed payload",
			envelope:   policysnapshot.Envelope{Algorithm: policysnapshot.AlgorithmRS256, KeyID: "v1", Payload: []byte("{"), Signature: []byte("sig")},
			wantStatus: http.StatusForbidden, wantCode: apierror.CodeSnapshotSignatureInvalid, wantMetric: policysnapshot.MetricSignatureInvalid,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			env := tc.envelope
			rec, _, metrics := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{class: policysnapshot.ClassMutation})
			assertPolicyCode(t, rec, tc.wantStatus, tc.wantCode)
			if metrics.last() != tc.wantMetric {
				t.Fatalf("metric = %q want %q", metrics.last(), tc.wantMetric)
			}
		})
	}
}

func TestUnit_PolicySnapshot_RevokedKeyMapsToKeyUnknown(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, nil)
	env := issuePolicyEnvelope(t, iss, agentTestOrgID(), agentTestAgentID())
	keys, err := policysnapshot.NewKeySet(map[string]*rsa.PublicKey{"v1": &key.PublicKey})
	if err != nil {
		t.Fatalf("NewKeySet: %v", err)
	}
	ver, err := policysnapshot.NewVerifier(policysnapshot.VerifierConfig{
		Keys: keys, MinEpoch: 1, RevokedKeyIDs: []string{"v1"},
	})
	if err != nil {
		t.Fatalf("NewVerifier: %v", err)
	}

	rec, _, metrics := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, ver, policyChainOptions{class: policysnapshot.ClassMutation})
	assertPolicyCode(t, rec, http.StatusForbidden, apierror.CodeSnapshotKeyUnknown)
	if metrics.last() != policysnapshot.MetricKeyUnknown {
		t.Fatalf("metric = %q want %q", metrics.last(), policysnapshot.MetricKeyUnknown)
	}
	if !strings.Contains(rec.Body.String(), "unknown or revoked signing key") {
		t.Fatalf("body = %s, want revoked key message", rec.Body.String())
	}
}

func TestUnit_PolicySnapshot_FailsClosedWhenUnconfigured(t *testing.T) {
	t.Parallel()
	rec, _, metrics := runPolicyChain(t, nil, nil, policyChainOptions{class: policysnapshot.ClassMutation})
	assertPolicyCode(t, rec, http.StatusServiceUnavailable, apierror.CodeSnapshotUnavailable)
	if metrics.last() != policysnapshot.MetricUnavailable {
		t.Fatalf("metric = %q", metrics.last())
	}
}

func TestUnit_PolicySnapshot_ReadClassRejectsMutationAge(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, func() time.Time { return time.Now().UTC().Add(-45 * time.Second) })
	env := issuePolicyEnvelope(t, iss, agentTestOrgID(), agentTestAgentID())

	mutationRec, _, _ := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{class: policysnapshot.ClassMutation})
	assertPolicyCode(t, mutationRec, http.StatusForbidden, apierror.CodeSnapshotExpired)

	readRec, _, _ := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{class: policysnapshot.ClassRead})
	if readRec.Code != http.StatusOK {
		t.Fatalf("read class status = %d body=%s", readRec.Code, readRec.Body.String())
	}
}

func TestUnit_PolicySnapshot_MissingContextsFailClosed(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	handler := PolicySnapshotMiddleware(policySnapshotConfig{
		fetcher: &mockPolicyFetcher{}, verifier: newPolicyVerifier(t, key, "v1", 1),
		class: policysnapshot.ClassMutation, logger: logger.Discard("proxy"),
	})(
		http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusOK) }),
	)

	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil))
	assertPolicyCode(t, rec, http.StatusInternalServerError, apierror.CodeServiceDegraded)

	agentCtx := WithAgent(context.Background(), auth.AgentRecord{ID: uuid.MustParse(agentTestAgentID()), OrgID: agentTestOrgUUID})
	req := httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil).WithContext(agentCtx)
	rec = httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	assertPolicyCode(t, rec, http.StatusInternalServerError, apierror.CodeServiceDegraded)

	authCtx := auth.WithContext(context.Background(), &auth.ValidateResult{OrgID: agentTestOrgUUID})
	req = httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil).WithContext(authCtx)
	rec = httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	assertPolicyCode(t, rec, http.StatusInternalServerError, apierror.CodeServiceDegraded)
}

func TestUnit_PolicySnapshot_InvalidAuthorizationHeader(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	handler := PolicySnapshotMiddleware(policySnapshotConfig{
		fetcher: &mockPolicyFetcher{}, verifier: newPolicyVerifier(t, key, "v1", 1),
		class: policysnapshot.ClassMutation, metrics: &recordingPolicyMetrics{},
		logger: logger.Discard("proxy"),
	})(
		http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusOK) }),
	)
	agentCtx := WithAgent(context.Background(), auth.AgentRecord{ID: uuid.MustParse(agentTestAgentID()), OrgID: agentTestOrgUUID})
	ctx := auth.WithContext(agentCtx, policyTestAuth())

	req := httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil).WithContext(ctx)
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	assertPolicyCode(t, rec, http.StatusUnauthorized, apierror.CodeInvalidToken)
}

func TestUnit_PolicySnapshot_NilEnvelopeFailsClosed(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	rec, _, metrics := runPolicyChain(t, &mockPolicyFetcher{}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{class: policysnapshot.ClassMutation})
	assertPolicyCode(t, rec, http.StatusServiceUnavailable, apierror.CodeSnapshotUnavailable)
	if metrics.last() != policysnapshot.MetricUnavailable {
		t.Fatalf("metric = %q want unavailable", metrics.last())
	}
}

func assertSnapshotEnvelopeMatches(t *testing.T, r *http.Request, env policysnapshot.Envelope) {
	t.Helper()
	if _, ok := PrincipalContextFromContext(r.Context()); ok {
		t.Error("principal context unexpectedly present")
	}
	if _, ok := PolicySnapshotClaimsFromContext(r.Context()); !ok {
		t.Error("claims missing from context")
	}
	gotEnv, ok := PolicySnapshotEnvelopeFromContext(r.Context())
	if !ok {
		t.Error("policy snapshot envelope missing from context")
		return
	}
	if gotEnv.GetKeyId() != env.KeyID {
		t.Errorf("policy snapshot key id = %q want %q", gotEnv.GetKeyId(), env.KeyID)
		return
	}
	if !bytes.Equal(gotEnv.GetPayload(), env.Payload) {
		t.Error("policy snapshot payload mismatch")
		return
	}
	if !bytes.Equal(gotEnv.GetSignature(), env.Signature) {
		t.Error("policy snapshot signature mismatch")
	}
}

func BenchmarkUnit_PolicySnapshotVerifiedEnvelopePath(b *testing.B) {
	envelope := policysnapshot.Envelope{
		Algorithm: policysnapshot.AlgorithmRS256,
		KeyID:     "v1",
		Payload:   bytes.Repeat([]byte("p"), 4096),
		Signature: bytes.Repeat([]byte("s"), 256),
	}
	claims := policysnapshot.Claims{
		SnapshotID: "snapshot-1", Digest: "digest-1", Permissions: 7,
	}
	base := WithPrincipalContext(context.Background(), &authv1.PrincipalContext{
		OrgId:       "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
		AgentId:     "12345678-1234-4abc-8def-1234567890ab",
		Permissions: 1,
	})
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		protoEnvelope := verifiedProtoEnvelope(&envelope)
		ctx := withVerifiedSnapshot(base, claims, protoEnvelope)
		if got, ok := PolicySnapshotEnvelopeFromContext(ctx); !ok || got.GetKeyId() != envelope.KeyID {
			b.Fatal("policy snapshot envelope context mismatch")
		}
	}
}

func BenchmarkUnit_PolicySnapshotEnvelopeContext(b *testing.B) {
	envelope := &authv1.PolicySnapshotEnvelope{
		Algorithm: policysnapshot.AlgorithmRS256,
		KeyId:     "v1",
		Payload:   bytes.Repeat([]byte("p"), 4096),
		Signature: bytes.Repeat([]byte("s"), 256),
	}
	base := context.Background()
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ctx := WithPolicySnapshotEnvelope(base, envelope)
		if got, ok := PolicySnapshotEnvelopeFromContext(ctx); !ok || got.GetKeyId() != envelope.KeyId {
			b.Fatal("policy snapshot envelope context mismatch")
		}
	}
}

func TestUnit_PolicySnapshot_SucceedsWithoutPrincipalContext(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, nil)
	ver := newPolicyVerifier(t, key, "v1", 1)
	env := issuePolicyEnvelope(t, iss, agentTestOrgID(), agentTestAgentID())

	metrics := &recordingPolicyMetrics{}
	handler := PolicySnapshotMiddleware(policySnapshotConfig{
		fetcher: &mockPolicyFetcher{envelope: &env}, verifier: ver,
		class: policysnapshot.ClassMutation, metrics: metrics, logger: logger.Discard("proxy"),
	})(
		http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			assertSnapshotEnvelopeMatches(t, r, env)
			w.WriteHeader(http.StatusOK)
		}),
	)
	agentCtx := WithAgent(context.Background(), auth.AgentRecord{ID: uuid.MustParse(agentTestAgentID()), OrgID: agentTestOrgUUID})
	ctx := auth.WithContext(agentCtx, policyTestAuth())
	req := httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil)
	req.Header.Set("Authorization", "Bearer ibex_pat_test")
	req = req.WithContext(ctx)

	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d body=%s", rec.Code, rec.Body.String())
	}
	if metrics.last() != policysnapshot.MetricIssued {
		t.Fatalf("metric = %q want issued", metrics.last())
	}
}
