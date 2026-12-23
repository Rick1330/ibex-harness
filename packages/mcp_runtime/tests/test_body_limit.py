"""Shared body-limit middleware re-exported by mcp_runtime."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from apierror_py import BodyLimitConfig as ApiErrorConfig
from apierror_py import BodyLimitMiddleware as ApiErrorMiddleware
from apierror_py.codes import PAYLOAD_TOO_LARGE
from support import (
    call_asgi,
    http_scope,
    response_headers,
    response_json,
    response_status,
)

from mcp_runtime import BodyLimitConfig, BodyLimitMiddleware
from mcp_runtime.body_limit import (
    BodyLimitConfig as RuntimeBodyLimitConfig,
)
from mcp_runtime.body_limit import (
    BodyLimitMiddleware as RuntimeBodyLimitMiddleware,
)


def test_body_limit_is_the_shared_apierror_implementation() -> None:
    assert BodyLimitConfig is ApiErrorConfig is RuntimeBodyLimitConfig
    assert BodyLimitMiddleware is ApiErrorMiddleware is RuntimeBodyLimitMiddleware


def _response_body_size(messages: list[dict[str, Any]]) -> int:
    return sum(
        len(message.get("body", b""))
        for message in messages
        if message["type"] == "http.response.body"
    )


def _assert_413(messages: list[dict[str, Any]]) -> None:
    assert response_status(messages) == 413
    headers = response_headers(messages)
    assert headers["content-type"] == "application/json"
    assert headers["content-length"] == str(_response_body_size(messages))
    request_id = headers["x-request-id"]
    assert UUID(request_id).version == 4
    payload = response_json(messages)
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == PAYLOAD_TOO_LARGE
    assert error["message"] == "Request body too large"
    assert error["request_id"] == request_id
    assert error["docs_url"] == "https://docs.example.com/errors/PAYLOAD_TOO_LARGE"


async def test_declared_content_length_over_cap_returns_ibex_envelope() -> None:
    downstream_calls: list[dict[str, Any]] = []

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope)

    async def receive() -> dict[str, Any]:
        raise AssertionError("receive must not be called for a declared oversized body")

    config = BodyLimitConfig(
        max_body_bytes=5,
        docs_base_url="https://docs.example.com/",
    )
    scope = http_scope(headers=[(b"content-length", b"6")])
    messages = await call_asgi(BodyLimitMiddleware(downstream, config), scope, receive=receive)
    _assert_413(messages)
    assert downstream_calls == []


@pytest.mark.parametrize("chunks", [[b"abc", b"def"], [b"ab", b"cd", b"efg"]])
async def test_chunked_body_over_cap_rejected_as_soon_as_exceeded(chunks: list[bytes]) -> None:
    downstream_calls: list[dict[str, Any]] = []
    received: list[dict[str, Any]] = []
    sent: list[dict[str, Any]] = []

    async def downstream(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        downstream_calls.append(scope)

    pending = list(chunks)

    async def receive() -> dict[str, Any]:
        body = pending.pop(0)
        message = {"type": "http.request", "body": body, "more_body": bool(pending)}
        received.append(message)
        return message

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    config = BodyLimitConfig(max_body_bytes=5, docs_base_url="https://docs.example.com")
    scope = http_scope(headers=[(b"transfer-encoding", b"chunked")])
    await BodyLimitMiddleware(downstream, config)(scope, receive, send)
    _assert_413(sent)
    expected_read: list[dict[str, Any]] = []
    total = 0
    for index, chunk in enumerate(chunks):
        total += len(chunk)
        expected_read.append(
            {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        )
        if total > 5:
            break
    assert received == expected_read
    assert downstream_calls == []


async def test_chunked_body_at_cap_is_replayed_to_downstream() -> None:
    chunks = [b"ab", b"cde"]
    received: list[dict[str, Any]] = []
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        raise AssertionError("downstream must receive the replayed buffer, not the socket")

    async def downstream(scope: dict[str, Any], replay: Any, send: Any) -> None:
        while True:
            message = await replay()
            received.append(message)
            if not message.get("more_body", False):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    socket_messages = [
        {"type": "http.request", "body": chunk, "more_body": index < len(chunks) - 1}
        for index, chunk in enumerate(chunks)
    ]
    expected_replay = [
        {"type": "http.request", "body": b"".join(chunks), "more_body": False}
    ]
    pending = list(socket_messages)

    async def socket_receive() -> dict[str, Any]:
        return pending.pop(0)

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    config = BodyLimitConfig(max_body_bytes=5)
    scope = http_scope(headers=[(b"transfer-encoding", b"chunked")])
    await BodyLimitMiddleware(downstream, config)(scope, socket_receive, send)
    assert received == expected_replay
    assert pending == []
    assert response_status(sent) == 200
