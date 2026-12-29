"""Role + permission bitmap authorization for management endpoints."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from apierror_py import INSUFFICIENT_PERMISSIONS, NOT_FOUND, SERVICE_DEGRADED
from authclient.permissions import (
    BILLING_READ,
    LEGAL_HOLD_MANAGE,
    OPERATOR_DELETE,
    OPERATOR_EXPORT,
    OPERATOR_METADATA_READ,
    OPERATOR_RAW_READ,
    OPERATOR_REPLAY,
    ORG_SETTINGS_WRITE,
    SECRET_USE,
    TOKEN_CREATE,
    TOKEN_REVOKE,
    USER_MANAGE,
    has_permission,
    requires_step_up,
)
from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import ValidateResult
from app.config import Settings
from app.db import session_with_org
from app.deps import get_session_factory, org_session, require_token
from app.errors import ApiError
from app.operator_session_auth import OperatorSessionAuthorization, require_operator_session
from app.step_up import StepUpAction, enforce_step_up

AdminRoles = frozenset({"owner", "admin"})
OwnerRoles = frozenset({"owner"})
ORG_NOT_FOUND_MSG = "Organization not found"
USER_NOT_FOUND_MSG = "User not found"
AGENT_NOT_FOUND_MSG = "Agent not found"
INSUFFICIENT_PERMISSIONS_MSG = "Insufficient permissions"

_KILL_SWITCH_BY_PERM: dict[int, str] = {
    OPERATOR_RAW_READ: "operator_allow_raw_read",
    OPERATOR_EXPORT: "operator_allow_export",
    OPERATOR_DELETE: "operator_allow_delete",
    OPERATOR_REPLAY: "operator_allow_replay",
    SECRET_USE: "operator_allow_secret_use",
}


async def load_caller_role(
    token: Annotated[ValidateResult, Depends(require_token)],
    session: Annotated[AsyncSession, Depends(org_session)],
) -> str:
    if not token.user_id:
        raise ApiError(
            code=INSUFFICIENT_PERMISSIONS,
            message="User-scoped token required",
        )
    result = await session.execute(
        text(
            """
            SELECT role
            FROM ibex_core.users
            WHERE id = :user_id AND org_id = :org_id AND deleted_at IS NULL
            """
        ),
        {"user_id": token.user_id, "org_id": str(token.org_id)},
    )
    role = result.scalar_one_or_none()
    if role is None:
        raise ApiError(code=NOT_FOUND, message=USER_NOT_FOUND_MSG)
    return str(role)


def require_roles(
    allowed: frozenset[str],
    *,
    required_permission: int,
) -> Callable[..., ValidateResult]:
    def _dep(
        token: Annotated[ValidateResult, Depends(require_token)],
        role: Annotated[str, Depends(load_caller_role)],
    ) -> ValidateResult:
        if role not in allowed:
            raise ApiError(
                code=INSUFFICIENT_PERMISSIONS,
                message="Insufficient role",
            )
        if not has_permission(token.permissions, required_permission):
            raise ApiError(
                code=INSUFFICIENT_PERMISSIONS,
                message=INSUFFICIENT_PERMISSIONS_MSG,
            )
        return token

    return _dep


RequireUserManage = Annotated[
    ValidateResult,
    Depends(require_roles(AdminRoles, required_permission=USER_MANAGE)),
]
RequireOrgSettings = Annotated[
    ValidateResult,
    Depends(require_roles(AdminRoles, required_permission=ORG_SETTINGS_WRITE)),
]
RequireOwnerOrgSettings = Annotated[
    ValidateResult,
    Depends(require_roles(OwnerRoles, required_permission=ORG_SETTINGS_WRITE)),
]


def assert_permission(bitmap: int, required: int) -> None:
    """Raise 403 unless the bitmap carries the required permission bit."""
    if not has_permission(bitmap, required):
        raise ApiError(
            code=INSUFFICIENT_PERMISSIONS,
            message=INSUFFICIENT_PERMISSIONS_MSG,
        )


def require_permission(required: int) -> Callable[..., ValidateResult]:
    """Require one permission bit on a bearer token without a role gate."""

    def _dep(
        token: Annotated[ValidateResult, Depends(require_token)],
    ) -> ValidateResult:
        assert_permission(token.permissions, required)
        return token

    return _dep


def require_any_permission(*required: int) -> Callable[..., ValidateResult]:
    """Require at least one of the given permission bits on a bearer token."""

    def _dep(
        token: Annotated[ValidateResult, Depends(require_token)],
    ) -> ValidateResult:
        if not any(has_permission(token.permissions, bit) for bit in required):
            raise ApiError(
                code=INSUFFICIENT_PERMISSIONS,
                message=INSUFFICIENT_PERMISSIONS_MSG,
            )
        return token

    return _dep


RequireBillingRead = Annotated[
    ValidateResult,
    Depends(require_permission(BILLING_READ)),
]
# Org-management reads that carry the operator metadata bit check that bit only.
# ``RequireOperatorMetadataRead`` also applies the operator feature gate and the
# per-action kill switches, which govern the operator console session/SSE
# surface (``Settings.operator_feature_enabled`` defaults to off); a bearer-token
# management read must not be unavailable because that surface is disabled.
RequireMetadataRead = Annotated[
    ValidateResult,
    Depends(require_permission(OPERATOR_METADATA_READ)),
]
# Token-management entry gate: either management bit admits the request; the
# route enforces the operation-specific bit (TOKEN_CREATE vs TOKEN_REVOKE) so a
# revoke-only token keeps working for delete and cannot create.
RequireTokenManage = Annotated[
    ValidateResult,
    Depends(require_any_permission(TOKEN_CREATE, TOKEN_REVOKE)),
]


async def _assert_operator_admin_role_and_permission(
    operator: OperatorSessionAuthorization,
    factory: async_sessionmaker[AsyncSession],
    *,
    required_permission: int,
) -> None:
    """Fail closed unless the session subject is an active owner/admin with the bit."""
    async with session_with_org(factory, str(operator.org_id)) as session:
        result = await session.execute(
            text(
                """
                SELECT role
                FROM ibex_core.users
                WHERE id = :user_id AND org_id = :org_id AND deleted_at IS NULL
                """
            ),
            {"user_id": operator.subject, "org_id": str(operator.org_id)},
        )
    role = result.scalar_one_or_none()
    if role is None or str(role) not in AdminRoles:
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message="Insufficient role")
    if not has_permission(operator.permissions, required_permission):
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message=INSUFFICIENT_PERMISSIONS_MSG)


async def authorize_operator_session(
    operator: OperatorSessionAuthorization,
    factory: async_sessionmaker[AsyncSession],
    *,
    required_permission: int,
) -> OperatorSessionAuthorization:
    """Fail closed unless the verified session holds an active owner/admin role and bit."""
    await _assert_operator_admin_role_and_permission(
        operator,
        factory,
        required_permission=required_permission,
    )
    return operator


async def require_operator_session_settings_write(
    operator: Annotated[
        OperatorSessionAuthorization, Depends(require_operator_session)
    ],
    factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> OperatorSessionAuthorization:
    """Require a verified browser session, owner/admin role, and org settings write.

    Used where the session only needs the role and permission (session-bound
    step-up issuance); mutations add a per-action step-up proof on top.
    """
    return await authorize_operator_session(
        operator,
        factory,
        required_permission=ORG_SETTINGS_WRITE,
    )


RequireOperatorSessionSettingsWrite = Annotated[
    OperatorSessionAuthorization, Depends(require_operator_session_settings_write)
]

_OPERATOR_AGENT_STEP_UP_ACTIONS: dict[str, str] = {
    "/v1/operator/agents/{agent_id}/activate": "operator.agent.activate",
    "/v1/operator/agents/{agent_id}/pause": "operator.agent.pause",
    "/v1/operator/agents/{agent_id}/archive": "operator.agent.archive",
}


def _operator_agent_step_up_action(request: Request) -> str:
    """Derive the closed-set step-up action from the server-assigned route template."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    action = _OPERATOR_AGENT_STEP_UP_ACTIONS.get(str(path)) if path is not None else None
    if action is None:
        raise ApiError(
            code=INSUFFICIENT_PERMISSIONS,
            message="Step-up authentication required",
        )
    return action


