"""Core config, header, envelope, and request-id tests for body limits."""

from __future__ import annotations

import asyncio
import json
from dataclasses import FrozenInstanceError, dataclass
from typing import Any
from uuid import UUID

import pytest

from apierror_py import BodyLimitConfig, BodyLimitMiddleware
from apierror_py.codes import PAYLOAD_TOO_LARGE, VALIDATION_ERROR

Message = dict[str, Any]
Header = tuple[bytes, bytes]


class ReceiveScript:
    """Deterministic receive() that records every returned message."""

    def __init__(self, messages: list[Message]) -> None:
        self._messages = list(messages)
        self.calls: list[Message] = []

    async def __call__(self) -> Message:
        if self._messages:
            message = self._messages.pop(0)
        else:
            message = {"type": "http.disconnect"}
        self.calls.append(message)
        return message


class SendRecorder:
    def __init__(self, messages: list[Message] | None = None) -> None:
        self.messages = [] if messages is None else messages

    async def __call__(self, message: Message) -> None:
        self.messages.append(message)


def _scope(
    method: str = "POST",
    path: str = "/test",
    headers: list[Header] | None = None,
) -> dict[str, Any]:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [] if headers is None else headers,
    }


def _ok_response() -> list[Message]:
    return [
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain")],
        },
        {"type": "http.response.body", "body": b"ok", "more_body": False},
    ]


def _streaming_response() -> list[Message]:
    return [
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/event-stream")],
        },
        {"type": "http.response.body", "body": b"data: one\n\n", "more_body": True},
        {"type": "http.response.body", "body": b"data: two\n\n", "more_body": True},
        {"type": "http.response.body", "body": b"data: end\n\n", "more_body": False},
    ]


def _make_draining_app(received: list[Message], response: list[Message]):
    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        while True:
            message = await receive()
            received.append(message)
            if message.get("type") != "http.request" or not message.get("more_body", False):
                break
        for output in response:
            await send(output)

    return app


@dataclass(frozen=True, slots=True)
class ErrorExpectation:
    status: int
    code: str
    message: str
    docs_url: str | None = None


_BODY_TOO_LARGE = ErrorExpectation(413, PAYLOAD_TOO_LARGE, "Request body too large")
_INVALID_CONTENT_LENGTH = ErrorExpectation(
    400, VALIDATION_ERROR, "Invalid Content-Length header"
)


def _assert_error(
    sent: list[Message], expected: ErrorExpectation
) -> dict[str, Any]:
    assert len(sent) == 2
    start, body_message = sent
    assert start["type"] == "http.response.start"
    assert start["status"] == expected.status
    headers = [(name.lower(), value) for name, value in start["headers"]]
    assert {name for name, _ in headers} == {
        b"content-type",
        b"content-length",
        b"x-request-id",
    }
    content_types = [value for name, value in headers if name == b"content-type"]
    assert content_types == [b"application/json"]
    body = body_message["body"]
    assert body_message["type"] == "http.response.body"
    assert body_message.get("more_body", False) is False
    lengths = [value for name, value in headers if name == b"content-length"]
    assert lengths == [str(len(body)).encode("ascii")]
    request_ids = [value for name, value in headers if name == b"x-request-id"]
    assert len(request_ids) == 1

    payload = json.loads(body.decode("utf-8"))
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == expected.code
    assert error["message"] == expected.message
    assert error["request_id"] == request_ids[0].decode("latin-1")
    assert isinstance(error["timestamp"], str)
    assert error["timestamp"].endswith("Z")
    assert set(error) >= {"code", "message", "request_id", "timestamp"}
    if expected.docs_url is None:
        assert "docs_url" not in error
    else:
        assert error["docs_url"] == expected.docs_url
    return error


