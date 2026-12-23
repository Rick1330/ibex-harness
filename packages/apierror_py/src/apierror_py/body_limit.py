"""Pure-ASGI request body size limiter shared by IBEX Python services."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any
from uuid import uuid4

from apierror_py.codes import PAYLOAD_TOO_LARGE, VALIDATION_ERROR
from apierror_py.envelope import EnvelopeOpts, build_envelope

Scope = dict[str, Any]
Message = dict[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]
Header = tuple[bytes, bytes]
Headers = Sequence[Header]

_CONTENT_LENGTH = b"content-length"
_TRANSFER_ENCODING = b"transfer-encoding"
_REQUEST_ID = b"x-request-id"
_OWS = b" \t"
_BODYLESS_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
_CANONICAL_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
# Bound ASGI body-frame count so empty or one-byte frames cannot spin forever.
_MAX_BODY_MESSAGES = 16_384


@dataclass(frozen=True, slots=True)
class BodyLimitConfig:
    """Request body cap and error-envelope configuration."""

    max_body_bytes: int
    docs_base_url: str | None = None
    request_id: Callable[[], str] | None = None
    limit_for_scope: Callable[[Any], int] | None = None

    def __post_init__(self) -> None:
        if self.max_body_bytes < 1:
            raise ValueError("max_body_bytes must be >= 1")


@dataclass(frozen=True, slots=True)
class _ErrorSpec:
    status: int
    code: str
    message: str


_INVALID_CONTENT_LENGTH = _ErrorSpec(
    status=400,
    code=VALIDATION_ERROR,
    message="Invalid Content-Length header",
)
_BODY_TOO_LARGE = _ErrorSpec(
    status=413,
    code=PAYLOAD_TOO_LARGE,
    message="Request body too large",
)


class _BodyOutcome(Enum):
    COMPLETE = "complete"
    DISCONNECTED = "disconnected"
    TOO_LARGE = "too_large"


class _InvalidContentLengthError(ValueError):
    """Raised internally when raw Content-Length headers are malformed."""


def _scope_headers(scope: Scope) -> list[Header]:
    return list(scope.get("headers") or ())


def _header_values(headers: Headers, name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def _decimal_length(raw: bytes) -> int:
    token = raw.strip(_OWS)
    if not token or not token.isdigit():
        raise _InvalidContentLengthError
    try:
        return int(token)
    except ValueError as exc:
        raise _InvalidContentLengthError from exc


def _content_length(headers: Headers) -> int | None:
    raw_values = _header_values(headers, _CONTENT_LENGTH)
    if not raw_values:
        return None
    lengths = [_decimal_length(raw) for raw in raw_values]
    first = lengths[0]
    if any(length != first for length in lengths[1:]):
        raise _InvalidContentLengthError
    return first


def _has_transfer_encoding(headers: Headers) -> bool:
    return bool(_header_values(headers, _TRANSFER_ENCODING))


def _inspect_request(
    headers: Headers, limit: int
) -> tuple[_ErrorSpec | None, int | None]:
    if limit < 1:
        return _BODY_TOO_LARGE, None
    try:
        content_length = _content_length(headers)
    except _InvalidContentLengthError:
        return _INVALID_CONTENT_LENGTH, None
    if content_length is not None and content_length > limit:
        return _BODY_TOO_LARGE, content_length
    return None, content_length


def _needs_body_buffer(
    scope: Scope, headers: Headers, content_length: int | None
) -> bool:
    method = str(scope.get("method", "")).upper()
    if method not in _BODYLESS_METHODS:
        return True
    if _has_transfer_encoding(headers):
        return True
    return content_length is not None and content_length > 0


def _inbound_request_id(headers: Headers) -> str | None:
    values = _header_values(headers, _REQUEST_ID)
    if len(values) != 1:
        return None
    try:
        raw = values[0].strip(_OWS).decode("ascii")
    except UnicodeDecodeError:
        return None
    if _CANONICAL_UUID_RE.fullmatch(raw) is None:
        return None
    return raw.lower()


def _resolve_request_id(config: BodyLimitConfig, headers: Headers) -> str:
    if config.request_id is not None:
        return config.request_id()
    inbound = _inbound_request_id(headers)
    return inbound if inbound is not None else str(uuid4())


def _docs_url(config: BodyLimitConfig, code: str) -> str | None:
    if not config.docs_base_url:
        return None
    return f"{config.docs_base_url.rstrip('/')}/errors/{code}"


def _error_body(
    config: BodyLimitConfig, headers: Headers, spec: _ErrorSpec
) -> tuple[bytes, str]:
    request_id = _resolve_request_id(config, headers)
    payload = build_envelope(
        code=spec.code,
        message=spec.message,
        request_id=request_id,
        opts=EnvelopeOpts(docs_url=_docs_url(config, spec.code)),
    )
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return body, request_id


def _response_headers(body: bytes, request_id: str) -> list[Header]:
    return [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"x-request-id", request_id.encode("latin-1")),
    ]


async def _send_error(
    send: Send, config: BodyLimitConfig, headers: Headers, spec: _ErrorSpec
) -> None:
    body, request_id = _error_body(config, headers, spec)
    await send(
        {
            "type": "http.response.start",
            "status": spec.status,
            "headers": _response_headers(body, request_id),
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _read_limited_body(
    receive: Receive, limit: int
) -> tuple[_BodyOutcome, bytes]:
    buffer = bytearray()
    total = 0
    message_count = 0
    while True:
        message = await receive()
        if message.get("type") != "http.request":
            return _BodyOutcome.DISCONNECTED, b""
        message_count += 1
        if message_count > _MAX_BODY_MESSAGES:
            return _BodyOutcome.TOO_LARGE, b""
        chunk = message.get("body", b"")
        if total + len(chunk) > limit:
            return _BodyOutcome.TOO_LARGE, b""
        if chunk:
            buffer.extend(chunk)
            total += len(chunk)
        if not message.get("more_body", False):
            return _BodyOutcome.COMPLETE, bytes(buffer)


def _replay_receive(receive: Receive, body: bytes) -> Receive:
    replayed = False

    async def replay() -> Message:
        nonlocal replayed
        if not replayed:
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


class BodyLimitMiddleware:
    """Bound request bodies before dispatch and emit IBEX error envelopes."""

    def __init__(self, app: ASGIApp, config: BodyLimitConfig) -> None:
        self.app = app
        self.config = config

    def _limit_for(self, scope: Scope) -> int:
        resolver = self.config.limit_for_scope
        if resolver is None:
            return self.config.max_body_bytes
        return resolver(scope)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = _scope_headers(scope)
        limit = self._limit_for(scope)
        error, content_length = _inspect_request(headers, limit)
        if error is not None:
            await _send_error(send, self.config, headers, error)
            return
        if not _needs_body_buffer(scope, headers, content_length):
            await self.app(scope, receive, send)
            return
        outcome, body = await _read_limited_body(receive, limit)
        if outcome is _BodyOutcome.DISCONNECTED:
            return
        if outcome is _BodyOutcome.TOO_LARGE:
            await _send_error(send, self.config, headers, _BODY_TOO_LARGE)
            return
        await self.app(scope, _replay_receive(receive, body), send)
