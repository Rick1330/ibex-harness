// Package apierror defines canonical IBEX HTTP and gRPC error codes.
package apierror

// Code is a canonical IBEX error code string, stable across API versions.
type Code string

// Client error codes (4xx).
const (
	// CodeMissingToken tells clients to supply an Authorization header before retrying.
	CodeMissingToken Code = "MISSING_TOKEN"
	// CodeInvalidToken tells clients the bearer token is malformed, expired, or revoked.
	CodeInvalidToken Code = "INVALID_TOKEN"
	// CodeInsufficientPermissions tells clients the token lacks scope for this route or org.
	CodeInsufficientPermissions Code = "INSUFFICIENT_PERMISSIONS"
	// CodePermissionElevationDenied tells clients the caller tried to grant bits they do not hold.
	CodePermissionElevationDenied Code = "PERMISSION_ELEVATION_DENIED"
	// CodeInvalidJSON tells clients the request body is not valid JSON.
	CodeInvalidJSON Code = "INVALID_JSON"
	// CodeInvalidRequest tells clients a generic request field failed validation.
	CodeInvalidRequest Code = "INVALID_REQUEST"
	// CodeProviderNotConfigured tells clients no LLM provider is wired for the requested model yet.
	CodeProviderNotConfigured Code = "PROVIDER_NOT_CONFIGURED"
	// CodeModelNotAllowed tells clients the org model policy denies the requested model.
	CodeModelNotAllowed Code = "MODEL_NOT_ALLOWED"

	// CodeToolNotAllowed tells clients the proxy refused a tool call the operator did not
	// declare (ADR-0099). It is a policy decision, not an upstream failure, and it is not
	// retryable with the same request.
	CodeToolNotAllowed Code = "TOOL_NOT_ALLOWED"
	// CodePayloadTooLarge tells clients to reduce the request body size and retry.
	CodePayloadTooLarge Code = "PAYLOAD_TOO_LARGE"
	// CodeUnsupportedMediaType tells clients to send application/json for JSON endpoints.
	CodeUnsupportedMediaType Code = "UNSUPPORTED_MEDIA_TYPE"
	// CodeValidationError tells clients one or more fields failed semantic validation (see field_errors).
	CodeValidationError Code = "VALIDATION_ERROR"
	// CodeCapabilityUnsupported tells clients the provider/model explicitly cannot perform the requested operation.
	CodeCapabilityUnsupported Code = "CAPABILITY_UNSUPPORTED"
	// CodeCapabilityUnknown tells clients capability evidence is missing, stale, or unverified.
	CodeCapabilityUnknown Code = "CAPABILITY_UNKNOWN"
	// CodeInvalidCredential tells clients a provider API key failed upstream validation.
	CodeInvalidCredential Code = "INVALID_CREDENTIAL"
	// CodeMethodNotAllowed tells clients to use the HTTP method documented for the route.
	CodeMethodNotAllowed Code = "METHOD_NOT_ALLOWED"
	// CodeMissingAgentID tells clients to set X-IBEX-Agent-ID on protected proxy routes.
	CodeMissingAgentID Code = "MISSING_AGENT_ID"
	// CodeAgentNotAuthorized tells clients the agent is unknown or belongs to another org.
	CodeAgentNotAuthorized Code = "AGENT_NOT_AUTHORIZED"
	// CodeAgentSuspended tells clients the agent exists but is paused, suspended, or archived.
	CodeAgentSuspended Code = "AGENT_SUSPENDED"
	// CodeOrgSuspended tells clients the organization is suspended and must not receive traffic.
	CodeOrgSuspended Code = "ORG_SUSPENDED"
	// CodeLastOwnerProtected tells clients the last remaining owner cannot be demoted or removed.
	CodeLastOwnerProtected Code = "LAST_OWNER_PROTECTED"
	// CodeModelPolicyPatternConflict tells clients the model_pattern is already taken for the org.
	CodeModelPolicyPatternConflict Code = "MODEL_POLICY_PATTERN_CONFLICT"
	// CodeAgentSlugConflict tells clients the agent slug is already taken within the organization.
	CodeAgentSlugConflict Code = "AGENT_SLUG_CONFLICT"
	// CodeAgentHasSessions tells clients the agent cannot be deleted while session history exists.
	CodeAgentHasSessions Code = "AGENT_HAS_SESSIONS"
	// CodeAgentStatusConflict tells clients a concurrent lifecycle transition changed agent status.
	CodeAgentStatusConflict Code = "AGENT_STATUS_CONFLICT"
	// CodeRateLimited tells clients to back off and retry after the rate-limit window.
	CodeRateLimited Code = "RATE_LIMITED"
	// CodeBudgetExceeded tells clients the org spend hard-cap is exhausted (HTTP 402).
	CodeBudgetExceeded Code = "BUDGET_EXCEEDED"
	// CodeBudgetUnavailable tells clients budget admission cannot be enforced safely (HTTP 503).
	CodeBudgetUnavailable Code = "BUDGET_UNAVAILABLE"
	// CodeIdempotencyKeyReuse tells clients the Idempotency-Key was already used with a different request body.
	CodeIdempotencyKeyReuse Code = "IDEMPOTENCY_KEY_REUSE"
	// CodeIdempotencyInProgress tells clients a request with this Idempotency-Key is still in flight.
	CodeIdempotencyInProgress Code = "IDEMPOTENCY_IN_PROGRESS"
	// CodeIdempotencyTerminalFailure tells clients the Idempotency-Key already reached a terminal failure.
	CodeIdempotencyTerminalFailure Code = "IDEMPOTENCY_TERMINAL_FAILURE"
	// CodeLegalHoldScopeConflict tells clients an active legal hold already exists for the scope.
	CodeLegalHoldScopeConflict Code = "LEGAL_HOLD_SCOPE_CONFLICT"
	// CodeLegalHoldActive tells clients org deletion is blocked by an uncleared legal hold.
	CodeLegalHoldActive Code = "LEGAL_HOLD_ACTIVE"
	// CodeCapturePolicyConflict tells clients the org/agent capture policy row already exists.
	CodeCapturePolicyConflict Code = "CAPTURE_POLICY_CONFLICT"
	// CodeSnapshotExpired tells clients the policy snapshot is outside its freshness window.
	CodeSnapshotExpired Code = "SNAPSHOT_EXPIRED"
	// CodeSnapshotSignatureInvalid tells clients the policy snapshot failed signature or structural verification.
	CodeSnapshotSignatureInvalid Code = "SNAPSHOT_SIGNATURE_INVALID"
	// CodeSnapshotOrgMismatch tells clients the policy snapshot is bound to a different organization.
	CodeSnapshotOrgMismatch Code = "SNAPSHOT_ORG_MISMATCH"
	// CodeSnapshotAgentMismatch tells clients the policy snapshot is bound to a different agent.
	CodeSnapshotAgentMismatch Code = "SNAPSHOT_AGENT_MISMATCH"
	// CodeSnapshotKeyUnknown tells clients the policy snapshot names an unknown or revoked signing key.
	CodeSnapshotKeyUnknown Code = "SNAPSHOT_KEY_UNKNOWN"
)

// Server / dependency error codes (5xx).
const (
	// CodeInternalError tells clients an unexpected server fault occurred; retry with backoff.
	CodeInternalError Code = "INTERNAL_ERROR"
	// CodeServiceDegraded tells clients an internal dependency failed unexpectedly (HTTP 5xx).
	CodeServiceDegraded Code = "SERVICE_DEGRADED"
	// CodeEvidenceUnavailable tells clients the required evidence outcome could not be certified.
	CodeEvidenceUnavailable Code = "EVIDENCE_UNAVAILABLE"
	// CodeAuthUnavailable tells clients the auth service is unreachable; retry later.
	CodeAuthUnavailable Code = "AUTH_UNAVAILABLE"
	// CodeProviderUnavailable tells clients the upstream LLM provider is unreachable or errored.
	CodeProviderUnavailable Code = "PROVIDER_UNAVAILABLE"
	// CodeProviderTimeout tells clients the upstream LLM provider exceeded its deadline.
	CodeProviderTimeout Code = "PROVIDER_TIMEOUT"
	// CodeSnapshotUnavailable tells clients the policy snapshot could not be issued or verified; retry later.
	CodeSnapshotUnavailable Code = "SNAPSHOT_UNAVAILABLE"
)
