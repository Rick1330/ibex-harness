"""ASGI middleware enforcing the per-peer login rate limit before body parsing."""

from __future__ import annotations

import logging
from typing import Any

from apierror_py import RATE_LIMITED, SERVICE_DEGRADED
from starlette.types import ASGIApp, Receive, Scope, Send

from app.errors import ResponseOpts, envelope_response
from app.rate_limit import (
    LOGIN_SCOPE,
    peer_bucket_from_client,
    record_rate_limit_decision,
)

logger = logging.getLogger(__name__)

LOGIN_PATH = "/v1/operator/session/login"


class LoginRateLimitMiddleware:
    """Pure ASGI login limiter; runs inside SecurityHeaders/HTTPMetrics/CSRF/CORS."""

    def __init__(self, app: ASGIApp, *, state: Any) -> None:
        self.app = app
        self._state = state

    def _is_login_post(self, scope: Scope) -> bool:
        if scope["type"] != "http":
            return False
        method = str(scope.get("method", "")).upper()
        return method == "POST" and scope.get("path") == LOGIN_PATH

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._is_login_post(scope):
            await self.app(scope, receive, send)
            return

        limiter = getattr(self._state, "rate_limiter", None)
        if limiter is None:
            record_rate_limit_decision(LOGIN_SCOPE, "error")
            logger.error(
                "login rate limit unavailable scope=login error_class=MissingLimiter"
            )
            await self._send_unavailable(scope, receive, send)
            return
        bucket = peer_bucket_from_client(scope.get("client"))
        try:
            decision = await limiter.check(LOGIN_SCOPE, bucket)
        except Exception as exc:  # noqa: BLE001 — fail closed on any limiter failure
            record_rate_limit_decision(LOGIN_SCOPE, "error")
            logger.error(
                "login rate limit unavailable scope=login error_class=%s",
                type(exc).__name__,
            )
            await self._send_unavailable(scope, receive, send)
            return

        if not decision.allowed:
            record_rate_limit_decision(LOGIN_SCOPE, "rejected")
            response = envelope_response(
                code=RATE_LIMITED,
                message="login rate limit exceeded",
                opts=ResponseOpts(
                    settings=getattr(self._state, "settings", None),
                    headers=(("Retry-After", str(decision.retry_after_seconds)),),
                ),
            )
            await response(scope, receive, send)
            return

        record_rate_limit_decision(LOGIN_SCOPE, "allowed")
        await self.app(scope, receive, send)

    async def _send_unavailable(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        response = envelope_response(
            code=SERVICE_DEGRADED,
            message="rate limit unavailable",
            opts=ResponseOpts(settings=getattr(self._state, "settings", None)),
        )
        await response(scope, receive, send)
