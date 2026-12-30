package grpcserver

import (
	"context"
	"errors"
	"strings"
	"time"

	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/services/auth/internal/service"
	"github.com/Rick1330/ibex-harness/services/auth/internal/sessionjwt"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/types/known/timestamppb"
)

const (
	errMsgTOTPNotConfigured  = "totp not configured"
	errMsgSessionJWTNotReady = "session jwt issuer not configured"
	errMsgLifecycleNotReady  = "session lifecycle not configured"
)

type totpPort interface {
	BeginEnrollment(ctx context.Context, p service.BeginEnrollmentParams) (string, error)
	ConfirmEnrollment(ctx context.Context, p service.ConfirmEnrollmentParams) error
	CreateStepUp(ctx context.Context, p service.CreateStepUpParams) (string, time.Time, error)
}

type sessionIssuerPort interface {
	IssuePair(p sessionjwt.IssuePairParams) (access, refresh string, accessExp, refreshExp time.Time, err error)
	RefreshPair(ctx context.Context, refreshToken sessionjwt.RefreshToken) (access, refresh string, accessExp, refreshExp time.Time, err error)
}

type lifecycleIssuerPort interface {
	ValidateAccess(ctx context.Context, accessToken sessionjwt.RawToken) (sessionjwt.Claims, error)
	VerifyAccessProof(accessToken sessionjwt.RawToken) (sessionjwt.Claims, error)
	VerifyRefreshProof(refreshToken sessionjwt.RefreshToken) (sessionjwt.Claims, error)
	RevokeSession(ctx context.Context, sessionID, familyID, accessJTI string) error
	ConsumeStepUp(ctx context.Context, token sessionjwt.RawToken, expect sessionjwt.StepUpExpectations) (sessionjwt.Claims, error)
}

func (s *Server) requireTotpSelf(ctx context.Context, orgID, userID string) (CallerContext, error) {
	if s.totpService == nil {
		return CallerContext{}, status.Error(codes.FailedPrecondition, errMsgTOTPNotConfigured)
	}
	caller, ok := CallerFromContext(ctx)
	if !ok {
		return CallerContext{}, status.Error(codes.Unauthenticated, errMsgMissingCallerContext)
	}
	if err := assertSelfCaller(caller, orgID, userID); err != nil {
		return CallerContext{}, err
	}
	return caller, nil
}

