package grpcserver

import (
	"context"
	"testing"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type stubTokenValidator struct {
	fn func(context.Context, string) (*authv1.ValidateTokenResponse, error)
}

func (s *stubTokenValidator) Validate(ctx context.Context, accessToken string) (*authv1.ValidateTokenResponse, error) {
	return s.fn(ctx, accessToken)
}

// callCreateToken drives ic with a CreateToken request and returns the handler
// error.
func callCreateToken(ic grpc.UnaryServerInterceptor, ctx context.Context, handler grpc.UnaryHandler) error {
	_, err := ic(ctx, &authv1.CreateTokenRequest{},
		&grpc.UnaryServerInfo{FullMethod: "/ibex.auth.v1.AuthService/CreateToken"}, handler)
	return err
}

// bearerContext carries a single authorization header into an incoming context.
func bearerContext(header string) context.Context {
	return metadata.NewIncomingContext(context.Background(), metadata.Pairs("authorization", header))
}

func TestAuthzUnaryInterceptor_skipsValidateToken(t *testing.T) {
	t.Parallel()

	called := false
	ic := AuthzUnaryInterceptor(&stubTokenValidator{fn: func(context.Context, string) (*authv1.ValidateTokenResponse, error) {
		t.Fatal("validator should not run for ValidateToken")
		return nil, nil
	}})

	_, err := ic(context.Background(), &authv1.CreateTokenRequest{},
		&grpc.UnaryServerInfo{FullMethod: "/ibex.auth.v1.AuthService/ValidateToken"},
		func(ctx context.Context, req any) (any, error) {
			called = true
			return &authv1.ValidateTokenResponse{}, nil
		},
	)
	if err != nil || !called {
		t.Fatalf("err=%v called=%v", err, called)
	}
}

func TestAuthzUnaryInterceptor_validBearer(t *testing.T) {
	t.Parallel()

	tokenID := "tok-1"
	userID := "user-1"
	agentID := "agent-1"
	ic := AuthzUnaryInterceptor(&stubTokenValidator{fn: func(_ context.Context, bearer string) (*authv1.ValidateTokenResponse, error) {
		if bearer != "secret" {
			t.Fatalf("bearer: %q", bearer)
		}
		return &authv1.ValidateTokenResponse{
			OrgId: "org-1", Permissions: 7, TokenId: &tokenID, UserId: &userID, AgentId: &agentID,
		}, nil
	}})

	ctx := bearerContext("Bearer secret")
	var gotCaller CallerContext
	err := callCreateToken(ic, ctx, func(ctx context.Context, req any) (any, error) {
		c, ok := CallerFromContext(ctx)
		if !ok {
			t.Fatal("missing caller")
		}
		gotCaller = c
		return &authv1.CreateTokenResponse{}, nil
	})
	if err != nil {
		t.Fatalf("interceptor: %v", err)
	}
	if gotCaller.OrgID != "org-1" {
		t.Fatalf("org: %s", gotCaller.OrgID)
	}
	if gotCaller.TokenID != tokenID {
		t.Fatalf("token: %s", gotCaller.TokenID)
	}
	if gotCaller.UserID != userID {
		t.Fatalf("user: %s", gotCaller.UserID)
	}
	if gotCaller.AgentID != agentID {
		t.Fatalf("agent: %s", gotCaller.AgentID)
	}
}

func TestBearerFromMetadata(t *testing.T) {
	t.Parallel()

	tests := []struct {
		name     string
		ctx      context.Context
		wantCode codes.Code
		wantTok  string
	}{
		{
			name:     "missing metadata",
			ctx:      context.Background(),
			wantCode: codes.Unauthenticated,
		},
		{
			name:     "missing authorization header",
			ctx:      metadata.NewIncomingContext(context.Background(), metadata.Pairs("other", "x")),
			wantCode: codes.Unauthenticated,
		},
		{
			name:     "invalid prefix",
			ctx:      bearerContext("Token x"),
			wantCode: codes.Unauthenticated,
		},
		{
			name:     "empty bearer",
			ctx:      bearerContext("Bearer "),
			wantCode: codes.Unauthenticated,
		},
		{
			name:     "ok",
			ctx:      bearerContext("Bearer  pat-token "),
			wantCode: codes.OK,
			wantTok:  "pat-token",
		},
	}

	for _, tc := range tests {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()

			got, err := bearerFromMetadata(tc.ctx)

			if tc.wantCode == codes.OK {
				if err != nil || got != tc.wantTok {
					t.Fatalf("got %q err=%v", got, err)
				}
				return
			}
			if status.Code(err) != tc.wantCode {
				t.Fatalf("code: got %v want %v", status.Code(err), tc.wantCode)
			}
		})
	}
}

