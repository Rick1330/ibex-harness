package http

import (
	"context"
	"time"

	"github.com/Rick1330/ibex-harness/packages/directive"
	"github.com/Rick1330/ibex-harness/packages/policysnapshot"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/packages/reqid"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	httpsession "github.com/Rick1330/ibex-harness/services/proxy/internal/http/session"
)

type contextKey int

const (
	ctxKeyTraceID contextKey = iota + 1
	ctxKeyRequestStart
	ctxKeyErrorDocsBase
	ctxKeyAgent
	ctxKeyPrincipalContext
	ctxKeyResolvedDirective
	ctxKeyResolvedSession
	ctxKeyAuthLatencyMs
	ctxKeyDirectiveLatencyMs
	ctxKeyContextAssembleMeta
	ctxKeyProviderDurationMs
	ctxKeyPolicySnapshot
	ctxKeyBudgetReservation
	ctxKeyPolicySnapshotEnvelope
)

// WithRequestID stores the request ID on the context.
func WithRequestID(ctx context.Context, id string) context.Context {
	return reqid.WithRequestID(ctx, id)
}

// RequestIDFromContext returns the request ID when present.
func RequestIDFromContext(ctx context.Context) string {
	id, _ := reqid.FromContext(ctx)
	return id
}

// WithTraceID stores the trace ID on the context.
func WithTraceID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, ctxKeyTraceID, id)
}

// TraceIDFromContext returns the trace ID when present.
func TraceIDFromContext(ctx context.Context) string {
	if id, ok := ctx.Value(ctxKeyTraceID).(string); ok {
		return id
	}
	return ""
}

// WithRequestStart stores the request start time for response-time headers.
func WithRequestStart(ctx context.Context, start time.Time) context.Context {
	return context.WithValue(ctx, ctxKeyRequestStart, start)
}

// RequestStartFromContext returns the request start time when present.
func RequestStartFromContext(ctx context.Context) (time.Time, bool) {
	t, ok := ctx.Value(ctxKeyRequestStart).(time.Time)
	return t, ok
}

// WithErrorDocsBase stores the optional error docs URL base.
func WithErrorDocsBase(ctx context.Context, base string) context.Context {
	return context.WithValue(ctx, ctxKeyErrorDocsBase, base)
}

// ErrorDocsBaseFromContext returns the error docs base URL.
func ErrorDocsBaseFromContext(ctx context.Context) string {
	if base, ok := ctx.Value(ctxKeyErrorDocsBase).(string); ok {
		return base
	}
	return ""
}

func requestIDFromContext(ctx context.Context) string {
	return RequestIDFromContext(ctx)
}

// WithAgent stores the verified agent record on the context.
func WithAgent(ctx context.Context, rec auth.AgentRecord) context.Context {
	return context.WithValue(ctx, ctxKeyAgent, rec)
}

// AgentFromContext returns the verified agent record when agent middleware ran.
func AgentFromContext(ctx context.Context) (auth.AgentRecord, bool) {
	rec, ok := ctx.Value(ctxKeyAgent).(auth.AgentRecord)
	return rec, ok
}

// WithPrincipalContext stores the additive verified identity binding.
func WithPrincipalContext(ctx context.Context, principal *authv1.PrincipalContext) context.Context {
	return context.WithValue(ctx, ctxKeyPrincipalContext, principal)
}

// PrincipalContextFromContext returns the verified identity binding when present.
func PrincipalContextFromContext(ctx context.Context) (*authv1.PrincipalContext, bool) {
	principal, ok := ctx.Value(ctxKeyPrincipalContext).(*authv1.PrincipalContext)
	return principal, ok && principal != nil
}

// WithPolicySnapshotClaims stores the verified policy snapshot claims on the
// request context. Present only after PolicySnapshotMiddleware verified the
// envelope for this request.
func WithPolicySnapshotClaims(ctx context.Context, claims policysnapshot.Claims) context.Context {
	return context.WithValue(ctx, ctxKeyPolicySnapshot, claims)
}

// PolicySnapshotClaimsFromContext returns the verified snapshot claims when
// PolicySnapshotMiddleware ran and verification succeeded.
func PolicySnapshotClaimsFromContext(ctx context.Context) (policysnapshot.Claims, bool) {
	claims, ok := ctx.Value(ctxKeyPolicySnapshot).(policysnapshot.Claims)
	return claims, ok
}

