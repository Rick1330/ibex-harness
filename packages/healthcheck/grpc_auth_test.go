package healthcheck

import (
	"context"
	"errors"
	"testing"
	"time"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type mockAuthClient struct {
	err error
}

func (m *mockAuthClient) ValidateToken(context.Context, *authv1.ValidateTokenRequest, ...grpc.CallOption) (*authv1.ValidateTokenResponse, error) {
	return nil, m.err
}

func (m *mockAuthClient) ValidateAgent(context.Context, *authv1.ValidateAgentRequest, ...grpc.CallOption) (*authv1.ValidateAgentResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) CreateToken(context.Context, *authv1.CreateTokenRequest, ...grpc.CallOption) (*authv1.CreateTokenResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) RevokeToken(context.Context, *authv1.RevokeTokenRequest, ...grpc.CallOption) (*authv1.RevokeTokenResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) ListTokens(context.Context, *authv1.ListTokensRequest, ...grpc.CallOption) (*authv1.ListTokensResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) CreateProviderCredential(
	context.Context, *authv1.CreateProviderCredentialRequest, ...grpc.CallOption,
) (*authv1.CreateProviderCredentialResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) GetProviderCredential(
	context.Context, *authv1.GetProviderCredentialRequest, ...grpc.CallOption,
) (*authv1.GetProviderCredentialResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) DeleteProviderCredential(
	context.Context, *authv1.DeleteProviderCredentialRequest, ...grpc.CallOption,
) (*authv1.DeleteProviderCredentialResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) ListProviderCredentials(
	context.Context, *authv1.ListProviderCredentialsRequest, ...grpc.CallOption,
) (*authv1.ListProviderCredentialsResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) BeginTotpEnrollment(
	context.Context, *authv1.BeginTotpEnrollmentRequest, ...grpc.CallOption,
) (*authv1.BeginTotpEnrollmentResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) ConfirmTotpEnrollment(
	context.Context, *authv1.ConfirmTotpEnrollmentRequest, ...grpc.CallOption,
) (*authv1.ConfirmTotpEnrollmentResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) CreateStepUpToken(
	context.Context, *authv1.CreateStepUpTokenRequest, ...grpc.CallOption,
) (*authv1.CreateStepUpTokenResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) CreateSessionStepUpToken(
	context.Context, *authv1.CreateSessionStepUpTokenRequest, ...grpc.CallOption,
) (*authv1.CreateSessionStepUpTokenResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) IssueOperatorSession(
	context.Context, *authv1.IssueOperatorSessionRequest, ...grpc.CallOption,
) (*authv1.IssueOperatorSessionResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) ValidateOperatorSession(
	context.Context, *authv1.ValidateOperatorSessionRequest, ...grpc.CallOption,
) (*authv1.ValidateOperatorSessionResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) RevokeOperatorSession(
	context.Context, *authv1.RevokeOperatorSessionRequest, ...grpc.CallOption,
) (*authv1.RevokeOperatorSessionResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) ConsumeStepUp(
	context.Context, *authv1.ConsumeStepUpRequest, ...grpc.CallOption,
) (*authv1.ConsumeStepUpResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func (m *mockAuthClient) IssuePolicySnapshot(
	context.Context, *authv1.IssuePolicySnapshotRequest, ...grpc.CallOption,
) (*authv1.IssuePolicySnapshotResponse, error) {
	return nil, status.Error(codes.Unimplemented, "not used")
}

func TestAuthGRPC_UnauthenticatedIsHealthy(t *testing.T) {
	t.Parallel()
	client := &mockAuthClient{err: status.Error(codes.Unauthenticated, "invalid token")}
	err := AuthGRPC(client, time.Second)(context.Background())
	if err != nil {
		t.Fatalf("expected nil, got %v", err)
	}
}

func TestAuthGRPC_UnavailableFails(t *testing.T) {
	t.Parallel()
	client := &mockAuthClient{err: status.Error(codes.Unavailable, "down")}
	err := AuthGRPC(client, time.Second)(context.Background())
	if err == nil {
		t.Fatal("expected error")
	}
}

func TestAuthGRPC_NilClient(t *testing.T) {
	t.Parallel()
	err := AuthGRPC(nil, time.Second)(context.Background())
	if !errors.Is(err, ErrAuthGRPCClientNotConfigured) {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestAuthGRPC_successResponse(t *testing.T) {
	t.Parallel()

	client := &mockAuthClient{}
	err := AuthGRPC(client, time.Second)(context.Background())
	if err != nil {
		t.Fatalf("expected nil: %v", err)
	}
}

func TestAuthGRPC_timeout(t *testing.T) {
	t.Parallel()

	ctx, cancel := context.WithDeadline(context.Background(), time.Now().Add(-time.Second))
	defer cancel()

	client := &mockAuthClient{err: status.Error(codes.Unavailable, "slow")}
	err := AuthGRPC(client, time.Millisecond)(ctx)
	if !errors.Is(err, ErrAuthGRPCReadinessTimeout) {
		t.Fatalf("unexpected: %v", err)
	}
}

func TestAuthGRPC_defaultTimeout(t *testing.T) {
	t.Parallel()

	checker := AuthGRPC(&mockAuthClient{err: status.Error(codes.Unauthenticated, "bad")}, 0)
	if err := checker(context.Background()); err != nil {
		t.Fatalf("expected healthy unauthenticated: %v", err)
	}
}
