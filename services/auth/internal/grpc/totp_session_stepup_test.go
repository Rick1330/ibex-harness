package grpcserver

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/services/auth/internal/service"
	"github.com/Rick1330/ibex-harness/services/auth/internal/sessionjwt"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

func validSessionStepUpRequest(orgID string) *authv1.CreateSessionStepUpTokenRequest {
	return &authv1.CreateSessionStepUpTokenRequest{
		OrgId: orgID, AccessToken: "access", TotpCode: "123456", Action: "operator.agents.activate.v1",
	}
}

func assertNoValidationOrStepCalls(t *testing.T, sess *fakeSessionIssuer, ft *fakeTotp) {
	t.Helper()
	if sess.validateCalls != 0 || ft.stepCalls != 0 {
		t.Fatalf("unauthorized call reached validation/totp: validate=%d step=%d", sess.validateCalls, ft.stepCalls)
	}
}

func assertNoStepUpCall(t *testing.T, ft *fakeTotp) {
	t.Helper()
	if ft.stepCalls != 0 {
		t.Fatalf("step-up called %d times", ft.stepCalls)
	}
}

func TestCreateSessionStepUpToken_RequiresPorts(t *testing.T) {
	t.Parallel()
	ctx := assertedOrgContext(t, "org")
	req := validSessionStepUpRequest("org")
	if _, err := totpServer(t, nil, nil).CreateSessionStepUpToken(ctx, req); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("nil totp: %v", err)
	}
	if _, err := totpServer(t, &fakeTotp{}, nil).CreateSessionStepUpToken(ctx, req); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("nil issuer: %v", err)
	}
	refreshOnly := &refreshOnlyIssuer{sessionIssuerPort: &fakeSessionIssuer{}}
	if _, err := totpServer(t, &fakeTotp{}, refreshOnly).CreateSessionStepUpToken(ctx, req); status.Code(err) != codes.FailedPrecondition {
		t.Fatalf("non-lifecycle issuer: %v", err)
	}
}

func TestCreateSessionStepUpToken_RequiresServiceOrgAssertion(t *testing.T) {
	t.Parallel()
	ft := &fakeTotp{}
	sess := &fakeSessionIssuer{
		accessProof: sessionjwt.Claims{Subject: "user", OrgID: "org", SessionID: "sid"},
	}
	srv := totpServer(t, ft, sess)
	req := validSessionStepUpRequest("org")
	if _, err := srv.CreateSessionStepUpToken(context.Background(), req); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("no expected org: %v", err)
	}
	patOnly := ContextWithCaller(context.Background(), CallerContext{OrgID: "org", UserID: "user"})
	if _, err := srv.CreateSessionStepUpToken(patOnly, req); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("PAT caller: %v", err)
	}
	otherReq := validSessionStepUpRequest("other")
	if _, err := srv.CreateSessionStepUpToken(assertedOrgContext(t, "org"), otherReq); status.Code(err) != codes.PermissionDenied {
		t.Fatalf("org mismatch: %v", err)
	}
	assertNoValidationOrStepCalls(t, sess, ft)
}