async def require_operator_agent_write(
    request: Request,
    operator: Annotated[
        OperatorSessionAuthorization, Depends(require_operator_session)
    ],
    factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> OperatorSessionAuthorization:
    """Require verified session, owner/admin role, org settings write, and step-up."""
    await authorize_operator_session(
        operator,
        factory,
        required_permission=ORG_SETTINGS_WRITE,
    )
    token = ValidateResult(
        org_id=operator.org_id,
        permissions=operator.permissions,
        user_id=operator.subject,
        token_id=operator.session_id,
    )
    await enforce_step_up(
        request,
        token,
        action=StepUpAction(
            required_permission=ORG_SETTINGS_WRITE,
            action=_operator_agent_step_up_action(request),
        ),
    )
    return operator


RequireOperatorAgentWrite = Annotated[
    OperatorSessionAuthorization, Depends(require_operator_agent_write)
]


def require_operator_legal_hold_manage() -> Callable[..., OperatorSessionAuthorization]:
    """Require a verified browser session, owner/admin role, permission, and step-up."""

    async def _dep(
        request: Request,
        operator: Annotated[
            OperatorSessionAuthorization, Depends(require_operator_session)
        ],
        factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
    ) -> OperatorSessionAuthorization:
        await _assert_operator_admin_role_and_permission(
            operator,
            factory,
            required_permission=LEGAL_HOLD_MANAGE,
        )
        token = ValidateResult(
            org_id=operator.org_id,
            permissions=operator.permissions,
            user_id=operator.subject,
            token_id=operator.session_id,
        )
        await enforce_step_up(
            request,
            token,
            action=StepUpAction(
                required_permission=LEGAL_HOLD_MANAGE,
                action="legal_hold.manage",
            ),
        )
        return operator

    return _dep


RequireLegalHoldManage = Annotated[
    OperatorSessionAuthorization, Depends(require_operator_legal_hold_manage())
]


def require_legal_hold_manage() -> Callable[..., ValidateResult]:
    """Deprecated PAT helper retained for isolated compatibility tests only.

    No mounted legal-hold mutation route uses this dependency. Browser mutations
    use ``require_operator_legal_hold_manage`` above.
    """

    async def _dep(
        request: Request,
        token: Annotated[
            ValidateResult,
            Depends(require_roles(AdminRoles, required_permission=LEGAL_HOLD_MANAGE)),
        ],
        # The operator session is a dependency for its side effect: verifying it
        # sets request.state.ibex_session_id, which is what the proof binds to.
        _operator_session: Annotated[
            OperatorSessionAuthorization | None, Depends(_maybe_operator_session)
        ] = None,
    ) -> ValidateResult:
        await enforce_step_up(
            request,
            token,
            action=StepUpAction(
                required_permission=LEGAL_HOLD_MANAGE,
                action="legal_hold.manage",
            ),
        )
        return token

    return _dep


def assert_path_org(token_org: UUID, path_org: UUID) -> None:
    if token_org != path_org:
        # Anti-enumeration: do not reveal whether the org exists elsewhere.
        raise ApiError(code=NOT_FOUND, message=ORG_NOT_FOUND_MSG)


def _settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def _assert_operator_feature_enabled(settings: Settings) -> None:
    if not settings.operator_feature_enabled:
        raise ApiError(code=SERVICE_DEGRADED, message="Operator feature disabled")


def _assert_operator_action_enabled(settings: Settings, required: int) -> None:
    attr = _KILL_SWITCH_BY_PERM.get(required)
    if attr is not None and not bool(getattr(settings, attr, False)):
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message="Action disabled by policy")