// WithPolicySnapshotEnvelope stores the verified proto policy snapshot
// envelope on the request context. Present only after PolicySnapshotMiddleware
// verified the exact envelope for this request.
func WithPolicySnapshotEnvelope(ctx context.Context, envelope *authv1.PolicySnapshotEnvelope) context.Context {
	return context.WithValue(ctx, ctxKeyPolicySnapshotEnvelope, envelope)
}

// PolicySnapshotEnvelopeFromContext returns the verified proto policy snapshot
// envelope when PolicySnapshotMiddleware ran and verification succeeded.
func PolicySnapshotEnvelopeFromContext(ctx context.Context) (*authv1.PolicySnapshotEnvelope, bool) {
	envelope, ok := ctx.Value(ctxKeyPolicySnapshotEnvelope).(*authv1.PolicySnapshotEnvelope)
	return envelope, ok && envelope != nil
}

// WithResolvedDirective stores a successfully resolved directive on the request
// context for downstream injection (2.3.3). Call only after Resolve succeeds.
func WithResolvedDirective(ctx context.Context, resolved directive.Resolved) context.Context {
	return context.WithValue(ctx, ctxKeyResolvedDirective, resolved)
}

// ResolvedDirectiveFromContext returns the resolved directive when present.
// Absence is expected on fail-open resolve errors; injection must treat missing
// as "no directive" rather than an error.
func ResolvedDirectiveFromContext(ctx context.Context) (directive.Resolved, bool) {
	resolved, ok := ctx.Value(ctxKeyResolvedDirective).(directive.Resolved)
	return resolved, ok
}

func withResolvedSession(ctx context.Context, rs httpsession.Resolved) context.Context {
	return context.WithValue(ctx, ctxKeyResolvedSession, rs)
}

// ResolvedSessionFromContext returns the session resolved for this request.
// Lifecycle sets it after sticky external_id mint/lookup (and upgrades it when
// GetOrCreate succeeds). Absence means session features are off or sticky id
// was rejected; callers must not assume a durable SessionID is present.
func ResolvedSessionFromContext(ctx context.Context) (httpsession.Resolved, bool) {
	rs, ok := ctx.Value(ctxKeyResolvedSession).(httpsession.Resolved)
	return rs, ok
}

// WithAuthLatencyMs stores auth middleware wall time in milliseconds.
func WithAuthLatencyMs(ctx context.Context, ms uint16) context.Context {
	return context.WithValue(ctx, ctxKeyAuthLatencyMs, ms)
}

// AuthLatencyMsFromContext returns auth stage latency when recorded.
func AuthLatencyMsFromContext(ctx context.Context) uint16 {
	ms, _ := ctx.Value(ctxKeyAuthLatencyMs).(uint16)
	return ms
}

// WithDirectiveLatencyMs stores directive resolve wall time in milliseconds.
func WithDirectiveLatencyMs(ctx context.Context, ms uint16) context.Context {
	return context.WithValue(ctx, ctxKeyDirectiveLatencyMs, ms)
}

// DirectiveLatencyMsFromContext returns directive stage latency when recorded.
func DirectiveLatencyMsFromContext(ctx context.Context) uint16 {
	ms, _ := ctx.Value(ctxKeyDirectiveLatencyMs).(uint16)
	return ms
}

func withContextAssembleMeta(ctx context.Context, meta contextAssembleMeta) context.Context {
	return context.WithValue(ctx, ctxKeyContextAssembleMeta, meta)
}

func contextAssembleMetaFromContext(ctx context.Context) (contextAssembleMeta, bool) {
	meta, ok := ctx.Value(ctxKeyContextAssembleMeta).(contextAssembleMeta)
	return meta, ok
}

func withBudgetReservation(ctx context.Context, res *budgetReservation) context.Context {
	return context.WithValue(ctx, ctxKeyBudgetReservation, res)
}

func budgetReservationFromContext(ctx context.Context) *budgetReservation {
	res, ok := ctx.Value(ctxKeyBudgetReservation).(*budgetReservation)
	if !ok {
		return nil
	}
	return res
}

func withProviderDurationMs(ctx context.Context, ms int64) context.Context {
	return context.WithValue(ctx, ctxKeyProviderDurationMs, ms)
}

func providerDurationMsFromContext(ctx context.Context) (int64, bool) {
	ms, ok := ctx.Value(ctxKeyProviderDurationMs).(int64)
	return ms, ok
}
