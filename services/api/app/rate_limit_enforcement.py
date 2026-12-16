"""Authenticated management-API rate-limit enforcement."""

from __future__ import annotations

import logging
from uuid import UUID

from apierror_py import SERVICE_DEGRADED
from fastapi import Request

from app.errors import ApiError, RateLimitError
from app.rate_limit import (
    MANAGEMENT_SCOPE,
    management_bucket,
    record_rate_limit_decision,
)

logger = logging.getLogger(__name__)

# Set only after a successful charge so a request that hits both a bearer
# dependency and an operator-session dependency is charged exactly once.
_CHARGED_ATTR = "ibex_management_rate_limit_charged"


async def enforce_management_rate_limit(request: Request, org_id: UUID) -> None:
    """Charge one management request to the verified organization's bucket."""
    if getattr(request.state, _CHARGED_ATTR, False) is True:
        return
    state = getattr(request.app.state, "api", None)
    limiter = getattr(state, "rate_limiter", None)
    if limiter is None:
        record_rate_limit_decision(MANAGEMENT_SCOPE, "error")
        logger.error(
            "management rate limit unavailable scope=management error_class=MissingLimiter"
        )
        raise ApiError(code=SERVICE_DEGRADED, message="rate limit unavailable")
    bucket = management_bucket(org_id)
    try:
        decision = await limiter.check(MANAGEMENT_SCOPE, bucket)
    except Exception as exc:
        record_rate_limit_decision(MANAGEMENT_SCOPE, "error")
        logger.error(
            "management rate limit unavailable scope=management error_class=%s",
            type(exc).__name__,
        )
        raise ApiError(code=SERVICE_DEGRADED, message="rate limit unavailable") from exc
    if not decision.allowed:
        record_rate_limit_decision(MANAGEMENT_SCOPE, "rejected")
        raise RateLimitError(
            message="management API rate limit exceeded",
            retry_after_seconds=decision.retry_after_seconds,
        )
    record_rate_limit_decision(MANAGEMENT_SCOPE, "allowed")
    setattr(request.state, _CHARGED_ATTR, True)
