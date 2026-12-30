package grpcserver

import (
	"context"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"google.golang.org/grpc/metadata"
)

func TestServiceMethodPurpose(t *testing.T) {
	t.Parallel()
	cases := []struct {
		method string
		want   string
		ok     bool
	}{
		{"/ibex.auth.v1.AuthService/IssueOperatorSession", token.ServiceCredentialPurposeIssue, true},
		{"/ibex.auth.v1.AuthService/ValidateOperatorSession", token.ServiceCredentialPurposeLifecycle, true},
		{"/ibex.auth.v1.AuthService/RevokeOperatorSession", token.ServiceCredentialPurposeLifecycle, true},
		{"/ibex.auth.v1.AuthService/ConsumeStepUp", token.ServiceCredentialPurposeLifecycle, true},
		{"/ibex.auth.v1.AuthService/CreateSessionStepUpToken", token.ServiceCredentialPurposeLifecycle, true},
		{"/ibex.auth.v1.AuthService/ValidateToken", "", false},
		{"/ibex.auth.v1.AuthService/CreateToken", "", false},
	}
	for _, tc := range cases {
		got, ok := serviceMethodPurpose(tc.method)
		if ok != tc.ok || got != tc.want {
			t.Fatalf("%s: got (%q, %v) want (%q, %v)", tc.method, got, ok, tc.want, tc.ok)
		}
	}
}

func TestServiceTokenFromMetadata(t *testing.T) {
	t.Parallel()
	valid := strings.Repeat("s", token.MinServiceCredentialBytes)
	cases := []struct {
		name    string
		ctx     context.Context
		raw     string
		present bool
		wantErr bool
	}{
		{name: "no metadata", ctx: context.Background()},
		{
			name: "absent",
			ctx:  metadata.NewIncomingContext(context.Background(), metadata.Pairs("authorization", "Bearer pat")),
		},
		{
			name:    "single",
			ctx:     metadata.NewIncomingContext(context.Background(), metadata.Pairs(serviceTokenMetadataKey, valid)),
			raw:     valid,
			present: true,
		},
		{
			name: "duplicate",
			ctx: metadata.NewIncomingContext(context.Background(), metadata.Pairs(
				serviceTokenMetadataKey, valid, serviceTokenMetadataKey, valid,
			)),
			present: true,
			wantErr: true,
		},
		{
			name:    "empty",
			ctx:     metadata.NewIncomingContext(context.Background(), metadata.Pairs(serviceTokenMetadataKey, "")),
			present: true,
			wantErr: true,
		},
		{
			name: "oversized",
			ctx: metadata.NewIncomingContext(context.Background(), metadata.Pairs(
				serviceTokenMetadataKey, strings.Repeat("s", token.MaxServiceCredentialBytes+1),
			)),
			present: true,
			wantErr: true,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			raw, present, err := serviceTokenFromMetadata(tc.ctx)
			if (err != nil) != tc.wantErr {
				t.Fatalf("err=%v wantErr=%v", err, tc.wantErr)
			}
			if present != tc.present || raw != tc.raw {
				t.Fatalf("got (%q, %v) want (%q, %v)", raw, present, tc.raw, tc.present)
			}
		})
	}
}
