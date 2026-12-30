package grpcserver

import (
	"context"
	"errors"
	"strings"

	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

type callerContextKey struct{}
type expectedOrgContextKey struct{}

const (
	errMsgMissingCallerContext     = "missing caller context"
	errMsgMissingExpectedOrg       = "missing expected org assertion"
	errMsgInvalidServiceCredential = "invalid service credential"
	errMsgInvalidRequest           = "invalid request"
	errMsgForbidden                = "forbidden"
	errMsgCreateTokenFailed        = "create token failed"
	serviceTokenMetadataKey        = "x-ibex-service-token"
	expectedOrgMetadataKey         = "x-ibex-expected-org"
	issueOperatorSessionMethod     = "/ibex.auth.v1.AuthService/IssueOperatorSession"
)

// orgScopedServiceMethods are the RPCs that read or mutate one org's session
// state. A service credential may call them only for the org it is bound to
// and only with an explicit org assertion.
var orgScopedServiceMethods = map[string]struct{}{
	"/ibex.auth.v1.AuthService/ValidateOperatorSession":  {},
	"/ibex.auth.v1.AuthService/RevokeOperatorSession":    {},
	"/ibex.auth.v1.AuthService/ConsumeStepUp":            {},
	"/ibex.auth.v1.AuthService/CreateSessionStepUpToken": {},
}

// serviceCredentialValidator is the per-org service credential authority
// (finding S04, ADR-0103). Implementations return token.ErrInvalidServiceCredential
// for an unknown/revoked/inactive credential and a wrapped store error when the
// lookup itself failed.
type serviceCredentialValidator interface {
	Validate(ctx context.Context, raw string) (token.ServiceCredential, error)
}

// CallerContext is the authenticated PAT used for management RPCs.
type CallerContext struct {
	OrgID       string
	TokenID     string
	UserID      string
	AgentID     string
	Permissions int64
}

// ContextWithCaller attaches caller auth to ctx.
func ContextWithCaller(ctx context.Context, c CallerContext) context.Context {
	return context.WithValue(ctx, callerContextKey{}, c)
}

// CallerFromContext returns the caller context or false.
func CallerFromContext(ctx context.Context) (CallerContext, bool) {
	c, ok := ctx.Value(callerContextKey{}).(CallerContext)
	return c, ok
}

// AuthzUnaryInterceptor authenticates management RPCs with PATs only. It is
// used by callers that do not configure per-org service credentials.
func AuthzUnaryInterceptor(validator tokenValidator) grpc.UnaryServerInterceptor {
	return AuthzUnaryInterceptorWithServiceCredentials(validator, nil)
}

// AuthzUnaryInterceptorWithServiceCredentials authenticates management RPCs
// with PATs and admits the five API-to-AuthService methods only with a
// per-org, purpose-bound service credential:
//
//   - ValidateOperatorSession, RevokeOperatorSession, ConsumeStepUp and
//     CreateSessionStepUpToken require the auth_lifecycle credential for the
//     org named by x-ibex-expected-org;
//   - IssueOperatorSession requires the auth_issue credential for that org.
//
// A service credential never authorizes any other management RPC, is never
// accepted for a different org or purpose, and never silently falls through to
// PAT authentication when the service-token metadata is malformed or invalid.
func AuthzUnaryInterceptorWithServiceCredentials(
	validator tokenValidator,
	serviceCredentials serviceCredentialValidator,
) grpc.UnaryServerInterceptor {
	return func(ctx context.Context, req any, info *grpc.UnaryServerInfo, handler grpc.UnaryHandler) (any, error) {
		if info.FullMethod == validateTokenFullMethod {
			return handler(ctx, req)
		}
		serviceCtx, ok, err := authorizeServiceCall(ctx, info.FullMethod, serviceCredentials)
		if err != nil {
			return nil, err
		}
		if ok {
			return handler(serviceCtx, req)
		}
		patCtx, err := authenticatePAT(ctx, validator)
		if err != nil {
			return nil, err
		}
		return handler(patCtx, req)
	}
}

// authorizeServiceCall reports whether the call authenticated with a per-org
// service credential, and the context its handler must see.
func authorizeServiceCall(
	ctx context.Context,
	method string,
	credentials serviceCredentialValidator,
) (context.Context, bool, error) {
	requiredPurpose, serviceMethod := serviceMethodPurpose(method)
	if !serviceMethod {
		return ctx, false, nil
	}
	raw, present, err := serviceTokenFromMetadata(ctx)
	if err != nil {
		return nil, false, err
	}
	if !present {
		return ctx, false, nil
	}
	credential, err := validateServiceCredential(ctx, credentials, raw)
	if err != nil {
		return nil, false, err
	}
	if credential.Purpose != requiredPurpose {
		return nil, false, status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return bindServiceCredentialOrg(ctx, credential)
}

// validateServiceCredential resolves the presented service token to its
// credential authority, mapping a rejected value and a store failure to
// distinct gRPC statuses.
func validateServiceCredential(
	ctx context.Context,
	credentials serviceCredentialValidator,
	raw string,
) (token.ServiceCredential, error) {
	if credentials == nil {
		return token.ServiceCredential{}, status.Error(
			codes.Unauthenticated, errMsgInvalidServiceCredential,
		)
	}
	credential, err := credentials.Validate(ctx, raw)
	if err == nil {
		return credential, nil
	}
	if errors.Is(err, token.ErrInvalidServiceCredential) {
		return token.ServiceCredential{}, status.Error(
			codes.Unauthenticated, errMsgInvalidServiceCredential,
		)
	}
	return token.ServiceCredential{}, status.Error(
		codes.Unavailable, "service credential lookup unavailable",
	)
}

// bindServiceCredentialOrg requires the caller's asserted organization to match
// the credential's organization and pins it on the handler context.
func bindServiceCredentialOrg(
	ctx context.Context,
	credential token.ServiceCredential,
) (context.Context, bool, error) {
	expectedOrg, err := expectedOrgFromMetadata(ctx)
	if err != nil {
		return nil, false, err
	}
	if credential.OrgID != expectedOrg {
		return nil, false, status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return context.WithValue(ctx, expectedOrgContextKey{}, expectedOrg), true, nil
}

// serviceMethodPurpose maps an RPC to the service credential purpose that may
// call it. Non-service management RPCs report false.
func serviceMethodPurpose(method string) (string, bool) {
	if isOrgScopedServiceMethod(method) {
		return token.ServiceCredentialPurposeLifecycle, true
	}
	if method == issueOperatorSessionMethod {
		return token.ServiceCredentialPurposeIssue, true
	}
	return "", false
}

// serviceTokenFromMetadata reads exactly one service credential from the
// incoming metadata. Absence reports present=false so the PAT path can run;
// malformed or duplicate entries are refused instead of falling through.
func serviceTokenFromMetadata(ctx context.Context) (string, bool, error) {
	md, ok := metadata.FromIncomingContext(ctx)
	if !ok {
		return "", false, nil
	}
	vals := md.Get(serviceTokenMetadataKey)
	if len(vals) == 0 {
		return "", false, nil
	}
	if len(vals) != 1 {
		return "", true, status.Error(codes.Unauthenticated, errMsgInvalidServiceCredential)
	}
	raw := vals[0]
	if raw == "" || len(raw) > token.MaxServiceCredentialBytes {
		return "", true, status.Error(codes.Unauthenticated, errMsgInvalidServiceCredential)
	}
	return raw, true, nil
}

// expectedOrgFromMetadata rejects a service call that does not name the org it
// is acting for. Absent is refused rather than treated as "any org": the API is
// the only caller of these methods and always knows the org it is handling.
func expectedOrgFromMetadata(ctx context.Context) (string, error) {
	md, ok := metadata.FromIncomingContext(ctx)
	if !ok {
		return "", status.Error(codes.PermissionDenied, errMsgMissingExpectedOrg)
	}
	vals := md.Get(expectedOrgMetadataKey)
	if len(vals) != 1 {
		return "", status.Error(codes.PermissionDenied, errMsgMissingExpectedOrg)
	}
	orgID := strings.TrimSpace(vals[0])
	if orgID == "" {
		return "", status.Error(codes.PermissionDenied, errMsgMissingExpectedOrg)
	}
	return orgID, nil
}

// ExpectedOrgFromContext returns the org a service-authenticated caller
// asserted. PAT callers have no assertion — their org comes from the token
// claims — so handlers skip the comparison for them.
func ExpectedOrgFromContext(ctx context.Context) (string, bool) {
	orgID, ok := ctx.Value(expectedOrgContextKey{}).(string)
	return orgID, ok
}

// assertExpectedOrg refuses a call whose asserted org differs from the org of
// the proof the caller presented.
func assertExpectedOrg(ctx context.Context, orgID string) error {
	expected, ok := ExpectedOrgFromContext(ctx)
	if !ok {
		return nil
	}
	if expected != orgID {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return nil
}

func authenticatePAT(ctx context.Context, validator tokenValidator) (context.Context, error) {
	bearer, err := bearerFromMetadata(ctx)
	if err != nil {
		return nil, err
	}
	resp, err := validator.Validate(ctx, bearer)
	if err != nil {
		return nil, status.Error(codes.Unauthenticated, "invalid or expired token")
	}
	return ContextWithCaller(ctx, CallerContext{
		OrgID: resp.GetOrgId(), TokenID: optionalString(resp.TokenId),
		UserID: optionalString(resp.UserId), AgentID: optionalString(resp.AgentId),
		Permissions: resp.GetPermissions(),
	}), nil
}

func optionalString(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

func isOrgScopedServiceMethod(method string) bool {
	_, ok := orgScopedServiceMethods[method]
	return ok
}

func bearerFromMetadata(ctx context.Context) (string, error) {
	md, ok := metadata.FromIncomingContext(ctx)
	if !ok {
		return "", status.Error(codes.Unauthenticated, "missing authorization metadata")
	}
	vals := md.Get("authorization")
	if len(vals) == 0 {
		return "", status.Error(codes.Unauthenticated, "missing authorization metadata")
	}
	raw := strings.TrimSpace(vals[0])
	const prefix = "Bearer "
	if len(raw) < len(prefix) || !strings.EqualFold(raw[:len(prefix)], prefix) {
		return "", status.Error(codes.Unauthenticated, "invalid authorization metadata")
	}
	bearer := strings.TrimSpace(raw[len(prefix):])
	if bearer == "" {
		return "", status.Error(codes.Unauthenticated, "invalid authorization metadata")
	}
	return bearer, nil
}

// OrgPermissionCheck scopes RequireOrgAndPermission.
type OrgPermissionCheck struct {
	OrgID    string
	Required int64
}

// RevokeTarget scopes CanRevoke.
type RevokeTarget struct {
	OrgID   string
	TokenID string
}

// RequireOrgAndPermission checks caller org and permission bit.
func RequireOrgAndPermission(ctx context.Context, check OrgPermissionCheck) error {
	caller, ok := CallerFromContext(ctx)
	if !ok {
		return status.Error(codes.Unauthenticated, errMsgMissingCallerContext)
	}
	if caller.OrgID != check.OrgID {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	if !permissions.Has(caller.Permissions, check.Required) {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return nil
}

// CanRevoke reports whether caller may revoke the target token.
func CanRevoke(caller CallerContext, target RevokeTarget) bool {
	if caller.OrgID != target.OrgID {
		return false
	}
	if permissions.Has(caller.Permissions, permissions.TokenRevoke) {
		return true
	}
	return caller.TokenID != "" && caller.TokenID == target.TokenID
}
