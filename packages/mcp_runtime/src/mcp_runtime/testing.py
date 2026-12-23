"""Test-only helpers shared by the IBEX MCP service suites.

Runtime code must not import this module.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from starlette.types import ASGIApp

_PAYLOAD_CODE = "PAYLOAD_TOO_LARGE"


@dataclass(frozen=True, slots=True)
class RecordedResponse:
    status_code: int
    headers: tuple[tuple[str, str], ...]
    body: bytes

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.body)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _response_header_values(response: Any, name: str) -> tuple[str, ...]:
    headers = response.headers
    get_list = getattr(headers, "get_list", None)
    if callable(get_list):
        return tuple(get_list(name))
    target = name.lower()
    return tuple(
        value
        for header_name, value in headers
        if header_name.lower() == target
    )


def _response_header(response: Any, name: str) -> str | None:
    headers = response.headers
    get = getattr(headers, "get", None)
    if callable(get):
        return get(name)
    values = _response_header_values(response, name)
    if not values:
        return None
    return ", ".join(values)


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
    response: Any,
    *,
    docs_base_url: str,
    expected_request_id: str | None = None,
) -> None:
    _require(
        response.status_code == 413,
        f"expected 413 Payload Too Large, got {response.status_code}",
    )
    content_type = _response_header(response, "content-type")
    _require(
        content_type == "application/json",
        f"expected application/json content type, got {content_type!r}",
    )
    request_ids = _response_header_values(response, "x-request-id")
    _require(
        len(request_ids) == 1,
        f"expected exactly one x-request-id header, got {request_ids!r}",
    )
    request_id = request_ids[0]
    if expected_request_id is not None:
        _require(
            request_id == expected_request_id,
            f"expected x-request-id {expected_request_id!r}, got {request_id!r}",
        )
    else:
        _require(
            UUID(request_id).version == 4,
            f"expected x-request-id to be a UUID4, got {request_id!r}",
        )
    payload = response.json()
    _require(
        set(payload) == {"error"},
        f"expected payload keys {{'error'}}, got {sorted(payload)!r}",
    )
    error = payload["error"]
    _require(
        error["code"] == _PAYLOAD_CODE,
        f"expected error code {_PAYLOAD_CODE!r}, got {error['code']!r}",
    )
    _require(
        error["message"] == "Request body too large",
        f"expected error message 'Request body too large', got {error['message']!r}",
    )
    _require(
        error["request_id"] == request_id,
        f"expected error request_id {request_id!r}, got {error['request_id']!r}",
    )
    expected_docs_url = f"{docs_base_url}/errors/{_PAYLOAD_CODE}"
    _require(
        error["docs_url"] == expected_docs_url,
        f"expected docs_url {expected_docs_url!r}, got {error['docs_url']!r}",
    )
    _require(
        error["timestamp"].endswith("Z"),
        f"expected UTC Z timestamp suffix, got {error['timestamp']!r}",
    )
    _require(
        response.text != "Request body too large",
        "response body must be the JSON error envelope, not plain text",
    )


async def chunked_mcp_post(
    app: ASGIApp,
    body: bytes,
    *,
    headers: Mapping[str, str],
) -> RecordedResponse:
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
    response_headers = tuple(
        (name.decode("latin-1").lower(), value.decode("latin-1"))
        for name, value in start.get("headers", [])
    )
    return RecordedResponse(
        status_code=int(start["status"]),
        headers=response_headers,
        body=response_body,
    )
