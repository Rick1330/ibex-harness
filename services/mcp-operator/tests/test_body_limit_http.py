"""Whole-body request caps on the operator MCP HTTP surface."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.protocol import MCP_PROTOCOL_VERSION_HEADER, PROTOCOL_VERSION_LATEST
from tests.fixtures import (
    TOKEN_A,
    AppOptions,
    disabled_settings,
    make_app,
    make_settings,
)

LIMIT = 512
DOCS = "https://docs.example.test"
PAYLOAD_CODE = "PAYLOAD_TOO_LARGE"


def _headers(*, token: str | None = TOKEN_A, request_id: str | None = None) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        MCP_PROTOCOL_VERSION_HEADER: PROTOCOL_VERSION_LATEST,
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


def _body(payload: dict[str, Any], *, pad_to: int | None = None) -> bytes:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if pad_to is None:
        return raw
    assert len(raw) <= pad_to
    return raw + b" " * (pad_to - len(raw))


def _initialize_payload() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION_LATEST,
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }


def _tool_call_payload() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 9,
        "method": "tools/call",
        "params": {"name": "budget.get", "arguments": {"limit": 5}},
    }


def _app(
    *, limit: int = LIMIT, docs_base_url: str = DOCS
) -> tuple[TestClient, list[tuple[Any, Any]], list[str]]:
    calls: list[tuple[Any, Any]] = []

    async def executor(ctx: Any, args: Any) -> dict[str, Any]:
        calls.append((ctx, args))
        return {}

    client, sink = make_app(
        AppOptions(
            settings=make_settings(
                max_request_body_bytes=limit,
                docs_base_url=docs_base_url,
            ),
            executor=executor,
        )
    )
    return client, calls, sink.events


def _assert_413(
    response: httpx.Response,
    *,
    expected_request_id: str | None,
) -> None:
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/json"
    request_ids = response.headers.get_list("x-request-id")
    assert len(request_ids) == 1
    request_id = request_ids[0]
    if expected_request_id is not None:
        assert request_id == expected_request_id
    else:
        assert UUID(request_id).version == 4
    payload = response.json()
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == PAYLOAD_CODE
    assert error["message"] == "Request body too large"
    assert error["request_id"] == request_id
    assert error["docs_url"] == f"{DOCS}/errors/{PAYLOAD_CODE}"
    assert error["timestamp"].endswith("Z")
    assert response.text != "Request body too large"


@pytest.mark.parametrize("pad_to", [None, LIMIT], ids=["under-cap", "exact-cap"])
def test_authenticated_body_at_or_under_cap_is_accepted(pad_to: int | None) -> None:
    client, calls, events = _app()
    body = _body(_initialize_payload(), pad_to=pad_to)
    if pad_to is not None:
        assert len(body) == LIMIT
    with client:
        response = client.post("/mcp", headers=_headers(), content=body)
        assert client.app.state.operator.mcp_app.settings.max_request_body_size == LIMIT
    assert response.status_code in (200, 202), response.text
    assert response.json()["result"]["protocolVersion"] == PROTOCOL_VERSION_LATEST
    assert calls == []
    assert events == []


def test_oversized_authenticated_tool_call_returns_ibex_envelope_without_invoking_tool() -> None:
    client, calls, events = _app()
    request_id = str(uuid4())
    body = _body(_tool_call_payload(), pad_to=LIMIT + 1)
    assert len(body) == LIMIT + 1
    with client:
        response = client.post("/mcp", headers=_headers(request_id=request_id), content=body)
    _assert_413(response, expected_request_id=request_id)
    assert calls == []
    assert events == []


def test_oversized_request_without_request_id_generates_one() -> None:
    client, calls, events = _app()
    body = _body(_initialize_payload(), pad_to=LIMIT + 1)
    with client:
        response = client.post("/mcp", headers=_headers(), content=body)
    _assert_413(response, expected_request_id=None)
    assert calls == []
    assert events == []


def test_oversized_unauthenticated_request_is_rejected_by_auth_first() -> None:
    client, calls, events = _app()
    body = _body(_initialize_payload(), pad_to=LIMIT + 1)
    with client:
        response = client.post("/mcp", headers=_headers(token=None), content=body)
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers
    assert calls == []
    assert all(event.tool_name == "auth" for event in events)


async def _chunked_post(application: FastAPI, body: bytes) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    mid = len(body) // 2
    chunks = [body[:mid], body[mid:]]
    request_id = str(uuid4())
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/mcp",
        "raw_path": b"/mcp",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", f"Bearer {TOKEN_A}".encode()),
            (b"accept", b"application/json, text/event-stream"),
            (b"content-type", b"application/json"),
            (MCP_PROTOCOL_VERSION_HEADER.lower().encode(), PROTOCOL_VERSION_LATEST.encode()),
            (b"x-request-id", request_id.encode()),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    pending = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]

    async def receive() -> dict[str, Any]:
        if pending:
            return pending.pop(0)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await application(scope, receive, send)  # type: ignore[arg-type]
    return sent


def _asgi_response(sent: list[dict[str, Any]]) -> httpx.Response:
    start = next(message for message in sent if message["type"] == "http.response.start")
    body = b"".join(
        message.get("body", b"")
        for message in sent
        if message["type"] == "http.response.body"
    )
    return httpx.Response(
        status_code=start["status"],
        headers=start["headers"],
        content=body,
        request=httpx.Request("POST", "http://testserver/mcp"),
    )


def test_chunked_body_without_content_length_over_cap_is_rejected() -> None:
    client, calls, events = _app()
    body = _body(_tool_call_payload(), pad_to=LIMIT + 1)
    application = client.app
    sent = asyncio.run(_chunked_post(application, body))
    response = _asgi_response(sent)
    _assert_413(response, expected_request_id=response.headers["x-request-id"])
    assert calls == []
    assert events == []


def test_disabled_gateway_probes_unchanged_with_body_cap_configured() -> None:
    client, _sink = make_app(
        AppOptions(
            settings=disabled_settings(
                max_request_body_bytes=1,
                docs_base_url=DOCS,
            ),
            executor=None,
            validator=None,
        )
    )
    with client:
        assert client.get("/health").status_code == 200
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "service": "mcp-operator", "enabled": False}
        assert client.get("/metrics").status_code == 200
        assert client.post("/mcp", content=b"{}").status_code == 404
