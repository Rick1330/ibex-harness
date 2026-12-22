"""ASGI middleware that assigns / echoes X-Request-ID on every response."""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.reqid import HEADER, resolve_inbound, set_current


class RequestIdMiddleware:
    """Resolve the request id before routing and echo exactly one response header."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        request_id = resolve_inbound(headers.get(HEADER.lower()))
        set_current(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                key = HEADER.lower().encode("latin-1")
                raw_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != key
                ]
                raw_headers.append((key, request_id.encode("latin-1")))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.app(scope, receive, send_with_request_id)
