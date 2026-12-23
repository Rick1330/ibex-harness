"""Whole-body request caps wired into the memory FastAPI host."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import Request
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app import reqid
from app.auth.client import StaticTokenValidator
from app.config import Settings
from app.main import create_app
from tests.envelope_assertions import assert_error_envelope

Header = tuple[bytes, bytes]
Message = dict[str, Any]

_LIMIT = 16
_DOCS_BASE_URL = "https://docs.example.test/memory/"


@dataclass(frozen=True, slots=True)
class _LimitErrorExpectation:
    status: int
    code: str
    message: str
    docs_url: str


_BODY_TOO_LARGE = _LimitErrorExpectation(
    status=413,
    code="PAYLOAD_TOO_LARGE",
    message="Request body too large",
    docs_url=f"{_DOCS_BASE_URL.rstrip('/')}/errors/PAYLOAD_TOO_LARGE",
)
_INVALID_CONTENT_LENGTH = _LimitErrorExpectation(
    status=400,
    code="VALIDATION_ERROR",
    message="Invalid Content-Length header",
    docs_url=f"{_DOCS_BASE_URL.rstrip('/')}/errors/VALIDATION_ERROR",
)


@pytest.fixture(autouse=True)
def _reset_request_id_context() -> Iterator[None]:
    token = reqid._request_id_var.set(None)
    try:
        yield
    finally:
        reqid._request_id_var.reset(token)


def _build_app(
    *,
    max_body_bytes: int = _LIMIT,
    docs_base_url: str = _DOCS_BASE_URL,
) -> tuple[Any, list[bytes]]:
    seen_bodies: list[bytes] = []
    app = create_app(
        settings=Settings(
            database_url=None,
            max_request_body_bytes=max_body_bytes,
            docs_base_url=docs_base_url,
        ),
        validator=StaticTokenValidator({}, available=True),
    )

    @app.post("/_test/echo")
    async def echo(request: Request) -> dict[str, object]:
        body = await request.body()
        seen_bodies.append(body)
        return {"length": len(body), "body": body.decode("latin-1")}

    @app.get("/_test/stream")
    async def stream() -> StreamingResponse:
        async def events() -> AsyncIterator[str]:
            yield "data: one\n\n"
            yield "data: two\n\n"
            yield "data: three\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    return app, seen_bodies


def _scope(method: str, path: str, headers: list[Header]) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": list(headers),
        "state": {},
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8005),
    }


class _ReceiveScript:
    def __init__(self, messages: list[Message]) -> None:
        self._messages = list(messages)
        self.calls = 0

    async def __call__(self) -> Message:
        self.calls += 1
        if not self._messages:
            raise AssertionError("receive called after script exhausted")
        return self._messages.pop(0)


def _body_messages(chunks: list[bytes]) -> list[Message]:
    return [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]


def _invoke(
    app: Any,
    scope: dict[str, Any],
    receive: Any,
) -> list[Message]:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def _response_start(sent: list[Message]) -> Message:
    starts = [message for message in sent if message["type"] == "http.response.start"]
    assert len(starts) == 1
    return starts[0]


def _response_body(sent: list[Message]) -> bytes:
    return b"".join(
        message.get("body", b"")
        for message in sent
        if message["type"] == "http.response.body"
    )


def _single_request_id_header(start: Message) -> str:
    values = [
        value.decode("latin-1")
        for name, value in start["headers"]
        if name.lower() == b"x-request-id"
    ]
    assert len(values) == 1, values
    return values[0]


def _assert_limit_error(
    sent: list[Message],
    expected: _LimitErrorExpectation,
    expected_request_id: str | None = None,
) -> dict[str, Any]:
    start = _response_start(sent)
    assert start["status"] == expected.status
    headers = [(name.lower(), value) for name, value in start["headers"]]
    content_types = [value for name, value in headers if name == b"content-type"]
    assert content_types == [b"application/json"]
    request_id = _single_request_id_header(start)
    if expected_request_id is not None:
        assert request_id == expected_request_id
    body = _response_body(sent)
    lengths = [value for name, value in headers if name == b"content-length"]
    assert lengths == [str(len(body)).encode("ascii")]
    payload = json.loads(body.decode("utf-8"))
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == expected.code
    assert error["message"] == expected.message
    assert error["request_id"] == request_id
    assert error["docs_url"] == expected.docs_url
    assert error["timestamp"].endswith("Z")
    return error


def test_body_at_limit_succeeds_and_route_sees_exact_bytes() -> None:
    app, seen = _build_app()
    body = b"0123456789abcdef"
    assert len(body) == _LIMIT
    inbound = str(uuid4())

    with TestClient(app) as client:
        response = client.post(
            "/_test/echo",
            content=body,
            headers={"X-Request-ID": inbound, "content-type": "application/octet-stream"},
        )

    assert response.status_code == 200
    assert seen == [body]
    assert response.json() == {"length": _LIMIT, "body": body.decode("latin-1")}
    assert response.headers.get_list("X-Request-ID") == [inbound]
    assert response.headers["content-length"] == str(len(response.content))


def test_body_over_limit_returns_413_envelope_and_skips_route() -> None:
    app, seen = _build_app()
    body = b"x" * (_LIMIT + 1)
    inbound = str(uuid4())

    with TestClient(app) as client:
        response = client.post(
            "/_test/echo",
            content=body,
            headers={"X-Request-ID": inbound, "content-type": "application/octet-stream"},
        )

    assert response.status_code == 413
    assert seen == []
    assert response.headers.get_list("X-Request-ID") == [inbound]
    error = assert_error_envelope(response, "PAYLOAD_TOO_LARGE")
    assert error["message"] == "Request body too large"
    assert error["request_id"] == inbound
    assert error["docs_url"] == f"{_DOCS_BASE_URL.rstrip('/')}/errors/PAYLOAD_TOO_LARGE"


def test_body_over_limit_without_inbound_request_id_generates_one_for_header_and_envelope() -> None:
    app, seen = _build_app()

    with TestClient(app) as client:
        response = client.post(
            "/_test/echo",
            content=b"x" * (_LIMIT + 1),
            headers={"content-type": "application/octet-stream"},
        )

    assert response.status_code == 413
    assert seen == []
    request_ids = response.headers.get_list("X-Request-ID")
    assert len(request_ids) == 1
    error = assert_error_envelope(response, "PAYLOAD_TOO_LARGE")
    assert error["request_id"] == request_ids[0]
    assert UUID(request_ids[0]).version == 4


def test_chunked_body_at_limit_is_counted_and_reaches_route_with_exact_bytes() -> None:
    app, seen = _build_app(max_body_bytes=10)
    receive = _ReceiveScript(_body_messages([b"abc", b"defg", b"hij"]))
    scope = _scope(
        "POST",
        "/_test/echo",
        [(b"content-type", b"application/octet-stream"), (b"transfer-encoding", b"chunked")],
    )

    sent = _invoke(app, scope, receive)

    assert _response_start(sent)["status"] == 200
    assert seen == [b"abcdefghij"]
    assert receive.calls == 3
    assert json.loads(_response_body(sent)) == {"length": 10, "body": "abcdefghij"}


@pytest.mark.parametrize(
    ("headers", "chunks", "expected_calls", "chunked"),
    [
        (
            [(b"content-type", b"application/octet-stream"), (b"transfer-encoding", b"chunked")],
            [b"12345", b"678901", b"extra"],
            2,
            True,
        ),
        (
            [(b"content-type", b"application/octet-stream")],
            [b"x" * 11],
            1,
            False,
        ),
    ],
    ids=["chunked", "no-content-length-no-transfer-encoding"],
)
def test_streamed_body_over_limit_is_counted_and_rejected_before_route(
    headers: list[Header],
    chunks: list[bytes],
    expected_calls: int,
    chunked: bool,
) -> None:
    app, seen = _build_app(max_body_bytes=10)
    inbound = str(uuid4())
    request_headers = headers + [(b"x-request-id", inbound.encode("ascii"))]
    normalized_headers = [(name.lower(), value.lower()) for name, value in request_headers]
    # Genuinely chunked scopes carry transfer-encoding: chunked and no content-length.
    assert all(name != b"content-length" for name, _ in normalized_headers)
    if chunked:
        assert (b"transfer-encoding", b"chunked") in normalized_headers
    else:
        assert all(name != b"transfer-encoding" for name, _ in normalized_headers)
    receive = _ReceiveScript(_body_messages(chunks))
    scope = _scope("POST", "/_test/echo", request_headers)

    sent = _invoke(app, scope, receive)

    assert seen == []
    assert receive.calls == expected_calls
    _assert_limit_error(sent, _BODY_TOO_LARGE, expected_request_id=inbound)


@pytest.mark.parametrize(
    "raw_content_length",
    [b"-1", b"abc", b"", b"  ", b"1.5", b"+5", b"1 0"],
)
def test_malformed_or_negative_content_length_returns_400_envelope(
    raw_content_length: bytes,
) -> None:
    app, seen = _build_app()
    inbound = str(uuid4())

    async def receive() -> Message:
        raise AssertionError("receive must not be called when Content-Length is rejected")

    scope = _scope(
        "POST",
        "/_test/echo",
        [
            (b"content-type", b"application/octet-stream"),
            (b"content-length", raw_content_length),
            (b"x-request-id", inbound.encode("ascii")),
        ],
    )

    sent = _invoke(app, scope, receive)

    assert seen == []
    _assert_limit_error(sent, _INVALID_CONTENT_LENGTH, expected_request_id=inbound)


def test_get_streaming_response_is_preserved_under_body_limit() -> None:
    app, seen = _build_app(max_body_bytes=1)

    with TestClient(app) as client:
        response = client.get("/_test/stream")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == "data: one\n\ndata: two\n\ndata: three\n\n"
    assert seen == []
