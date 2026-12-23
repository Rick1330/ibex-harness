"""Whole-body request caps through the real API ASGI stack."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse

from app.config import Settings
from app.main import create_app
from app.request_body_limits import build_body_limit_config

Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
_DOCS = "https://docs.example.test"
_DEFAULT_CAP = 64
_VERSION_CAP = 128
_STREAM_CHUNKS = (b"data: one\n\n", b"data: two\n\n", b"data: end\n\n")


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": None,
        "environment": "development",
        "docs_base_url": _DOCS,
        "max_request_body_bytes": _DEFAULT_CAP,
        "max_rate_card_version_request_body_bytes": _VERSION_CAP,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _build_app(settings: Settings | None = None) -> tuple[FastAPI, list[bytes]]:
    app = create_app(settings=settings or _settings())
    received: list[bytes] = []

    @app.post("/__test/echo")
    async def echo(request: Request) -> Response:
        body = await request.body()
        received.append(body)
        return Response(content=body, media_type="application/octet-stream")

    @app.get("/__test/stream")
    async def stream() -> StreamingResponse:
        async def chunks():
            for chunk in _STREAM_CHUNKS:
                yield chunk

        return StreamingResponse(chunks(), media_type="text/event-stream")

    return app, received


def _asgi_scope(
    method: str,
    path: str,
    headers: list[tuple[bytes, bytes]],
) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 40000),
        "server": ("testserver", 80),
    }


async def _run_asgi(
    app: FastAPI,
    scope: dict[str, Any],
    receive: Receive,
) -> list[Message]:
    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    await app(scope, receive, send)
    return sent


def _receive_script(messages: list[Message]) -> tuple[Receive, list[Message]]:
    pending = list(messages)
    calls: list[Message] = []

    async def receive() -> Message:
        message = pending.pop(0) if pending else {"type": "http.disconnect"}
        calls.append(message)
        return message

    return receive, calls


def _response_parts(sent: list[Message]) -> tuple[Message, list[Message], bytes]:
    starts = [message for message in sent if message["type"] == "http.response.start"]
    assert len(starts) == 1
    bodies = [message for message in sent if message["type"] == "http.response.body"]
    return starts[0], bodies, b"".join(message.get("body", b"") for message in bodies)


@dataclass(frozen=True, slots=True)
class _ErrorExpectation:
    status: int
    code: str
    message: str
    request_id: str | None = None


_TOO_LARGE = _ErrorExpectation(
    status=413,
    code="PAYLOAD_TOO_LARGE",
    message="Request body too large",
)


def _assert_envelope_error(
    response: httpx.Response,
    expected: _ErrorExpectation,
) -> dict[str, Any]:
    assert response.status_code == expected.status, response.text
    assert response.headers.get_list("x-request-id") == [
        expected.request_id or response.headers["x-request-id"]
    ]
    payload = response.json()
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == expected.code
    assert error["message"] == expected.message
    assert error["request_id"] == response.headers["x-request-id"]
    assert error["docs_url"] == f"{_DOCS}/errors/{expected.code}"
    return error


def test_body_limit_config_maps_default_and_rate_card_version_scopes() -> None:
    config = build_body_limit_config(_settings())
    assert config.max_body_bytes == _DEFAULT_CAP
    assert config.docs_base_url == _DOCS
    assert config.request_id is not None
    limit_for_scope = config.limit_for_scope
    assert limit_for_scope is not None

    version_path = (
        f"/v1/organizations/{uuid4()}/rate-cards/{uuid4()}/versions"
    )
    assert limit_for_scope({"method": "POST", "path": version_path}) == _VERSION_CAP
    assert (
        limit_for_scope({"method": "post", "path": f"{version_path}/"}) == _VERSION_CAP
    )
    assert limit_for_scope({"method": "GET", "path": version_path}) == _DEFAULT_CAP
    assert (
        limit_for_scope({"method": "POST", "path": f"{version_path}/extra"})
        == _DEFAULT_CAP
    )
    assert (
        limit_for_scope({"method": "POST", "path": "/v1/organizations/a/rate-cards"})
        == _DEFAULT_CAP
    )


@pytest.mark.parametrize("size", [_DEFAULT_CAP - 1, _DEFAULT_CAP])
async def test_body_at_or_under_cap_succeeds_and_route_sees_exact_body(
    size: int,
) -> None:
    app, received = _build_app()
    body = bytes(range(size)) if size < 256 else b"x" * size
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        response = await client.post("/__test/echo", content=body)

    assert response.status_code == 200, response.text
    assert response.content == body
    assert received == [body]


async def test_body_over_cap_returns_413_envelope_and_skips_route() -> None:
    app, received = _build_app()
    request_id = str(uuid4())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/__test/echo",
            content=b"x" * (_DEFAULT_CAP + 1),
            headers={"X-Request-ID": request_id},
        )

    _assert_envelope_error(
        response,
        _ErrorExpectation(
            status=413,
            code="PAYLOAD_TOO_LARGE",
            message="Request body too large",
            request_id=request_id,
        ),
    )
    assert received == []


async def test_chunked_body_without_content_length_is_counted_and_rejected() -> None:
    app, received = _build_app()
    scope_headers = [(b"transfer-encoding", b"chunked")]
    assert not any(name.lower() == b"content-length" for name, _ in scope_headers)
    messages = [
        {"type": "http.request", "body": b"a" * 40, "more_body": True},
        {"type": "http.request", "body": b"b" * 40, "more_body": False},
    ]
    receive, calls = _receive_script(messages)

    sent = await _run_asgi(
        app,
        _asgi_scope("POST", "/__test/echo", scope_headers),
        receive,
    )

    start, _bodies, body = _response_parts(sent)
    assert start["status"] == 413
    assert body
    payload = json.loads(body.decode("utf-8"))["error"]
    assert payload["code"] == "PAYLOAD_TOO_LARGE"
    assert payload["message"] == "Request body too large"
    assert payload["docs_url"] == f"{_DOCS}/errors/PAYLOAD_TOO_LARGE"
    assert calls == messages[:2]
    assert received == []


async def test_chunked_body_without_content_length_under_cap_is_replayed() -> None:
    app, received = _build_app()
    chunks = [b"a" * 30, b"b" * (_DEFAULT_CAP - 30)]
    messages = [
        {"type": "http.request", "body": chunk, "more_body": index == 0}
        for index, chunk in enumerate(chunks)
    ]
    receive, _calls = _receive_script(messages)

    sent = await _run_asgi(
        app,
        _asgi_scope(
            "POST",
            "/__test/echo",
            [(b"transfer-encoding", b"chunked")],
        ),
        receive,
    )

    start, _bodies, body = _response_parts(sent)
    assert start["status"] == 200
    assert body == b"".join(chunks)
    assert received == [b"".join(chunks)]


async def test_get_streaming_response_is_not_buffered_and_returns_all_chunks() -> None:
    app, _received = _build_app()
    block = asyncio.Event()

    async def receive() -> Message:
        await block.wait()
        return {"type": "http.disconnect"}

    sent = await _run_asgi(
        app,
        _asgi_scope("GET", "/__test/stream", []),
        receive,
    )

    start, bodies, body = _response_parts(sent)
    assert start["status"] == 200
    content_types = [
        value
        for key, value in start["headers"]
        if key.lower() == b"content-type"
    ]
    assert content_types == [b"text/event-stream; charset=utf-8"]
    assert len(bodies) >= 2
    assert body == b"".join(_STREAM_CHUNKS)


async def test_malformed_content_length_returns_400_envelope() -> None:
    app, received = _build_app()
    receive, calls = _receive_script(
        [{"type": "http.request", "body": b"x", "more_body": False}]
    )

    sent = await _run_asgi(
        app,
        _asgi_scope(
            "POST",
            "/__test/echo",
            [(b"content-length", b"not-a-number")],
        ),
        receive,
    )

    start, _bodies, body = _response_parts(sent)
    assert start["status"] == 400
    payload = json.loads(body.decode("utf-8"))["error"]
    assert payload["code"] == "VALIDATION_ERROR"
    assert payload["message"] == "Invalid Content-Length header"
    assert payload["docs_url"] == f"{_DOCS}/errors/VALIDATION_ERROR"
    assert calls == []
    assert received == []


async def test_rate_card_version_path_uses_larger_cap_than_default_path() -> None:
    app, received = _build_app()
    body = b"x" * 100
    assert _DEFAULT_CAP < len(body) <= _VERSION_CAP
    version_path = (
        f"/v1/organizations/{uuid4()}/rate-cards/{uuid4()}/versions"
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        default_response = await client.post("/__test/echo", content=body)
        version_response = await client.post(version_path, content=body)
        trailing_response = await client.post(f"{version_path}/", content=body)
        too_large_response = await client.post(
            version_path,
            content=b"x" * (_VERSION_CAP + 1),
        )

    _assert_envelope_error(default_response, _TOO_LARGE)
    assert default_response.status_code == 413
    assert version_response.status_code != 413
    assert trailing_response.status_code != 413
    _assert_envelope_error(too_large_response, _TOO_LARGE)
    assert received == []
