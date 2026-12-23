"""Replay, chunking, disconnect, streaming, and limit-resolution body-limit tests."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from test_body_limit import (
    _BODY_TOO_LARGE,
    Header,
    Message,
    ReceiveScript,
    SendRecorder,
    _assert_error,
    _make_draining_app,
    _ok_response,
    _scope,
    _streaming_response,
)

import apierror_py.body_limit as body_limit_module
from apierror_py import BodyLimitConfig, BodyLimitMiddleware


@pytest.mark.parametrize(
    ("declared_length", "body", "limit"),
    [(b"3", b"abc", 4), (b"4", b"abcd", 4)],
)
def test_declared_content_length_at_or_under_limit_replays_single_chunk(
    declared_length: bytes, body: bytes, limit: int
) -> None:
    messages = [{"type": "http.request", "body": body, "more_body": False}]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    scope = _scope(headers=[(b"content-length", declared_length)])
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=limit))
    asyncio.run(middleware(scope, receive, SendRecorder(sent)))

    assert received == messages
    assert sent == response


@pytest.mark.parametrize(
    ("chunks", "limit"),
    [([b"ab", b"c"], 4), ([b"ab", b"cde"], 5)],
)
def test_multi_chunk_body_at_or_under_limit_replays_coalesced_message(
    chunks: list[bytes], limit: int
) -> None:
    messages = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    scope = _scope(headers=[(b"transfer-encoding", b"chunked")])
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=limit))
    asyncio.run(middleware(scope, receive, SendRecorder(sent)))

    assert received == [
        {"type": "http.request", "body": b"".join(chunks), "more_body": False}
    ]
    assert sent == response


def test_many_one_byte_chunks_coalesce_to_single_replay_message() -> None:
    chunks = [bytes([index % 256]) for index in range(2048)]
    messages = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=len(chunks)))
    asyncio.run(
        middleware(
            _scope(headers=[(b"transfer-encoding", b"chunked")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert received == [
        {"type": "http.request", "body": b"".join(chunks), "more_body": False}
    ]
    assert sent == response


@pytest.mark.parametrize(
    "chunk",
    [b"", b"x"],
    ids=["empty-frames", "one-byte-frames"],
)
def test_body_message_bound_exceeded_returns_413_without_downstream(
    monkeypatch: pytest.MonkeyPatch, chunk: bytes
) -> None:
    monkeypatch.setattr(body_limit_module, "_MAX_BODY_MESSAGES", 3)
    messages = [
        {"type": "http.request", "body": chunk, "more_body": True}
        for _ in range(5)
    ]
    receive = ReceiveScript(messages)
    sent: list[Message] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=10))
    asyncio.run(
        middleware(
            _scope(headers=[(b"transfer-encoding", b"chunked")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert len(receive.calls) == 4
    _assert_error(sent, _BODY_TOO_LARGE)


def test_body_at_message_bound_is_replayed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(body_limit_module, "_MAX_BODY_MESSAGES", 3)
    messages = [
        {"type": "http.request", "body": b"a", "more_body": True},
        {"type": "http.request", "body": b"b", "more_body": True},
        {"type": "http.request", "body": b"", "more_body": False},
    ]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=2))
    asyncio.run(
        middleware(
            _scope(headers=[(b"transfer-encoding", b"chunked")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert received == [
        {"type": "http.request", "body": b"ab", "more_body": False}
    ]
    assert sent == response


def test_post_without_framing_headers_replays_body_under_limit() -> None:
    messages = [
        {"type": "http.request", "body": b"ab", "more_body": True},
        {"type": "http.request", "body": b"c", "more_body": False},
    ]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=3))
    asyncio.run(middleware(_scope(), receive, SendRecorder(sent)))

    assert received == [
        {"type": "http.request", "body": b"abc", "more_body": False}
    ]
    assert sent == response


@pytest.mark.parametrize(
    "headers",
    [[(b"transfer-encoding", b"chunked")], []],
)
def test_streamed_body_over_limit_rejects_as_soon_as_exceeded(headers: list[Header]) -> None:
    messages = [
        {"type": "http.request", "body": b"abc", "more_body": True},
        {"type": "http.request", "body": b"def", "more_body": True},
        {"type": "http.request", "body": b"ghi", "more_body": False},
    ]
    receive = ReceiveScript(messages)
    sent: list[Message] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=5))
    asyncio.run(middleware(_scope(headers=headers), receive, SendRecorder(sent)))

    assert len(receive.calls) == 2
    _assert_error(sent, _BODY_TOO_LARGE)


def test_actual_body_over_limit_rejected_even_when_declared_length_is_small() -> None:
    receive = ReceiveScript([{"type": "http.request", "body": b"abcdef", "more_body": False}])
    sent: list[Message] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    scope = _scope(headers=[(b"content-length", b"3")])
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=5))
    asyncio.run(middleware(scope, receive, SendRecorder(sent)))

    assert len(receive.calls) == 1
    _assert_error(sent, _BODY_TOO_LARGE)


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "TRACE"])
@pytest.mark.parametrize("headers", [[], [(b"content-length", b"0")]])
def test_bodyless_safe_methods_do_not_buffer_or_call_receive(
    method: str, headers: list[Header]
) -> None:
    receive = ReceiveScript([{"type": "http.disconnect"}])
    sent: list[Message] = []
    seen_scopes: list[dict[str, Any]] = []
    response = _streaming_response()

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen_scopes.append(scope)
        for output in response:
            await send(output)

    scope = _scope(method, headers=headers)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=1))
    asyncio.run(middleware(scope, receive, SendRecorder(sent)))

    assert receive.calls == []
    assert seen_scopes == [scope]
    assert seen_scopes[0] is scope
    assert sent == response


@pytest.mark.parametrize(
    ("headers", "messages"),
    [
        (
            [(b"content-length", b"4")],
            [{"type": "http.request", "body": b"abcd", "more_body": False}],
        ),
        (
            [(b"transfer-encoding", b"chunked")],
            [
                {"type": "http.request", "body": b"ab", "more_body": True},
                {"type": "http.request", "body": b"cd", "more_body": False},
            ],
        ),
    ],
)
def test_safe_method_with_body_framing_is_buffered_and_replayed(
    headers: list[Header], messages: list[Message]
) -> None:
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()
    app = _make_draining_app(received, response)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=4))
    asyncio.run(middleware(_scope("GET", headers=headers), receive, SendRecorder(sent)))

    assert received == [
        {
            "type": "http.request",
            "body": b"".join(message["body"] for message in messages),
            "more_body": False,
        }
    ]
    assert sent == response


@pytest.mark.parametrize(
    "messages",
    [
        [{"type": "http.disconnect"}],
        [
            {"type": "http.request", "body": b"abc", "more_body": True},
            {"type": "http.disconnect"},
        ],
    ],
)
def test_disconnect_before_body_complete_returns_silently(messages: list[Message]) -> None:
    receive = ReceiveScript(messages)
    sent: list[Message] = []
    app_calls: list[dict[str, Any]] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        app_calls.append(scope)

    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=10))
    result = asyncio.run(
        middleware(
            _scope(headers=[(b"transfer-encoding", b"chunked")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert result is None
    assert app_calls == []
    assert sent == []
    assert receive.calls == messages


def test_streaming_multi_chunk_response_passes_through_unchanged() -> None:
    messages = [{"type": "http.request", "body": b"hello", "more_body": False}]
    receive = ReceiveScript(messages)
    received: list[Message] = []
    sent: list[Message] = []
    response = _streaming_response()
    app = _make_draining_app(received, response)
    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=5))
    asyncio.run(
        middleware(
            _scope(headers=[(b"content-length", b"5")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert received == messages
    assert sent == response


def test_receive_delegates_to_original_after_buffered_body_is_replayed() -> None:
    body_message = {"type": "http.request", "body": b"hi", "more_body": False}
    disconnect_message = {"type": "http.disconnect"}
    receive = ReceiveScript([body_message, disconnect_message])
    seen: list[Message] = []
    sent: list[Message] = []
    response = _ok_response()

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        seen.append(await receive())
        seen.append(await receive())
        for output in response:
            await send(output)

    middleware = BodyLimitMiddleware(app, BodyLimitConfig(max_body_bytes=10))
    asyncio.run(
        middleware(
            _scope(headers=[(b"content-length", b"2")]),
            receive,
            SendRecorder(sent),
        )
    )

    assert seen == [
        {"type": "http.request", "body": b"hi", "more_body": False},
        disconnect_message,
    ]
    assert receive.calls == [body_message, disconnect_message]
    assert sent == response


def test_limit_for_scope_overrides_limit_per_route() -> None:
    seen_scopes: list[dict[str, Any]] = []

    def resolver(scope: dict[str, Any]) -> int:
        seen_scopes.append(scope)
        return 8 if scope["path"] == "/upload" else 4

    config = BodyLimitConfig(max_body_bytes=4, limit_for_scope=resolver)
    messages = [{"type": "http.request", "body": b"12345678", "more_body": False}]
    receive_large = ReceiveScript(messages)
    received_large: list[Message] = []
    sent_large: list[Message] = []
    response = _ok_response()
    app_large = _make_draining_app(received_large, response)
    scope_large = _scope(
        "POST",
        "/upload",
        [(b"content-length", b"8")],
    )
    asyncio.run(
        BodyLimitMiddleware(app_large, config)(
            scope_large, receive_large, SendRecorder(sent_large)
        )
    )
    assert received_large == messages
    assert sent_large == response

    calls: list[dict[str, Any]] = []

    async def app_small(scope: dict[str, Any], receive: Any, send: Any) -> None:
        calls.append(scope)

    receive_small = ReceiveScript([{"type": "http.request", "body": b"12345", "more_body": False}])
    sent_small: list[Message] = []
    scope_small = _scope(
        "POST",
        "/other",
        [(b"content-length", b"5")],
    )
    asyncio.run(
        BodyLimitMiddleware(app_small, config)(
            scope_small, receive_small, SendRecorder(sent_small)
        )
    )
    assert calls == []
    assert receive_small.calls == []
    _assert_error(sent_small, _BODY_TOO_LARGE)
    assert seen_scopes == [scope_large, scope_small]
    assert seen_scopes[0] is scope_large
    assert seen_scopes[1] is scope_small


@pytest.mark.parametrize("resolved", [0, -1])
def test_limit_for_scope_non_positive_fails_closed_with_413(resolved: int) -> None:
    receive = ReceiveScript([{"type": "http.request", "body": b"", "more_body": False}])
    sent: list[Message] = []

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError("downstream app must not be called")

    config = BodyLimitConfig(
        max_body_bytes=10,
        limit_for_scope=lambda scope: resolved,
    )
    middleware = BodyLimitMiddleware(app, config)
    asyncio.run(middleware(_scope(), receive, SendRecorder(sent)))

    assert receive.calls == []
    _assert_error(sent, _BODY_TOO_LARGE)