def _assert_operator_bitmap(bitmap: int, required: int) -> None:
    if not has_permission(bitmap, required):
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message=INSUFFICIENT_PERMISSIONS_MSG)
    if requires_step_up(required):
        raise ApiError(code=INSUFFICIENT_PERMISSIONS, message="Step-up authentication required")


def assert_operator_permission(
    settings: Settings,
    bitmap: int,
    required: int,
) -> None:
    """Check non-step-up operator access; high-impact actions use an async dependency."""
    _assert_operator_feature_enabled(settings)
    _assert_operator_action_enabled(settings, required)
    _assert_operator_bitmap(bitmap, required)


def require_operator_metadata_session(
    request: Request,
    operator: Annotated[
        OperatorSessionAuthorization, Depends(require_operator_session)
    ],
) -> OperatorSessionAuthorization:
    """Require the operator metadata-read bit on a verified operator session."""
    assert_operator_permission(
        request.app.state.settings,
        operator.permissions,
        OPERATOR_METADATA_READ,
    )
    return operator


def require_operator_permission(required: int) -> Callable[..., ValidateResult]:
    async def _dep(
        request: Request,
        token: Annotated[ValidateResult, Depends(require_token)],
        # Kept for its side effect: verifying the operator session sets
        # request.state.ibex_session_id, which is what the proof binds to.
        _operator_session: Annotated[
            OperatorSessionAuthorization | None, Depends(_maybe_operator_session)
        ] = None,
    ) -> ValidateResult:
        needs_step_up = requires_step_up(required)
        settings = _settings(request)
        _assert_operator_feature_enabled(settings)
        _assert_operator_action_enabled(settings, required)
        if not has_permission(token.permissions, required):
            raise ApiError(code=INSUFFICIENT_PERMISSIONS, message=INSUFFICIENT_PERMISSIONS_MSG)
        if needs_step_up:
            await enforce_step_up(
                request,
                token,
                action=StepUpAction(
                    required_permission=required,
                    action=f"operator.permission.{required}",
                ),
            )
        return token

    return _dep


async def _maybe_operator_session(
    request: Request,
) -> OperatorSessionAuthorization | None:
    """Validate the operator session only when a step-up proof is presented."""
    if not request.headers.get("X-IBEX-Step-Up"):
        return None
    return await require_operator_session(request)


RequireOperatorMetadataRead = Annotated[
    ValidateResult,
    Depends(require_operator_permission(OPERATOR_METADATA_READ)),
]
