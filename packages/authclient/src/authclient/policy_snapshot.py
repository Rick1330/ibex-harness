"""AuthService.IssuePolicySnapshot wire codec and dial client (GAP-009).

The operator gateway asks AuthService for a short-lived ``policy-snapshot.v1``
envelope bound to the caller's verified bearer token. Issuance forwards the
caller's bearer as gRPC metadata (never logged) and returns the signed envelope;
verification against the AuthService policy-signing key set stays with the
caller. Errors are split into denied (AuthService refused the caller binding)
and unavailable (transport, deadline, malformed response), both fail closed.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Protocol, cast

import grpc

from authclient.channel import open_auth_channel
from authclient.codec import (
    _WIRE_LEN,
    MAX_KEY_ID_BYTES,
    AuthCodecError,
    _decode_utf8,
    _decode_varint,
    _read_bytes,
    _skip_unknown,
    _tag,
    encode_varint,
)

logger = logging.getLogger(__name__)

MAX_POLICY_SNAPSHOT_PAYLOAD_BYTES = 16 * 1024
MAX_POLICY_SNAPSHOT_SIGNATURE_BYTES = 1024
MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES = 20 * 1024
MAX_POLICY_SNAPSHOT_AGENT_ID_BYTES = 128
_MAX_ALGORITHM_BYTES = 32

_ISSUE_POLICY_SNAPSHOT_METHOD = "/ibex.auth.v1.AuthService/IssuePolicySnapshot"
_DENIED_GRPC_CODES = frozenset(
    {
        grpc.StatusCode.UNAUTHENTICATED,
        grpc.StatusCode.PERMISSION_DENIED,
        grpc.StatusCode.INVALID_ARGUMENT,
    }
)


class PolicySnapshotError(Exception):
    """Base failure for policy snapshot issuance; every subclass fails closed."""


class PolicySnapshotDeniedError(PolicySnapshotError):
    """AuthService refused to mint a snapshot for this caller binding."""


class PolicySnapshotUnavailableError(PolicySnapshotError):
    """Issuance could not complete (transport, deadline, malformed response)."""


@dataclass(frozen=True, slots=True)
class PolicySnapshotEnvelopeWire:
    """Decoded ``PolicySnapshotEnvelope`` fields (never logged)."""

    algorithm: str
    key_id: str
    payload: bytes
    signature: bytes


def encode_issue_policy_snapshot_request(agent_id: str) -> bytes:
    """Encode IssuePolicySnapshotRequest (agent_id=1; omitted when empty)."""
    if not agent_id:
        return b""
    data = agent_id.encode("utf-8")
    if len(data) > MAX_POLICY_SNAPSHOT_AGENT_ID_BYTES:
        raise AuthCodecError("agent_id exceeds codec limit")
    return _tag(1, _WIRE_LEN) + encode_varint(len(data)) + data


def decode_issue_policy_snapshot_response(payload: bytes) -> PolicySnapshotEnvelopeWire:
    """Decode IssuePolicySnapshotResponse (envelope=1)."""
    if len(payload) > MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES:
        raise AuthCodecError("policy snapshot response too large")
    state = _ResponseDecodeState()
    _walk(payload, lambda buf, idx: _decode_response_field(buf, idx, state))
    if state.envelope is None:
        raise AuthCodecError("policy snapshot response missing envelope")
    return state.envelope


@dataclass(slots=True)
class _ResponseDecodeState:
    envelope: PolicySnapshotEnvelopeWire | None = None


def _walk(payload: bytes, decode_one) -> None:
    idx = 0
    while idx < len(payload):
        idx = decode_one(payload, idx)


def _decode_response_field(
    buf: bytes, idx: int, state: _ResponseDecodeState
) -> int:
    key, idx = _decode_varint(buf, idx)
    field, wire = key >> 3, key & 0x07
    if wire != _WIRE_LEN:
        return _skip_unknown(buf, idx, wire)
    raw, idx = _read_bytes(buf, idx, max_len=MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES)
    if field == 1:
        state.envelope = _decode_envelope(raw)
    return idx


def _decode_envelope(raw: bytes) -> PolicySnapshotEnvelopeWire:
    if len(raw) > MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES:
        raise AuthCodecError("policy snapshot envelope too large")
    state = _EnvelopeDecodeState()
    _walk(raw, lambda buf, idx: _decode_envelope_field(buf, idx, state))
    return PolicySnapshotEnvelopeWire(
        algorithm=state.algorithm,
        key_id=state.key_id,
        payload=state.payload,
        signature=state.signature,
    )


@dataclass(slots=True)
class _EnvelopeDecodeState:
    algorithm: str = ""
    key_id: str = ""
    payload: bytes = b""
    signature: bytes = b""


def _decode_envelope_field(buf: bytes, idx: int, state: _EnvelopeDecodeState) -> int:
    key, idx = _decode_varint(buf, idx)
    field, wire = key >> 3, key & 0x07
    if wire != _WIRE_LEN:
        return _skip_unknown(buf, idx, wire)
    if field == 1:
        raw, idx = _read_bytes(buf, idx, max_len=_MAX_ALGORITHM_BYTES)
        state.algorithm = _decode_utf8(raw)
    elif field == 2:
        raw, idx = _read_bytes(buf, idx, max_len=MAX_KEY_ID_BYTES)
        state.key_id = _decode_utf8(raw)
    elif field == 3:
        raw, idx = _read_bytes(buf, idx, max_len=MAX_POLICY_SNAPSHOT_PAYLOAD_BYTES)
        state.payload = raw
    elif field == 4:
        raw, idx = _read_bytes(buf, idx, max_len=MAX_POLICY_SNAPSHOT_SIGNATURE_BYTES)
        state.signature = raw
    else:
        _, idx = _read_bytes(buf, idx, max_len=MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES)
    return idx


def _envelope_complete(envelope: PolicySnapshotEnvelopeWire) -> bool:
    return bool(
        envelope.algorithm
        and envelope.key_id
        and envelope.payload
        and envelope.signature
    )


class PolicySnapshotFetcher(ABC):
    """Mints a signed snapshot for the authenticated caller. Never logs tokens."""

    @abstractmethod
    async def issue(self, bearer: str, agent_id: str) -> PolicySnapshotEnvelopeWire:
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    async def aclose(self) -> None:
        raise NotImplementedError  # pragma: no cover


class _UnaryStub(Protocol):
    def __call__(
        self,
        request: str,
        *,
        timeout: float,
        metadata: tuple[tuple[str, str], ...],
    ) -> Awaitable[object]: ...


class GRPCPolicySnapshotFetcher(PolicySnapshotFetcher):
    """IssuePolicySnapshot client: TLS when a CA file is set, else trust-gated dial.

    The gRPC channel opens on the serving event loop (the app lifespan calls
    :meth:`prepare`; a direct first call is a fallback), so importing
    ``app.main`` never binds a channel to a different loop and the serving loop
    does not do the CA read/SSL setup inside a request.
    """

    def __init__(self, target: str, timeout_seconds: float, ca_file: str | None = None) -> None:
        self._target = target
        self._timeout = timeout_seconds if timeout_seconds > 0 else 0.05
        self._ca_file = ca_file
        self._channel: grpc.aio.Channel | None = None
        self._stub: _UnaryStub | None = None

    def prepare(self) -> None:
        """Open the channel during startup on the serving loop."""
        self._ensure_stub()

    async def issue(self, bearer: str, agent_id: str) -> PolicySnapshotEnvelopeWire:
        _require_bearer(bearer)
        _validate_agent_id(agent_id)
        payload = await self._call(self._open_stub(), agent_id, bearer)
        return _decode_fetched_envelope(payload)

    def _open_stub(self) -> _UnaryStub:
        try:
            return self._ensure_stub()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            logger.warning(
                "policy snapshot grpc unavailable error_class=%s", type(exc).__name__
            )
            raise PolicySnapshotUnavailableError() from None

    def _ensure_stub(self) -> _UnaryStub:
        if self._stub is None:
            channel = open_auth_channel(self._target, self._ca_file)
            self._channel = channel
            self._stub = cast(
                _UnaryStub,
                channel.unary_unary(
                    _ISSUE_POLICY_SNAPSHOT_METHOD,
                    request_serializer=encode_issue_policy_snapshot_request,
                    response_deserializer=None,
                ),
            )
        return self._stub

    async def _call(self, stub: _UnaryStub, agent_id: str, bearer: str) -> object:
        metadata = (("authorization", f"Bearer {bearer}"),)
        try:
            return await stub(agent_id, timeout=self._timeout, metadata=metadata)
        except grpc.aio.AioRpcError as exc:
            raise _map_rpc_error(exc) from None
        except OSError as exc:
            logger.warning(
                "policy snapshot grpc unavailable error_class=%s", type(exc).__name__
            )
            raise PolicySnapshotUnavailableError() from None

    async def aclose(self) -> None:
        channel = self._channel
        self._channel = None
        self._stub = None
        if channel is not None:
            await channel.close()


def _require_bearer(bearer: str) -> None:
    if not bearer or not bearer.strip():
        raise PolicySnapshotDeniedError("missing bearer token")


def _validate_agent_id(agent_id: str) -> None:
    try:
        encoded = agent_id.encode("utf-8")
    except (AttributeError, UnicodeEncodeError) as exc:
        raise PolicySnapshotDeniedError("invalid policy snapshot request") from exc
    if len(encoded) > MAX_POLICY_SNAPSHOT_AGENT_ID_BYTES:
        raise PolicySnapshotDeniedError("invalid policy snapshot request")


def _decode_fetched_envelope(payload: object) -> PolicySnapshotEnvelopeWire:
    if not isinstance(payload, (bytes, bytearray)):
        raise PolicySnapshotUnavailableError()
    try:
        envelope = decode_issue_policy_snapshot_response(bytes(payload))
    except AuthCodecError as exc:
        raise PolicySnapshotUnavailableError(str(exc)) from exc
    if not _envelope_complete(envelope):
        raise PolicySnapshotUnavailableError()
    return envelope


def _map_rpc_error(
    exc: grpc.aio.AioRpcError,
) -> PolicySnapshotDeniedError | PolicySnapshotUnavailableError:
    code = exc.code()
    if code in _DENIED_GRPC_CODES:
        return PolicySnapshotDeniedError()
    code_name = code.name if code is not None else "unknown"
    logger.warning("policy snapshot grpc fail-closed code=%s", code_name)
    return PolicySnapshotUnavailableError()


__all__ = [
    "MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES",
    "MAX_POLICY_SNAPSHOT_PAYLOAD_BYTES",
    "GRPCPolicySnapshotFetcher",
    "PolicySnapshotDeniedError",
    "PolicySnapshotEnvelopeWire",
    "PolicySnapshotError",
    "PolicySnapshotFetcher",
    "PolicySnapshotUnavailableError",
    "decode_issue_policy_snapshot_response",
    "encode_issue_policy_snapshot_request",
]
