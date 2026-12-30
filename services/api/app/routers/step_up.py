"""Step-up proof issuance (S02): the only way to obtain an X-IBEX-Step-Up token."""

from __future__ import annotations

from typing import Annotated

from apierror_py import (
    INSUFFICIENT_PERMISSIONS,
    INVALID_REQUEST,
    INVALID_TOKEN,
    MISSING_TOKEN,
    PERMISSION_ELEVATION_DENIED,
    RATE_LIMITED,
    SERVICE_DEGRADED,
)
from authclient.permissions import ORG_SETTINGS_WRITE
from fastapi import APIRouter, Depends, Request

from app.auth.client import (
    AuthFailedError,
    AuthUnavailableError,
    ValidateResult,
    parse_authorization_header,
)
from app.auth.served_orgs import served_org_allowed
from app.auth.session_refresh import (
    AuthRPC,
    CreateSessionStepUpParams,
    CreateStepUpParams,
    IssuedStepUp,
    StepUpAttemptLimitError,
    create_session_step_up,
    create_step_up,
)
from app.authz import assert_permission, require_operator_session_settings_write
from app.config import Settings, secret_or_none
from app.deps import require_token
from app.errors import ApiError
from app.operator_session_auth import OperatorSessionAuthorization, _access_cookie
from app.schemas.step_up import StepUpRequest, StepUpResponse, StepUpSessionRequest
from app.step_up import bearer_binding

router = APIRouter(prefix="/v1/auth", tags=["auth"])

# Closed action registries per issuance route. A proof is bound to its action, so
# each route vouches for only the actions its caller contract documents;
# AuthService records the same action in the token it signs.
_BEARER_STEP_UP_ACTIONS: dict[str, int] = {
    "org.delete": ORG_SETTINGS_WRITE,
}
_SESSION_STEP_UP_ACTIONS: dict[str, int] = {
    "operator.agent.activate": ORG_SETTINGS_WRITE,
    "operator.agent.pause": ORG_SETTINGS_WRITE,
    "operator.agent.archive": ORG_SETTINGS_WRITE,
}

_INVALID_CODE = "invalid step-up code"
_INVALID_TOKEN_MESSAGE = "invalid or revoked token"  # nosec B105 — user-facing error text, not a credential
_AUTH_UNAVAILABLE = "auth unavailable"
_USER_SCOPED = "User-scoped token required"
_SESSION_STEP_UP_NEEDS_AUTHSERVICE_SESSION = (
    "session step-up issuance requires a non-development AuthService session"
)


def _step_up_permission(action: str, registry: dict[str, int]) -> int:
    permission = registry.get(action)
    if permission is None:
        raise ApiError(code=INVALID_REQUEST, message="unsupported step-up action")
    return permission


def _assert_user_caller(token: ValidateResult) -> None:
    """Refuse a userless bearer here, before AuthService has to.

    AuthService's ``CreateStepUpToken`` asserts the caller is the user named in
    the request and refuses a caller with no user id. The sole action this bearer
    route vouches for, ``org.delete``, is owner-role gated, and that gate already
    requires a user, so a userless PAT could never use the proof it asked for.
    Asking AuthService anyway would report its refusal as an "invalid step-up
    code" 401; this says what is actually wrong, in the same words
    ``load_caller_role`` uses.
    """
    if not token.user_id:
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message=_USER_SCOPED)


def _bearer_token(request: Request) -> str:
    """Return the raw bearer credential to forward to AuthService.

    ``require_token`` has already validated the same header, so a failure here
    means the request was rewritten between the two reads; it fails closed with
    the same 401 rather than calling AuthService without a caller identity.
    """
    try:
        return parse_authorization_header(request.headers.get("Authorization"))
    except AuthFailedError as exc:
        raise ApiError(code=MISSING_TOKEN, message="missing bearer token") from exc


async def _issue_proof(
    settings: Settings, params: CreateStepUpParams, pat: str
) -> IssuedStepUp:
    if not served_org_allowed(settings.auth_served_orgs, params.org_id):
        raise ApiError(code=INVALID_TOKEN, message=_INVALID_TOKEN_MESSAGE)
    rpc = _step_up_rpc(settings)
    return await _call_create_step_up(rpc, params, pat)


def _step_up_rpc(settings: Settings) -> AuthRPC:
    # No service credential: AuthService asserts the caller is the user named in
    # the request, so the call carries the caller's own PAT and nothing else.
    return AuthRPC(
        settings.auth_grpc_addr,
        "",
        max(settings.auth_timeout_ms / 1000.0, 0.2),
        settings.auth_grpc_ca_file or "",
        served_orgs=settings.auth_served_orgs,
    )


