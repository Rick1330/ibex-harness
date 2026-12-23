"""Request-scoped access token for AuthService policy snapshot issuance (never log).

Mirrors ``services/mcp-memory/app/access_token.py``: the shared bearer middleware
binds the token alongside the verified principal for the lifetime of the request
and clears both afterwards. Only the policy snapshot fetcher reads it, to forward
the caller's bearer to ``AuthService.IssuePolicySnapshot`` as gRPC metadata.
Never include this value in logs, audit events, errors, or tool results.
"""

from __future__ import annotations

from contextvars import ContextVar

from app.errors import AuthFailedError

_access_token: ContextVar[str | None] = ContextVar("mcp_operator_access_token", default=None)


def set_access_token(token: str | None) -> None:
    _access_token.set(token)


def get_access_token() -> str | None:
    return _access_token.get()


def require_access_token() -> str:
    token = _access_token.get()
    if token is None or not token.strip():
        raise AuthFailedError("missing bearer token for policy snapshot issuance")
    return token
