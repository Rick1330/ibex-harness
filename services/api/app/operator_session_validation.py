"""PAT/bearer validation and served-org gate for operator session routes."""

from __future__ import annotations

from uuid import UUID

from apierror_py import INVALID_TOKEN, SERVICE_DEGRADED

from app.auth.client import (
    AuthFailedError,
    AuthUnavailableError,
    TokenValidator,
    ValidateResult,
)
from app.auth.served_orgs import served_org_allowed
from app.config import Settings, secret_or_none
from app.errors import ApiError

AUTH_UNAVAILABLE = "auth unavailable"
INVALID_TOKEN_MESSAGE = INVALID_TOKEN.lower().replace("_", " ")


def require_served_org(settings: Settings, org_id: UUID) -> None:
    """Reject an out-of-scope PAT org with the generic invalid-token error."""
    if not served_org_allowed(settings.auth_served_orgs, org_id):
        raise ApiError(code=INVALID_TOKEN, message=INVALID_TOKEN_MESSAGE)


async def validate_credential(
    validator: TokenValidator, credential: str
) -> ValidateResult:
    """Validate a PAT/bearer, mapping failures to the existing generic errors."""
    try:
        result = await validator.validate(credential)
    except AuthFailedError as exc:
        raise ApiError(code=INVALID_TOKEN, message=INVALID_TOKEN_MESSAGE) from exc
    except AuthUnavailableError as exc:
        raise ApiError(code=SERVICE_DEGRADED, message=AUTH_UNAVAILABLE) from exc
    return result


SESSION_PUBLIC_KEYS_UNCONFIGURED = "session public keys not configured"


def require_operator_enabled(settings: Settings) -> None:
    if not settings.operator_feature_enabled:
        raise ApiError(
            code=SERVICE_DEGRADED,
            message="operator feature disabled",
            detail="IBEX_OPERATOR_FEATURE_ENABLED=false",
        )


def require_me_verify_material(settings: Settings) -> None:
    if _non_dev_missing_public_keys(settings):
        raise ApiError(
            code=SERVICE_DEGRADED,
            message=SESSION_PUBLIC_KEYS_UNCONFIGURED,
            detail="set DASHBOARD_JWT_PUBLIC_KEYS_PEM",
        )
    if _dev_missing_all_verify_material(settings):
        raise ApiError(
            code=SERVICE_DEGRADED,
            message="session signing secret not configured",
            detail="set JWT_HMAC_SECRET and/or DASHBOARD_JWT_PUBLIC_KEYS_PEM",
        )


def _non_dev_missing_public_keys(settings: Settings) -> bool:
    return settings.environment != "development" and not settings.jwt_public_keys_pem


def _dev_missing_all_verify_material(settings: Settings) -> bool:
    return (
        settings.environment == "development"
        and not secret_or_none(settings.jwt_hmac_secret)
        and not settings.jwt_public_keys_pem
    )
