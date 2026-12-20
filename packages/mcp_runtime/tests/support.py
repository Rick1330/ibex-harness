"""Shared ASGI harness and Prometheus cleanup helpers for mcp_runtime tests."""

from __future__ import annotations

import itertools
import json
from typing import Any

from prometheus_client import REGISTRY
from starlette.types import ASGIApp, Message, Receive, Scope

_COUNTER = itertools.count()


def unique_metric_prefix(stem: str = "mcp_runtime_test") -> str:
    return f"{stem}_{next(_COUNTER)}"


def unregister_collectors(*collectors: Any) -> None:
    for collector in collectors:
        REGISTRY.unregister(collector)


def http_scope(
    path: str = "/mcp",
    *,
    scope_type: str = "http",
    method: Any = "POST",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> dict[str, Any]:
    return {
        "type": scope_type,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": list(headers or []),
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }


def auth_header(token: str) -> list[tuple[bytes, bytes]]:
    return [(b"authorization", f"Bearer {token}".encode())]


async def empty_receive() -> Message:
    return {"type": "http.request", "body": b"", "more_body": False}


async def call_asgi(
    app: ASGIApp,
    scope: Scope | dict[str, Any],
    *,
    receive: Receive | None = None,
) -> list[Message]:
    messages: list[Message] = []

    async def send(message: Message) -> None:
        messages.append(message)

    await app(scope, receive or empty_receive, send)  # type: ignore[arg-type]
    return messages


def response_status(messages: list[Message]) -> int:
    start = next(m for m in messages if m["type"] == "http.response.start")
    return int(start["status"])


def response_headers(messages: list[Message]) -> dict[str, str]:
    start = next(m for m in messages if m["type"] == "http.response.start")
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in start["headers"]
    }


def response_json(messages: list[Message]) -> Any:
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return json.loads(body)
