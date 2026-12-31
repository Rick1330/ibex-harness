package http

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	apierror "github.com/Rick1330/ibex-harness/packages/apierror"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/policysnapshot"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/config"
	"github.com/google/uuid"
)

func TestUnit_ProtectedRoutesRequirePolicySnapshot(t *testing.T) {
	t.Parallel()
	validator := &mockValidator{}

	cases := []struct {
		name string
		deps RouterDeps
		want bool
	}{
		{name: "no validator", deps: RouterDeps{}, want: false},
		{
			name: "development optional",
			deps: RouterDeps{Config: config.Config{Environment: "development"}, Validator: validator},
			want: false,
		},
		{
			name: "staging requires both",
			deps: RouterDeps{Config: config.Config{Environment: "staging"}, Validator: validator},
			want: true,
		},
		{
			name: "production requires both",
			deps: RouterDeps{Config: config.Config{Environment: "production"}, Validator: validator},
			want: true,
		},
		{
			name: "fetcher alone insufficient",
			deps: RouterDeps{
				Config: config.Config{Environment: "production"}, Validator: validator,
				PolicySnapshotFetcher: &mockPolicyFetcher{},
			},
			want: true,
		},
		{
			name: "verifier alone insufficient",
			deps: RouterDeps{
				Config: config.Config{Environment: "production"}, Validator: validator,
				PolicySnapshotVerifier: newPolicyVerifier(t, policyTestKeyPair(t), "v1", 1),
			},
			want: true,
		},
		{
			name: "production satisfied",
			deps: RouterDeps{
				Config: config.Config{Environment: "production"}, Validator: validator,
				PolicySnapshotFetcher:  &mockPolicyFetcher{},
				PolicySnapshotVerifier: newPolicyVerifier(t, policyTestKeyPair(t), "v1", 1),
			},
			want: false,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			if got := protectedRoutesRequirePolicySnapshot(tc.deps); got != tc.want {
				t.Fatalf("got %v want %v", got, tc.want)
			}
		})
	}
}

func TestUnit_NewRouter_ProtectedProfilesRequirePolicySnapshot(t *testing.T) {
	t.Parallel()
	for _, environment := range []string{"staging", "production"} {
		t.Run(environment, func(t *testing.T) {
			deps := defaultChatRouterDeps(t)
			deps.Config.Environment = environment
			deps.PolicySnapshotFetcher = nil
			deps.PolicySnapshotVerifier = nil
			if _, err := NewRouter(deps); err == nil || !strings.Contains(err.Error(), "requires policy snapshot fetcher and verifier") {
				t.Fatalf("NewRouter error=%v, want missing policy snapshot failure", err)
			}
		})
	}
}

func TestUnit_ProtectedAuthWrappers_PolicyStage(t *testing.T) {
	t.Parallel()
	wired := protectedRouteDeps{
		policyFetcher:  &mockPolicyFetcher{},
		policyVerifier: newPolicyVerifier(t, policyTestKeyPair(t), "v1", 1),
	}
	mw := protectedAuthWrappers(wired)
	if mw.policyMutation == nil || mw.policyRead == nil {
		t.Fatal("expected policy middlewares when fetcher and verifier are wired")
	}
	mw = protectedAuthWrappers(protectedRouteDeps{})
	if mw.policyMutation != nil || mw.policyRead != nil {
		t.Fatal("expected nil policy middlewares without fetcher/verifier")
	}
	if !newChatCompletionHandler(wired).policySnapshotRequired {
		t.Fatal("policySnapshotRequired=false with fetcher and verifier wired")
	}
	if newChatCompletionHandler(protectedRouteDeps{}).policySnapshotRequired {
		t.Fatal("policySnapshotRequired=true without fetcher and verifier wired")
	}
}

func issueBindingEnvelope(t *testing.T, iss *policysnapshot.Issuer, subjectID string, permissions int64) policysnapshot.Envelope {
	t.Helper()
	env, err := iss.Issue(policysnapshot.IssueParams{
		OrgID: agentTestOrgID(), SubjectID: subjectID, AgentID: agentTestAgentID(), Permissions: permissions,
	})
	if err != nil {
		t.Fatalf("Issue: %v", err)
	}
	return env
}

func TestUnit_PolicySnapshot_InvalidAuthorizationHeaderPrecedesMissingSubjectContext(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	fetcher := &mockPolicyFetcher{}
	metrics := &recordingPolicyMetrics{}
	reached := false
	handler := PolicySnapshotMiddleware(policySnapshotConfig{
		fetcher: fetcher, verifier: newPolicyVerifier(t, key, "v1", 1),
		class: policysnapshot.ClassMutation, metrics: metrics,
		logger: logger.Discard("proxy"),
	})(
		http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			reached = true
			w.WriteHeader(http.StatusOK)
		}),
	)
	agentCtx := WithAgent(context.Background(), auth.AgentRecord{ID: uuid.MustParse(agentTestAgentID()), OrgID: agentTestOrgUUID})
	authRes := policyTestAuth()
	authRes.UserID = ""
	authRes.TokenID = ""
	ctx := auth.WithContext(agentCtx, authRes)

	req := httptest.NewRequest(http.MethodGet, "/v1/internal/auth-probe", nil).WithContext(ctx)
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	assertPolicyCode(t, rec, http.StatusUnauthorized, apierror.CodeInvalidToken)
	if reached {
		t.Fatal("terminal handler ran on invalid Authorization header")
	}
	if fetcher.calls != 0 {
		t.Fatalf("fetcher calls = %d, want 0", fetcher.calls)
	}
	if metrics.last() != policysnapshot.MetricInvalidToken {
		t.Fatalf("metric = %q want %q", metrics.last(), policysnapshot.MetricInvalidToken)
	}
}