async def _call_create_step_up(
    rpc: AuthRPC, params: CreateStepUpParams, pat: str
) -> IssuedStepUp:
    try:
        return await create_step_up(rpc, params, pat=pat)
    except StepUpAttemptLimitError as exc:
        raise ApiError(code=RATE_LIMITED, message="step-up attempt limit exceeded") from exc
    except AuthFailedError as exc:
        raise ApiError(code=INVALID_TOKEN, message=_INVALID_CODE) from exc
    except AuthUnavailableError as exc:
        raise ApiError(code=SERVICE_DEGRADED, message=_AUTH_UNAVAILABLE) from exc


def _session_rpc(settings: Settings) -> AuthRPC:
    """AuthService lifecycle target: per-org credentials plus the org assertion."""
    return AuthRPC(
        settings.auth_grpc_addr,
        secret_or_none(settings.auth_lifecycle_token) or "",
        max(settings.auth_timeout_ms / 1000.0, 0.2),
        settings.auth_grpc_ca_file or "",
        org_credentials=settings.auth_credentials,
    )


async def _issue_session_proof(
    settings: Settings,
    params: CreateSessionStepUpParams,
    *,
    access_token: str,
    org_id: str,
) -> IssuedStepUp:
    try:
        return await create_session_step_up(
            _session_rpc(settings),
            params,
            access_token=access_token,
            org_id=org_id,
        )
    except StepUpAttemptLimitError as exc:
        raise ApiError(code=RATE_LIMITED, message="step-up attempt limit exceeded") from exc
    except AuthFailedError as exc:
        # Includes the TOTP caller states (not configured/enrolled), which are
        # expected refusals rather than a service outage: no code oracle.
        raise ApiError(code=PERMISSION_ELEVATION_DENIED, message=_INVALID_CODE) from exc
    except AuthUnavailableError as exc:
        raise ApiError(code=SERVICE_DEGRADED, message=_AUTH_UNAVAILABLE) from exc


@router.post("/step-up/session")
async def create_session_step_up_proof(
    body: StepUpSessionRequest,
    request: Request,
    operator: Annotated[
        OperatorSessionAuthorization,
        Depends(require_operator_session_settings_write),
    ],
) -> StepUpResponse:
    """Mint a short-lived proof bound to the verified operator session.

    The caller must already be an active owner/admin for the session
    organization with ``ORG_SETTINGS_WRITE``, and the code must prove TOTP
    possession. The closed action set is the three ``operator.agent.*``
    lifecycle actions; ``org.delete`` stays on the bearer route. The raw access
    cookie is forwarded to AuthService but never logged or returned.

    Development HMAC operator sessions cannot be validated by AuthService,
    which verifies RS256 sessions only: this route fails closed with 503 before
    calling AuthService rather than reporting the session as an invalid code.
    """
    settings = request.app.state.settings
    permission = _step_up_permission(body.action, _SESSION_STEP_UP_ACTIONS)
    if settings.environment == "development":
        raise ApiError(code=SERVICE_DEGRADED, message=_SESSION_STEP_UP_NEEDS_AUTHSERVICE_SESSION)
    assert_permission(operator.permissions, permission)
    issued = await _issue_session_proof(
        settings,
        CreateSessionStepUpParams(action=body.action, code=body.code),
        access_token=_access_cookie(request, settings),
        org_id=str(operator.org_id),
    )
    return StepUpResponse(token=issued.token, expires_at=issued.expires_at)


@router.post("/step-up")
async def create_step_up_proof(
    body: StepUpRequest,
    request: Request,
    token: Annotated[ValidateResult, Depends(require_token)],
) -> StepUpResponse:
    """Mint a short-lived proof for one action, bound to the bearer's own identity.

    The caller must already hold the permission the action needs; the proof only
    proves a second factor was presented just now, never a grant the caller did
    not have. Only a user-scoped bearer can obtain one: the sole registered
    action this bearer route accepts, ``org.delete``, is owner-role gated, and
    AuthService issues no proof for a caller with no user. The three
    ``operator.agent.*`` actions are session-only and are refused here.
    """
    permission = _step_up_permission(body.action, _BEARER_STEP_UP_ACTIONS)
    assert_permission(token.permissions, permission)
    _assert_user_caller(token)
    binding = bearer_binding(token, getattr(request.state, "ibex_session_id", None))
    issued = await _issue_proof(
        request.app.state.settings,
        CreateStepUpParams(
            subject=binding.subject,
            org_id=str(token.org_id),
            session_id=binding.session_id,
            action=body.action,
            code=body.code,
        ),
        _bearer_token(request),
    )
    return StepUpResponse(token=issued.token, expires_at=issued.expires_at)
