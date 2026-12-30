"""FastAPI dependencies for the management API."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from apierror_py import (
    AUTH_UNAVAILABLE,
    INVALID_TOKEN,
    MISSING_TOKEN,
    ORG_SUSPENDED,
    SERVICE_DEGRADED,
)
from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import TokenValidator, ValidateResult, parse_authorization_header
from app.auth.errors import AuthFailedError, AuthUnavailableError, OrgSuspendedError
from app.auth.served_orgs import served_org_allowed
from app.db import session_with_org
from app.errors import ApiError
from app.operator_session_auth import OperatorSessionAuthorization, require_operator_session
from app.rate_limit_enforcement import enforce_management_rate_limit

_INVALID_TOKEN_MESSAGE = "invalid or revoked token"  # nosec B105 — user-facing error text, not a credential


def _require_api_component(request: Request, attr: str, *, message: str):
    value = getattr(request.app.state.api, attr, None)
    if value is None:
        raise ApiError(code=SERVICE_DEGRADED, message=message)
    return value


def get_validator(request: Request) -> TokenValidator:
    return _require_api_component(request, "validator", message="Auth not configured")


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return _require_api_component(
        request, "session_factory", message="Database not configured"
    )


async def require_token(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    validator: Annotated[TokenValidator, Depends(get_validator)] = None,  # type: ignore[assignment]
) -> ValidateResult:
    result = await _validated_token(authorization, validator)
    _require_served_token_org(request, result.org_id)
    await enforce_management_rate_limit(request, result.org_id)
    return result


async def _validated_token(
    authorization: str | None, validator: TokenValidator
) -> ValidateResult:
    try:
        token_value = parse_authorization_header(authorization)
        return await validator.validate(token_value)
    except OrgSuspendedError as exc:
        raise ApiError(code=ORG_SUSPENDED, message=str(exc)) from exc
    except AuthFailedError as exc:
        code = MISSING_TOKEN if "missing" in str(exc).lower() else INVALID_TOKEN
        raise ApiError(code=code, message=str(exc)) from exc
    except AuthUnavailableError as exc:
        raise ApiError(
            code=AUTH_UNAVAILABLE,
            message="Authentication unavailable",
        ) from exc


def _require_served_token_org(request: Request, org_id: UUID) -> None:
    if not _token_org_served(request, org_id):
        raise ApiError(code=INVALID_TOKEN, message=_INVALID_TOKEN_MESSAGE)


def _token_org_served(request: Request, org_id: UUID) -> bool:
    settings = getattr(request.app.state, "settings", None)
    return served_org_allowed(getattr(settings, "auth_served_orgs", None), org_id)


async def org_session(
    token: Annotated[ValidateResult, Depends(require_token)],
    factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> AsyncIterator[AsyncSession]:
    """Request-scoped DB session with ``app.current_org_id`` set from the token."""
    async with session_with_org(factory, str(token.org_id)) as session:
        yield session


async def operator_org_session(
    operator: Annotated[
        OperatorSessionAuthorization, Depends(require_operator_session)
    ],
    factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> AsyncIterator[AsyncSession]:
    """Request-scoped DB session bound to the AuthService-verified operator org."""
    async with session_with_org(factory, str(operator.org_id)) as session:
        yield session


def org_id_from_token(token: Annotated[ValidateResult, Depends(require_token)]) -> UUID:
    return token.org_id