func TestUnit_PolicySnapshot_BindingMismatchesFailClosed(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	ver := newPolicyVerifier(t, key, "v1", 1)

	cases := []struct {
		name        string
		subjectID   string
		permissions int64
		mutateAuth  func(*auth.ValidateResult)
		wantMetric  string
	}{
		{
			name:        "subject mismatch with default user auth",
			subjectID:   "different-subject",
			permissions: policyTestPermissions,
			wantMetric:  policysnapshot.MetricSubjectMismatch,
		},
		{
			name:        "snapshot permissions narrower than token",
			subjectID:   policyTestSubjectID,
			permissions: policyTestPermissions,
			mutateAuth:  func(a *auth.ValidateResult) { a.Permissions = policyTestPermissions + 1 },
			wantMetric:  policySnapshotMetricPermissionMismatch,
		},
		{
			name:        "snapshot permissions wider than token",
			subjectID:   policyTestSubjectID,
			permissions: policyTestPermissions + 1,
			wantMetric:  policySnapshotMetricPermissionMismatch,
		},
		{
			name:        "service token subject mismatch",
			subjectID:   "different-service-token-subject",
			permissions: policyTestPermissions,
			mutateAuth: func(a *auth.ValidateResult) {
				a.UserID = ""
				a.TokenID = policyTestTokenID
			},
			wantMetric: policysnapshot.MetricSubjectMismatch,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			iss := newPolicyIssuer(t, key, "v1", 1, nil)
			env := issueBindingEnvelope(t, iss, tc.subjectID, tc.permissions)
			authRes := policyTestAuth()
			if tc.mutateAuth != nil {
				tc.mutateAuth(authRes)
			}
			fetcher := &mockPolicyFetcher{envelope: &env}
			rec, capture, metrics := runPolicyChain(t, fetcher, ver, policyChainOptions{
				class: policysnapshot.ClassMutation, auth: authRes,
			})
			assertPolicyCode(t, rec, http.StatusForbidden, apierror.CodeSnapshotSignatureInvalid)
			if metrics.last() != tc.wantMetric {
				t.Fatalf("metric = %q want %q", metrics.last(), tc.wantMetric)
			}
			if capture.hasClaims || capture.principal != nil {
				t.Fatal("terminal handler ran on binding mismatch")
			}
			if fetcher.calls != 1 {
				t.Fatalf("fetcher calls = %d want 1", fetcher.calls)
			}
		})
	}
}

func TestUnit_PolicySnapshot_ServiceTokenBindsTokenID(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, nil)
	env := issueBindingEnvelope(t, iss, policyTestTokenID, policyTestPermissions)
	authRes := policyTestAuth()
	authRes.UserID = ""
	authRes.TokenID = policyTestTokenID

	rec, capture, metrics := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{
		class: policysnapshot.ClassMutation, auth: authRes,
	})
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d body=%s", rec.Code, rec.Body.String())
	}
	if !capture.hasClaims || capture.claims.SubjectID != policyTestTokenID {
		t.Fatalf("claims = %+v", capture.claims)
	}
	if metrics.last() != policysnapshot.MetricIssued {
		t.Fatalf("metric = %q want issued", metrics.last())
	}
}

func TestUnit_PolicySnapshot_UserTokenBindsUserIDNotTokenID(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	iss := newPolicyIssuer(t, key, "v1", 1, nil)
	ver := newPolicyVerifier(t, key, "v1", 1)

	cases := []struct {
		name    string
		subject string
		wantOK  bool
	}{
		{"user id subject accepted", policyTestSubjectID, true},
		{"token id subject rejected", policyTestTokenID, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			env := issueBindingEnvelope(t, iss, tc.subject, policyTestPermissions)
			rec, capture, metrics := runPolicyChain(t, &mockPolicyFetcher{envelope: &env}, ver, policyChainOptions{class: policysnapshot.ClassMutation})
			if tc.wantOK {
				if rec.Code != http.StatusOK {
					t.Fatalf("status = %d body=%s", rec.Code, rec.Body.String())
				}
				if !capture.hasClaims {
					t.Fatal("claims missing from context")
				}
				if metrics.last() != policysnapshot.MetricIssued {
					t.Fatalf("metric = %q want issued", metrics.last())
				}
				return
			}
			assertPolicyCode(t, rec, http.StatusForbidden, apierror.CodeSnapshotSignatureInvalid)
			if metrics.last() != policysnapshot.MetricSubjectMismatch {
				t.Fatalf("metric = %q want %q", metrics.last(), policysnapshot.MetricSubjectMismatch)
			}
		})
	}
}

func TestUnit_PolicySnapshot_MissingSubjectContextFailsClosed(t *testing.T) {
	t.Parallel()
	key := policyTestKeyPair(t)
	authRes := policyTestAuth()
	authRes.UserID = ""
	authRes.TokenID = ""

	rec, capture, metrics := runPolicyChain(t, &mockPolicyFetcher{}, newPolicyVerifier(t, key, "v1", 1), policyChainOptions{
		class: policysnapshot.ClassMutation, auth: authRes,
	})
	assertPolicyCode(t, rec, http.StatusInternalServerError, apierror.CodeServiceDegraded)
	if !strings.Contains(rec.Body.String(), "missing subject context") {
		t.Fatalf("body = %s, want missing subject context detail", rec.Body.String())
	}
	if capture.hasClaims || capture.principal != nil {
		t.Fatal("terminal handler ran with missing subject context")
	}
	if len(metrics.results) != 0 {
		t.Fatalf("metrics = %v, want none recorded", metrics.results)
	}
}