def _run_error_request(
    config: BodyLimitConfig,
    *,
    headers: list[Header],
    method: str = "POST",
) -> list[Message]:
    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    sent: list[Message] = []
    receive = ReceiveScript([{"type": "http.request", "body": b"x", "more_body": False}])
    middleware = BodyLimitMiddleware(app, config)
    asyncio.run(middleware(_scope(method, headers=headers), receive, SendRecorder(sent)))
    assert receive.calls == []
    return sent


def test_config_requires_positive_limit_and_is_frozen() -> None:
    for value in (0, -1, -100):
        with pytest.raises(ValueError):
            BodyLimitConfig(max_body_bytes=value)

    config = BodyLimitConfig(max_body_bytes=10)
    assert config.docs_base_url is None
    assert config.request_id is None
    assert config.limit_for_scope is None
    with pytest.raises(FrozenInstanceError):
        config.max_body_bytes = 5  # type: ignore[misc]


def test_non_http_scope_passes_through_unchanged() -> None:
    seen: dict[str, Any] = {}

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen["scope"] = scope
        seen["receive"] = receive
        seen["send"] = send

    async def receive() -> Message:
        raise AssertionError("receive must not be called")

    async def send(message: Message) -> None:
        raise AssertionError("send must not be called")

    scope = {"type": "lifespan"}
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=1))
    asyncio.run(middleware(scope, receive, send))
    assert seen["scope"] is scope
    assert seen["receive"] is receive
    assert seen["send"] is send


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_declared_content_length_over_limit_rejects_before_receive_or_app(method: str) -> None:
    sent: list[Message] = []
    receive = ReceiveScript([{"type": "http.request", "body": b"x" * 20, "more_body": False}])

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    scope = _scope(
        method,
        headers=[(b"content-length", b"11"), (b"expect", b"100-continue")],
    )
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=10))
    asyncio.run(middleware(scope, receive, SendRecorder(sent)))

    assert receive.calls == []
    error = _assert_error(sent, _BODY_TOO_LARGE)
    assert UUID(error["request_id"]).version == 4


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"abc")],
        [(b"content-length", b"-1")],
        [(b"content-length", b"")],
        [(b"content-length", b"  ")],
        [(b"content-length", b"+5")],
        [(b"content-length", b"1 0")],
        [(b"content-length", b"\xff")],
        [(b"content-length", b"5"), (b"content-length", b"6")],
        [
            (b"Content-Length", b"5"),
            (b"content-length", b"5"),
            (b"content-length", b"6"),
        ],
    ],
)
def test_invalid_content_length_headers_return_400_envelope(
    headers: list[Header],
) -> None:
    sent = _run_error_request(BodyLimitConfig(max_body_bytes=10), headers=headers)
    _assert_error(sent, _INVALID_CONTENT_LENGTH)


def test_oversized_digit_content_length_returns_400_envelope() -> None:
    sent = _run_error_request(
        BodyLimitConfig(max_body_bytes=10),
        headers=[(b"content-length", b"9" * 5000)],
    )
    _assert_error(sent, _INVALID_CONTENT_LENGTH)


def test_repeated_identical_content_length_with_ows_is_accepted() -> None:
    messages = [{"type": "http.request", "body": b"12345", "more_body": False}]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    headers = [(b"Content-Length", b" \t5\t "), (b"content-length", b"5")]
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=5))
    asyncio.run(middleware(_scope(headers=headers), receive, SendRecorder(sent)))

    assert received == [
        {"type": "http.request", "body": b"12345", "more_body": False}
    ]
    assert sent == response


@pytest.mark.parametrize(
    ("raw_request_id", "expected_request_id"),
    [
        (
            "11111111-2222-4333-8444-555555555555",
            "11111111-2222-4333-8444-555555555555",
        ),
        (
            "AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE",
            str(UUID("AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE")),
        ),
        (
            " \tAAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE\t ",
            "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
        ),
    ],
)
def test_inbound_valid_uuid_request_id_is_accepted_and_echoed(
    raw_request_id: str, expected_request_id: str
) -> None:
    headers = [
        (b"content-length", b"11"),
        (b"X-Request-ID", raw_request_id.encode("ascii")),
    ]
    sent = _run_error_request(BodyLimitConfig(max_body_bytes=10), headers=headers)
    error = _assert_error(sent, _BODY_TOO_LARGE)
    assert error["request_id"] == expected_request_id


