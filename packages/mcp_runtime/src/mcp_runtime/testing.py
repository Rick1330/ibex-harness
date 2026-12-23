"""Test-only helpers shared by the IBEX MCP service suites.

Runtime code must not import this module.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
from starlette.types import ASGIApp

_PAYLOAD_CODE = "PAYLOAD_TOO_LARGE"


def mcp_headers(
    *,
    token: str | None,
    protocol_header: str,
    protocol_version: str,
    request_id: str | None = None,
) -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        protocol_header: protocol_version,
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return headers


def initialize_payload(protocol_version: str, *, request_id: int = 1) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "initialize",
        "params": {
            "protocolVersion": protocol_version,
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }


def padded_json_body(payload: Mapping[str, Any], *, pad_to: int | None = None) -> bytes:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if pad_to is None:
        return raw
    if len(raw) > pad_to:
        raise ValueError(f"payload is {len(raw)} bytes, exceeds pad_to={pad_to}")
    return raw + b" " * (pad_to - len(raw))


def assert_payload_too_large(
    response: httpx.Response,
    *,
    docs_base_url: str,
    expected_request_id: str | None = None,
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
    assert error["code"] == _PAYLOAD_CODE
    assert error["message"] == "Request body too large"
    assert error["request_id"] == request_id
    assert error["docs_url"] == f"{docs_base_url}/errors/{_PAYLOAD_CODE}"
    assert error["timestamp"].endswith("Z")
    assert response.text != "Request body too large"


async def chunked_mcp_post(
    app: ASGIApp,
    body: bytes,
    *,
    headers: Mapping[str, str],
) -> httpx.Response:
    sent: list[dict[str, Any]] = []
    mid = len(body) // 2
    chunks = [body[:mid], body[mid:]]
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
            *[
                (name.lower().encode("latin-1"), value.encode("latin-1"))
                for name, value in headers.items()
            ],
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

    await app(scope, receive, send)  # type: ignore[arg-type]
    start = next(message for message in sent if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"")
        for message in sent
        if message["type"] == "http.response.body"
    )
    return httpx.Response(
        status_code=start["status"],
        headers=start["headers"],
        content=response_body,
        request=httpx.Request("POST", "http://testserver/mcp"),
    )
