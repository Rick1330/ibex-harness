"""Trusted-loopback X-Forwarded-Proto handling for URL scheme only."""

from __future__ import annotations

from starlette.types import ASGIApp, Receive, Scope, Send

from app.rate_limit import canonical_peer_host

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1"})
_FORWARDED_PROTO = b"x-forwarded-proto"


class ForwardedSchemeMiddleware:
    """Adopt X-Forwarded-Proto only from a loopback transport peer.

    uvicorn runs with --no-proxy-headers so caller-supplied forwarding headers
    cannot rewrite scope["client"]. The edge terminates TLS on loopback and
    supplies the scheme; this middleware changes only scope["scheme"] so slash
    redirects use https. It never modifies scope["client"] or any auth/rate-limit
    identity.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            _apply_forwarded_scheme(scope)
        await self.app(scope, receive, send)


def _apply_forwarded_scheme(scope: Scope) -> None:
    if canonical_peer_host(scope.get("client")) not in _LOOPBACK_HOSTS:
        return
    forwarded = _forwarded_proto(scope)
    if forwarded is not None:
        scope["scheme"] = forwarded


def _forwarded_proto(scope: Scope) -> str | None:
    values = [
        value.decode("latin-1")
        for name, value in scope.get("headers", ())
        if name.lower() == _FORWARDED_PROTO
    ]
    if len(values) != 1:
        return None
    value = values[0].strip().lower()
    if value not in {"http", "https"}:
        return None
    return value