@pytest.mark.parametrize("raw_request_id", ["spoofed", "", "not-a-uuid", "1234"])
def test_invalid_inbound_request_id_generates_uuid4(raw_request_id: str) -> None:
    headers = [
        (b"content-length", b"11"),
        (b"x-request-id", raw_request_id.encode("ascii")),
    ]
    sent = _run_error_request(BodyLimitConfig(max_body_bytes=10), headers=headers)
    error = _assert_error(sent, _BODY_TOO_LARGE)
    generated = UUID(error["request_id"])
    assert str(generated) == error["request_id"]
    assert generated.version == 4
    assert error["request_id"] != raw_request_id


@pytest.mark.parametrize(
    "raw_request_id",
    [
        "{11111111-2222-4333-8444-555555555555}",
        "11111111222243338444555555555555",
        "urn:uuid:11111111-2222-4333-8444-555555555555",
    ],
)
def test_non_canonical_inbound_request_id_forms_generate_uuid4(
    raw_request_id: str,
) -> None:
    headers = [
        (b"content-length", b"11"),
        (b"x-request-id", raw_request_id.encode("ascii")),
    ]
    sent = _run_error_request(BodyLimitConfig(max_body_bytes=10), headers=headers)
    error = _assert_error(sent, _BODY_TOO_LARGE)
    generated = UUID(error["request_id"])
    assert str(generated) == error["request_id"]
    assert generated.version == 4
    assert error["request_id"] != raw_request_id


def test_missing_inbound_request_id_generates_uuid4() -> None:
    sent = _run_error_request(
        BodyLimitConfig(max_body_bytes=10),
        headers=[(b"content-length", b"11")],
    )
    error = _assert_error(sent, _BODY_TOO_LARGE)
    assert UUID(error["request_id"]).version == 4


def test_request_id_callback_takes_precedence_over_inbound_header() -> None:
    callback_calls: list[bool] = []

    def make_request_id() -> str:
        callback_calls.append(True)
        return "callback-request-id"

    config = BodyLimitConfig(max_body_bytes=10, request_id=make_request_id)
    headers = [
        (b"content-length", b"11"),
        (b"x-request-id", b"11111111-2222-4333-8444-555555555555"),
    ]
    sent = _run_error_request(config, headers=headers)
    error = _assert_error(sent, _BODY_TOO_LARGE)
    assert error["request_id"] == "callback-request-id"
    assert callback_calls == [True]


def test_docs_url_included_for_413_and_400_when_base_url_configured() -> None:
    config = BodyLimitConfig(
        max_body_bytes=10,
        docs_base_url="https://docs.example/base/",
    )
    sent_413 = _run_error_request(config, headers=[(b"content-length", b"11")])
    _assert_error(
        sent_413,
        ErrorExpectation(
            413,
            PAYLOAD_TOO_LARGE,
            "Request body too large",
            docs_url="https://docs.example/base/errors/PAYLOAD_TOO_LARGE",
        ),
    )

    sent_400 = _run_error_request(config, headers=[(b"content-length", b"bad")])
    _assert_error(
        sent_400,
        ErrorExpectation(
            400,
            VALIDATION_ERROR,
            "Invalid Content-Length header",
            docs_url="https://docs.example/base/errors/VALIDATION_ERROR",
        ),
    )


@pytest.mark.parametrize("docs_base_url", [None, ""])
def test_docs_url_omitted_when_base_url_not_configured(
    docs_base_url: str | None,
) -> None:
    config = BodyLimitConfig(max_body_bytes=10, docs_base_url=docs_base_url)
    sent = _run_error_request(config, headers=[(b"content-length", b"11")])
    _assert_error(sent, _BODY_TOO_LARGE)