func assertSelfCaller(caller CallerContext, orgID, userID string) error {
	if caller.OrgID != orgID {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	if caller.UserID == "" {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	if caller.UserID != userID {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return nil
}

func (s *Server) totpSelfIDs(ctx context.Context, orgID, userID string) (CallerContext, error) {
	return s.requireTotpSelf(ctx, orgID, userID)
}

func (s *Server) BeginTotpEnrollment(
	ctx context.Context,
	req *authv1.BeginTotpEnrollmentRequest,
) (*authv1.BeginTotpEnrollmentResponse, error) {
	orgID, userID := req.GetOrgId(), req.GetUserId()
	if _, err := s.requireTotpSelf(ctx, orgID, userID); err != nil {
		return nil, err
	}
	uri, err := s.totpService.BeginEnrollment(ctx, service.BeginEnrollmentParams{
		OrgID: service.OrgID(orgID), UserID: service.UserID(userID), AccountName: userID,
	})
	if err != nil {
		return nil, mapTotpErr(err)
	}
	return &authv1.BeginTotpEnrollmentResponse{OtpauthUri: uri}, nil
}

func (s *Server) ConfirmTotpEnrollment(
	ctx context.Context,
	req *authv1.ConfirmTotpEnrollmentRequest,
) (*authv1.ConfirmTotpEnrollmentResponse, error) {
	if err := s.confirmTotpEnrollment(ctx, req); err != nil {
		return nil, err
	}
	return &authv1.ConfirmTotpEnrollmentResponse{}, nil
}

func (s *Server) confirmTotpEnrollment(ctx context.Context, req *authv1.ConfirmTotpEnrollmentRequest) error {
	if _, err := s.requireTotpSelf(ctx, req.GetOrgId(), req.GetUserId()); err != nil {
		return err
	}
	if err := s.totpService.ConfirmEnrollment(ctx, service.ConfirmEnrollmentParams{
		OrgID: service.OrgID(req.GetOrgId()), UserID: service.UserID(req.GetUserId()), Code: req.GetTotpCode(),
	}); err != nil {
		return mapTotpErr(err)
	}
	return nil
}

func (s *Server) CreateStepUpToken(
	ctx context.Context,
	req *authv1.CreateStepUpTokenRequest,
) (*authv1.CreateStepUpTokenResponse, error) {
	caller, err := s.totpSelfIDs(ctx, req.GetOrgId(), req.GetUserId())
	if err != nil {
		return nil, err
	}
	token, exp, err := s.totpService.CreateStepUp(ctx, service.CreateStepUpParams{
		OrgID: service.OrgID(req.GetOrgId()), UserID: service.UserID(req.GetUserId()), Code: req.GetTotpCode(), Permissions: caller.Permissions,
		SessionID: req.GetSessionId(), Action: req.GetAction(),
	})
	if err != nil {
		return nil, mapTotpErr(err)
	}
	return &authv1.CreateStepUpTokenResponse{
		StepUpToken: token,
		ExpiresAt:   timestamppb.New(exp),
	}, nil
}

// CreateSessionStepUpToken verifies TOTP for a verified operator access
// session and mints a step-up proof bound to that session. It is an
// org-scoped auth_lifecycle service-credential path: a PAT caller has no
// expected-org assertion and is refused before any session or TOTP lookup.
func (s *Server) CreateSessionStepUpToken(
	ctx context.Context,
	req *authv1.CreateSessionStepUpTokenRequest,
) (*authv1.CreateSessionStepUpTokenResponse, error) {
	issuer, expectedOrg, err := s.sessionStepUpIssuer(ctx)
	if err != nil {
		return nil, err
	}
	if err := assertExpectedOrg(ctx, req.GetOrgId()); err != nil {
		return nil, err
	}
	accessToken, totpCode, action, err := validateSessionStepUpRequest(req)
	if err != nil {
		return nil, err
	}
	claims, err := validateSessionStepUpToken(ctx, issuer, accessToken, expectedOrg)
	if err != nil {
		return nil, err
	}
	token, exp, err := s.totpService.CreateStepUp(ctx, service.CreateStepUpParams{
		OrgID: service.OrgID(req.GetOrgId()), UserID: service.UserID(claims.Subject),
		Code: totpCode, Permissions: claims.Permissions,
		SessionID: claims.SessionID, Action: action,
	})
	if err != nil {
		return nil, mapTotpErr(err)
	}
	return &authv1.CreateSessionStepUpTokenResponse{
		StepUpToken: token,
		ExpiresAt:   timestamppb.New(exp),
	}, nil
}

func (s *Server) sessionStepUpIssuer(ctx context.Context) (lifecycleIssuerPort, string, error) {
	if s.totpService == nil {
		return nil, "", status.Error(codes.FailedPrecondition, errMsgTOTPNotConfigured)
	}
	if s.sessionIssuer == nil {
		return nil, "", status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	}
	issuer, ok := s.sessionIssuer.(lifecycleIssuerPort)
	if !ok {
		return nil, "", status.Error(codes.FailedPrecondition, errMsgLifecycleNotReady)
	}
	expectedOrg, ok := ExpectedOrgFromContext(ctx)
	if !ok {
		return nil, "", status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	return issuer, expectedOrg, nil
}

func validateSessionStepUpToken(
	ctx context.Context,
	issuer lifecycleIssuerPort,
	accessToken, expectedOrg string,
) (sessionjwt.Claims, error) {
	claims, err := issuer.ValidateAccess(ctx, sessionjwt.RawToken(accessToken))
	if err != nil {
		return sessionjwt.Claims{}, mapSessionValidationErr(err)
	}
	if err := validateSessionStepUpClaims(claims, expectedOrg); err != nil {
		return sessionjwt.Claims{}, err
	}
	return claims, nil
}

const (
	// RS256 operator access JWTs exceed 128 characters; the request bound is
	// deliberately larger for the token while the user-supplied action and
	// TOTP code keep the tighter bound.
	maxSessionStepUpAccessTokenLen = 4096
	maxSessionStepUpCodeLen        = 128
	maxSessionStepUpActionLen      = 128
)

func validateSessionStepUpRequest(
	req *authv1.CreateSessionStepUpTokenRequest,
) (accessToken, totpCode, action string, err error) {
	accessToken = strings.TrimSpace(req.GetAccessToken())
	if !validSessionStepUpField(accessToken, maxSessionStepUpAccessTokenLen) {
		return "", "", "", invalidSessionStepUpRequest()
	}
	totpCode = strings.TrimSpace(req.GetTotpCode())
	if !validSessionStepUpField(totpCode, maxSessionStepUpCodeLen) {
		return "", "", "", invalidSessionStepUpRequest()
	}
	action = strings.TrimSpace(req.GetAction())
	if !validSessionStepUpField(action, maxSessionStepUpActionLen) {
		return "", "", "", invalidSessionStepUpRequest()
	}
	return accessToken, totpCode, action, nil
}

func invalidSessionStepUpRequest() error {
	return status.Error(codes.InvalidArgument, errMsgInvalidRequest)
}

func validSessionStepUpField(value string, maxLen int) bool {
	if !hasBoundedLength(value, maxLen) {
		return false
	}
	return hasOnlyAllowedStepUpChars(value)
}

func hasBoundedLength(value string, maxLen int) bool {
	return value != "" && len(value) <= maxLen
}

func hasOnlyAllowedStepUpChars(value string) bool {
	for i := 0; i < len(value); i++ {
		if !isAllowedStepUpChar(value[i]) {
			return false
		}
	}
	return true
}

const allowedStepUpChars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-"

func isAllowedStepUpChar(c byte) bool {
	return strings.IndexByte(allowedStepUpChars, c) >= 0
}

func validateSessionStepUpClaims(claims sessionjwt.Claims, expectedOrg string) error {
	if claims.OrgID != expectedOrg {
		return status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	if claims.Subject == "" || claims.SessionID == "" {
		return status.Error(codes.Unauthenticated, "invalid session")
	}
	return nil
}

func (s *Server) IssueOperatorSession(
	ctx context.Context,
	req *authv1.IssueOperatorSessionRequest,
) (*authv1.IssueOperatorSessionResponse, error) {
	if s.sessionIssuer == nil {
		return nil, status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	}
	if rt := strings.TrimSpace(req.GetRefreshToken()); rt != "" {
		return s.issueFromRefresh(ctx, rt)
	}
	return s.issueFromCaller(ctx)
}

func (s *Server) ValidateOperatorSession(ctx context.Context, req *authv1.ValidateOperatorSessionRequest) (*authv1.ValidateOperatorSessionResponse, error) {
	if s.sessionIssuer == nil {
		return nil, status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	}
	issuer, ok := s.sessionIssuer.(lifecycleIssuerPort)
	if !ok {
		return nil, status.Error(codes.FailedPrecondition, errMsgLifecycleNotReady)
	}
	claims, err := issuer.ValidateAccess(ctx, sessionjwt.RawToken(req.GetAccessToken()))
	if err != nil {
		return nil, mapSessionValidationErr(err)
	}
	if err := assertExpectedOrg(ctx, claims.OrgID); err != nil {
		return nil, err
	}
	return &authv1.ValidateOperatorSessionResponse{Subject: claims.Subject, OrgId: claims.OrgID, Permissions: claims.Permissions, SessionId: claims.SessionID, Jti: claims.JTI}, nil
}

func (s *Server) RevokeOperatorSession(ctx context.Context, req *authv1.RevokeOperatorSessionRequest) (*authv1.RevokeOperatorSessionResponse, error) {
	if s.sessionIssuer == nil {
		return nil, status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	}
	issuer, ok := s.sessionIssuer.(lifecycleIssuerPort)
	if !ok {
		return nil, status.Error(codes.FailedPrecondition, errMsgLifecycleNotReady)
	}
	claims, accessJTI, err := verifyRevokeSessionProofs(issuer, req)
	if err != nil {
		return nil, status.Error(codes.Unauthenticated, err.Error())
	}
	if err := assertExpectedOrg(ctx, claims.OrgID); err != nil {
		return nil, err
	}
	if err := issuer.RevokeSession(ctx, claims.SessionID, claims.FamilyID, accessJTI); err != nil {
		return nil, status.Error(codes.Unavailable, "session revocation unavailable")
	}
	return &authv1.RevokeOperatorSessionResponse{}, nil
}

func verifyRevokeSessionProofs(
	issuer lifecycleIssuerPort,
	req *authv1.RevokeOperatorSessionRequest,
) (sessionjwt.Claims, string, error) {
	accessClaims := verifiedAccessProof(issuer, req.GetAccessToken())
	refreshClaims := verifiedRefreshProof(issuer, req.GetRefreshToken())
	claims, err := selectRevokeProofs(accessClaims, refreshClaims)
	if err != nil {
		return sessionjwt.Claims{}, "", err
	}
	if err := validateRevokeRequest(req, claims); err != nil {
		return sessionjwt.Claims{}, "", err
	}
	accessJTI := ""
	if accessClaims != nil {
		accessJTI = accessClaims.JTI
	}
	return claims, accessJTI, nil
}

func verifiedAccessProof(issuer lifecycleIssuerPort, raw string) *sessionjwt.Claims {
	if token := strings.TrimSpace(raw); token != "" {
		claims, err := issuer.VerifyAccessProof(sessionjwt.RawToken(token))
		if err == nil {
			return &claims
		}
	}
	return nil
}

func verifiedRefreshProof(issuer lifecycleIssuerPort, raw string) *sessionjwt.Claims {
	if token := strings.TrimSpace(raw); token != "" {
		claims, err := issuer.VerifyRefreshProof(sessionjwt.RefreshToken(token))
		if err == nil {
			return &claims
		}
	}
	return nil
}

func selectRevokeProofs(accessClaims, refreshClaims *sessionjwt.Claims) (sessionjwt.Claims, error) {
	if accessClaims == nil && refreshClaims == nil {
		return sessionjwt.Claims{}, errors.New("valid session proof required")
	}
	if revokeProofsMismatch(accessClaims, refreshClaims) {
		return sessionjwt.Claims{}, errors.New("session proofs do not match")
	}
	if accessClaims != nil {
		return *accessClaims, nil
	}
	return *refreshClaims, nil
}

func revokeProofsMismatch(accessClaims, refreshClaims *sessionjwt.Claims) bool {
	if accessClaims == nil || refreshClaims == nil {
		return false
	}
	return accessClaims.SessionID != refreshClaims.SessionID ||
		accessClaims.FamilyID != refreshClaims.FamilyID
}

func validateRevokeRequest(req *authv1.RevokeOperatorSessionRequest, claims sessionjwt.Claims) error {
	if req.GetSessionId() != "" && req.GetSessionId() != claims.SessionID {
		return errors.New("session proof does not match")
	}
	if req.GetFamilyId() != "" && req.GetFamilyId() != claims.FamilyID {
		return errors.New("session proof does not match")
	}
	if claims.SessionID == "" || claims.FamilyID == "" {
		return errors.New("incomplete session proof")
	}
	return nil
}

func (s *Server) ConsumeStepUp(ctx context.Context, req *authv1.ConsumeStepUpRequest) (*authv1.ConsumeStepUpResponse, error) {
	if s.sessionIssuer == nil {
		return nil, status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	}
	issuer, ok := s.sessionIssuer.(lifecycleIssuerPort)
	if !ok {
		return nil, status.Error(codes.FailedPrecondition, errMsgLifecycleNotReady)
	}
	expect, err := stepUpExpectations(ctx, req)
	if err != nil {
		return nil, err
	}
	claims, err := issuer.ConsumeStepUp(ctx, sessionjwt.RawToken(req.GetStepUpToken()), expect)
	if err != nil {
		return nil, mapSessionValidationErr(err)
	}
	return &authv1.ConsumeStepUpResponse{Subject: claims.Subject, OrgId: claims.OrgID, SessionId: claims.SessionID, Action: claims.Action, Permissions: claims.Permissions}, nil
}

// stepUpExpectations binds the proof to the org the caller asserted.
//
// The assertion is compared inside ConsumeStepUp, before the proof is
// consumed, so a call naming the wrong org cannot burn another org's proof.
// When the request also names an org, the two must agree: a caller that
// contradicts itself is refused rather than resolved to one of the two.
func stepUpExpectations(ctx context.Context, req *authv1.ConsumeStepUpRequest) (sessionjwt.StepUpExpectations, error) {
	expectedOrgID := req.GetExpectedOrgId()
	if asserted, ok := ExpectedOrgFromContext(ctx); ok {
		if expectedOrgID != "" && expectedOrgID != asserted {
			return sessionjwt.StepUpExpectations{}, status.Error(codes.PermissionDenied, errMsgForbidden)
		}
		expectedOrgID = asserted
	}
	return sessionjwt.StepUpExpectations{
		Subject:            req.GetExpectedSubject(),
		OrgID:              expectedOrgID,
		SessionID:          req.GetExpectedSessionId(),
		Action:             req.GetExpectedAction(),
		RequiredPermission: req.GetRequiredPermission(),
	}, nil
}

func mapSessionValidationErr(err error) error {
	if errors.Is(err, sessionjwt.ErrExpired) || errors.Is(err, sessionjwt.ErrInvalidToken) {
		return status.Error(codes.Unauthenticated, "invalid session")
	}
	return status.Error(codes.Unavailable, "session state unavailable")
}

func (s *Server) issueFromRefresh(ctx context.Context, refreshToken string) (*authv1.IssueOperatorSessionResponse, error) {
	if _, ok := ExpectedOrgFromContext(ctx); !ok {
		return nil, status.Error(codes.PermissionDenied, errMsgMissingExpectedOrg)
	}
	issuer, ok := s.sessionIssuer.(lifecycleIssuerPort)
	if !ok {
		return nil, status.Error(codes.FailedPrecondition, errMsgLifecycleNotReady)
	}
	claims, err := issuer.VerifyRefreshProof(sessionjwt.RefreshToken(refreshToken))
	if err != nil {
		return nil, mapRefreshPairErr(err)
	}
	if err := assertExpectedOrg(ctx, claims.OrgID); err != nil {
		return nil, err
	}
	access, refresh, accessExp, refreshExp, err := s.sessionIssuer.RefreshPair(ctx, sessionjwt.RefreshToken(refreshToken))
	if err != nil {
		return nil, mapRefreshPairErr(err)
	}
	return &authv1.IssueOperatorSessionResponse{
		AccessToken:      access,
		RefreshToken:     refresh,
		AccessExpiresAt:  timestamppb.New(accessExp),
		RefreshExpiresAt: timestamppb.New(refreshExp),
	}, nil
}

func mapRefreshPairErr(err error) error {
	if errors.Is(err, sessionjwt.ErrInvalidToken) || errors.Is(err, sessionjwt.ErrExpired) {
		return status.Error(codes.Unauthenticated, "invalid refresh token")
	}
	return status.Error(codes.Unavailable, "refresh unavailable")
}

func (s *Server) issueFromCaller(ctx context.Context) (*authv1.IssueOperatorSessionResponse, error) {
	caller, ok := CallerFromContext(ctx)
	if !ok {
		return nil, status.Error(codes.Unauthenticated, errMsgMissingCallerContext)
	}
	if caller.UserID == "" {
		return nil, status.Error(codes.PermissionDenied, errMsgForbidden)
	}
	access, refresh, accessExp, refreshExp, err := s.sessionIssuer.IssuePair(sessionjwt.IssuePairParams{
		Subject: sessionjwt.Subject(caller.UserID), OrgID: sessionjwt.OrgID(caller.OrgID), Permissions: caller.Permissions,
	})
	if err != nil {
		return nil, status.Error(codes.Internal, "issue session failed")
	}
	return &authv1.IssueOperatorSessionResponse{
		AccessToken:      access,
		RefreshToken:     refresh,
		AccessExpiresAt:  timestamppb.New(accessExp),
		RefreshExpiresAt: timestamppb.New(refreshExp),
	}, nil
}

func mapTotpErr(err error) error {
	if mapped := mapTotpClientErr(err); mapped != nil {
		return mapped
	}
	if mapped := mapTotpStateErr(err); mapped != nil {
		return mapped
	}
	return status.Error(codes.Internal, "totp operation failed")
}

func mapTotpClientErr(err error) error {
	switch {
	case errors.Is(err, service.ErrTOTPInvalidCode):
		return status.Error(codes.Unauthenticated, "invalid totp code")
	case errors.Is(err, service.ErrTOTPLockedOut):
		return status.Error(codes.ResourceExhausted, "totp attempt limit exceeded")
	case errors.Is(err, service.ErrTOTPUnavailable):
		return status.Error(codes.Unavailable, "totp attempt store unavailable")
	case errors.Is(err, service.ErrInvalidArgument):
		return status.Error(codes.InvalidArgument, errMsgInvalidRequest)
	default:
		return nil
	}
}

func mapTotpStateErr(err error) error {
	switch {
	case errors.Is(err, service.ErrTOTPDisabled),
		errors.Is(err, service.ErrTOTPNotReady):
		return status.Error(codes.FailedPrecondition, errMsgTOTPNotConfigured)
	case errors.Is(err, service.ErrSessionJWTMissing):
		return status.Error(codes.FailedPrecondition, errMsgSessionJWTNotReady)
	case errors.Is(err, service.ErrTOTPNotEnrolled):
		return status.Error(codes.FailedPrecondition, "totp not enrolled")
	case errors.Is(err, service.ErrTOTPAlreadyDone):
		return status.Error(codes.AlreadyExists, "totp already confirmed")
	default:
		return nil
	}
}

// Ensure sessionjwt.Issuer satisfies sessionIssuerPort.
var _ sessionIssuerPort = (*sessionjwt.Issuer)(nil)