func TestCreateSessionStepUpToken_ValidatesInputs(t *testing.T) {
	t.Parallel()
	ft := &fakeTotp{}
	sess := &fakeSessionIssuer{}
	srv := totpServer(t, ft, sess)
	ctx := assertedOrgContext(t, "org")
	cases := []struct {
		name string
		req  *authv1.CreateSessionStepUpTokenRequest
	}{
		{"empty access", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", TotpCode: "123456", Action: "a"}},
		{"empty code", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a", Action: "a"}},
		{"empty action", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a", TotpCode: "123456"}},
		{"long action", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a", TotpCode: "123456", Action: strings.Repeat("a", 129)}},
		{"long access", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: strings.Repeat("a", 4097), TotpCode: "123456", Action: "a"}},
		{"bad action char", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a", TotpCode: "123456", Action: "operator agents"}},
		{"bad access char", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a/b", TotpCode: "123456", Action: "a"}},
		{"bad code char", &authv1.CreateSessionStepUpTokenRequest{OrgId: "org", AccessToken: "a", TotpCode: "12 456", Action: "a"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			if _, err := srv.CreateSessionStepUpToken(ctx, tc.req); status.Code(err) != codes.InvalidArgument {
				t.Fatalf("code: got %v want InvalidArgument", status.Code(err))
			}
		})
	}
	assertNoValidationOrStepCalls(t, sess, ft)
}

func TestCreateSessionStepUpToken_RejectsExpiredAccessToken(t *testing.T) {
	t.Parallel()
	sess := &fakeSessionIssuer{accessProofErr: sessionjwt.ErrExpired}
	_, err := totpServer(t, &fakeTotp{}, sess).CreateSessionStepUpToken(
		assertedOrgContext(t, "org"), validSessionStepUpRequest("org"),
	)
	requireCode(t, err, codes.Unauthenticated, "expired access")
}

func TestCreateSessionStepUpToken_MapsAccessStoreFailure(t *testing.T) {
	t.Parallel()
	sess := &fakeSessionIssuer{accessProofErr: errors.New("store down")}
	_, err := totpServer(t, &fakeTotp{}, sess).CreateSessionStepUpToken(
		assertedOrgContext(t, "org"), validSessionStepUpRequest("org"),
	)
	requireCode(t, err, codes.Unavailable, "access store failure")
}

func TestCreateSessionStepUpToken_RejectsIncompleteClaims(t *testing.T) {
	t.Parallel()
	cases := []struct {
		name   string
		claims sessionjwt.Claims
	}{
		{"missing subject", sessionjwt.Claims{OrgID: "org", SessionID: "sid"}},
		{"missing session", sessionjwt.Claims{OrgID: "org", Subject: "user"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			ft := &fakeTotp{}
			sess := &fakeSessionIssuer{accessProof: tc.claims}
			_, err := totpServer(t, ft, sess).CreateSessionStepUpToken(
				assertedOrgContext(t, "org"), validSessionStepUpRequest("org"),
			)
			requireCode(t, err, codes.Unauthenticated, tc.name)
			assertNoStepUpCall(t, ft)
		})
	}
}

func TestCreateSessionStepUpToken_RejectsForeignOrgClaims(t *testing.T) {
	t.Parallel()
	ft := &fakeTotp{}
	sess := &fakeSessionIssuer{
		accessProof: sessionjwt.Claims{OrgID: "other", Subject: "user", SessionID: "sid"},
	}
	_, err := totpServer(t, ft, sess).CreateSessionStepUpToken(
		assertedOrgContext(t, "org"), validSessionStepUpRequest("org"),
	)
	requireCode(t, err, codes.PermissionDenied, "org mismatch claims")
	assertNoStepUpCall(t, ft)
}

func TestCreateSessionStepUpToken_SuccessBindsSessionClaims(t *testing.T) {
	t.Parallel()
	now := time.Now().UTC().Add(time.Minute)
	ft := &fakeTotp{stepTok: "step-token", stepExp: now}
	sess := &fakeSessionIssuer{accessProof: sessionjwt.Claims{
		Subject: "user-1", OrgID: "org", SessionID: "session-1", Permissions: 42,
	}}
	req := &authv1.CreateSessionStepUpTokenRequest{
		OrgId: "org", AccessToken: " access-token ", TotpCode: " 123456 ", Action: "operator.agents.activate.v1",
	}
	resp, err := totpServer(t, ft, sess).CreateSessionStepUpToken(assertedOrgContext(t, "org"), req)
	if err != nil {
		t.Fatalf("success: %v", err)
	}
	if resp.GetStepUpToken() != "step-token" || !resp.GetExpiresAt().AsTime().Equal(now) {
		t.Fatalf("response: %+v", resp)
	}
	if string(sess.validatedToken) != "access-token" {
		t.Fatalf("validated token: %q", sess.validatedToken)
	}
	want := service.CreateStepUpParams{
		OrgID: "org", UserID: "user-1", Code: "123456", Permissions: 42,
		SessionID: "session-1", Action: "operator.agents.activate.v1",
	}
	if ft.stepCalls != 1 || ft.stepParams != want {
		t.Fatalf("create step up params: calls=%d got=%+v want=%+v", ft.stepCalls, ft.stepParams, want)
	}
}

func TestCreateSessionStepUpToken_MapsTotpErrors(t *testing.T) {
	t.Parallel()
	ctx := assertedOrgContext(t, "org")
	sess := &fakeSessionIssuer{accessProof: sessionjwt.Claims{
		Subject: "user-1", OrgID: "org", SessionID: "session-1", Permissions: 42,
	}}
	req := validSessionStepUpRequest("org")
	cases := []struct {
		err  error
		want codes.Code
	}{
		{service.ErrTOTPInvalidCode, codes.Unauthenticated},
		{service.ErrTOTPLockedOut, codes.ResourceExhausted},
		{service.ErrTOTPNotEnrolled, codes.FailedPrecondition},
		{service.ErrTOTPUnavailable, codes.Unavailable},
	}
	for _, tc := range cases {
		ft := &fakeTotp{stepErr: tc.err}
		_, err := totpServer(t, ft, sess).CreateSessionStepUpToken(ctx, req)
		if status.Code(err) != tc.want {
			t.Fatalf("%v: got %v want %v", tc.err, status.Code(err), tc.want)
		}
	}
}

func TestCreateSessionStepUpToken_AcceptsJWTLengthAccessToken(t *testing.T) {
	t.Parallel()
	token := strings.Repeat("a", 300) + "." + strings.Repeat("b", 600) + "." + strings.Repeat("c", 342)
	ft := &fakeTotp{stepTok: "step", stepExp: time.Now().UTC().Add(time.Minute)}
	sess := &fakeSessionIssuer{accessProof: sessionjwt.Claims{
		Subject: "user-1", OrgID: "org", SessionID: "session-1", Permissions: 42,
	}}
	req := &authv1.CreateSessionStepUpTokenRequest{
		OrgId: "org", AccessToken: token, TotpCode: "123456", Action: "operator.agents.activate.v1",
	}
	if _, err := totpServer(t, ft, sess).CreateSessionStepUpToken(assertedOrgContext(t, "org"), req); err != nil {
		t.Fatalf("JWT-length access token rejected: %v", err)
	}
	if string(sess.validatedToken) != token {
		t.Fatal("validated token mismatch")
	}
}