func TestAuthzUnaryInterceptor_invalidBearer(t *testing.T) {
	t.Parallel()

	ic := AuthzUnaryInterceptor(&stubTokenValidator{fn: func(context.Context, string) (*authv1.ValidateTokenResponse, error) {
		return nil, token.ErrUnauthenticated
	}})

	ctx := bearerContext("Bearer bad")
	err := callCreateToken(ic, ctx, func(context.Context, any) (any, error) { return nil, nil })
	if status.Code(err) != codes.Unauthenticated {
		t.Fatalf("code: %v", status.Code(err))
	}
}

func TestAuthzUnaryInterceptor_serviceTokenIsLimitedToLifecycleMethods(t *testing.T) {
	t.Parallel()

	const serviceSecret = "service-secret-0123456789abcdef0123456789"
	called := false
	ic := AuthzUnaryInterceptorWithServiceCredentials(
		noPATValidator(t),
		&stubServiceCredentialValidator{fn: func(_ context.Context, raw string) (token.ServiceCredential, error) {
			if raw != serviceSecret {
				return token.ServiceCredential{}, token.ErrInvalidServiceCredential
			}
			return token.ServiceCredential{
				OrgID: "org-1", Purpose: token.ServiceCredentialPurposeLifecycle,
			}, nil
		}},
	)
	tokenOnlyCtx := metadata.NewIncomingContext(context.Background(), metadata.Pairs(serviceTokenMetadataKey, serviceSecret))
	ctx := metadata.NewIncomingContext(context.Background(), metadata.Pairs(
		serviceTokenMetadataKey, serviceSecret,
		expectedOrgMetadataKey, "org-1",
	))
	_, err := ic(ctx, &authv1.ValidateOperatorSessionRequest{}, &grpc.UnaryServerInfo{FullMethod: "/ibex.auth.v1.AuthService/ValidateOperatorSession"}, func(context.Context, any) (any, error) {
		called = true
		return &authv1.ValidateOperatorSessionResponse{}, nil
	})
	if err != nil || !called {
		t.Fatalf("service lifecycle call: err=%v called=%v", err, called)
	}

	called = false
	err = callCreateToken(ic, tokenOnlyCtx, func(context.Context, any) (any, error) {
		called = true
		return nil, nil
	})
	if status.Code(err) != codes.Unauthenticated || called {
		t.Fatalf("service token must not authorize management RPC: err=%v called=%v", err, called)
	}
}

func TestMetricsUnaryInterceptor(t *testing.T) {
	t.Parallel()

	reg := testAuthRegistry()
	ic := MetricsUnaryInterceptor(reg)

	_, err := ic(context.Background(), nil,
		&grpc.UnaryServerInfo{FullMethod: "/ibex.auth.v1.AuthService/ValidateToken"},
		func(context.Context, any) (any, error) {
			return nil, status.Error(codes.InvalidArgument, "bad")
		},
	)
	if status.Code(err) != codes.InvalidArgument {
		t.Fatalf("handler err: %v", err)
	}
}

func TestShortGRPCMethod(t *testing.T) {
	t.Parallel()

	if got := shortGRPCMethod("/ibex.auth.v1.AuthService/ValidateToken"); got != "ValidateToken" {
		t.Fatalf("got %q", got)
	}
	if got := shortGRPCMethod("ValidateToken"); got != "ValidateToken" {
		t.Fatalf("got %q", got)
	}
}
