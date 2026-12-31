"""HTTP writer for POST /v1/memories from extraction results.

Idempotency keys are identity-based, not content-based (ADR-0065):

  key_material = f"{org_id}:{session_id}:{turn_index}:{memory_ordinal}"

where memory_ordinal is the 0-based index in TurnExtraction.memories for that
turn in a single provider result. Retries with different LLM wording for the
same ordinal reuse the same X-Idempotency-Key.

Residual limitation (accepted, not solved here): if a retry's LLM call returns
a different NUMBER of memories for the same turn, ordinals can misalign.
Exact/near-dedup in services/memory is defense-in-depth for that residual case.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid5

import httpx

from app.credentials.memory_credentials import MemoryCredentialLookup, ServedScope
from app.extraction.provider import ExtractionLifecycleConflict, ExtractionTransportError
from app.extraction.schema import ExtractedMemory

_RETRYABLE = frozenset({408, 429, 500, 502, 503, 504})
_IDEM_NS = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
# Memory-service 409 codes that mean "already durable for this slot" on retry.
_SUCCESS_409_CODES = frozenset({"IDEMPOTENCY_CONFLICT", "DUPLICATE_CONTENT"})
_CONFLICT_EXCEPTIONS: dict[str | None, tuple[type[Exception], str]] = {
    "IDEMPOTENCY_IN_PROGRESS": (
        ExtractionTransportError,
        "memory service HTTP 409 IDEMPOTENCY_IN_PROGRESS",
    ),
    "STALE_MEMORY_REVISION": (
        ExtractionTransportError,
        "memory target revision changed; retry extraction with fresh candidates",
    ),
    "STALE_LIFECYCLE_REVISION": (
        ExtractionLifecycleConflict,
        "memory service rejected stale session revision",
    ),
}


@dataclass(frozen=True, slots=True)
class MemoryWriteRequest:
    org_id: UUID
    agent_id: UUID
    session_id: UUID
    turn_index: int
    memory: ExtractedMemory
    ordinal: int
    expected_session_revision: int


class MemoryCredentialUnavailable(RuntimeError):
    """No memory credential for the requested (org, agent) under the active mode."""


_MEMORY_CREDENTIAL_UNAVAILABLE = (
    "memory credential unavailable for the requested org and agent"
)


@dataclass(frozen=True, slots=True)
class MemoryHttpConfig:
    base_url: str
    token: str = field(repr=False)
    timeout_seconds: float = 30.0
    credentials: MemoryCredentialLookup | None = field(default=None, repr=False)
    scope: ServedScope | None = field(default=None, repr=False)

    def token_for(self, org_id: UUID, agent_id: UUID) -> str:
        """Exact scoped token; legacy only when the credential map is empty.

        A pair outside the worker's served scope fails with the same generic
        unavailable error as a missing credential, before any HTTP request.
        """
        if not self._scope_allows(org_id, agent_id):
            raise MemoryCredentialUnavailable(_MEMORY_CREDENTIAL_UNAVAILABLE)
        return self._selected_token(org_id, agent_id)

    def _scope_allows(self, org_id: UUID, agent_id: UUID) -> bool:
        scope = self.scope
        if scope is None:
            scope = self._default_scope()
        if scope is None:
            return True
        return scope.allows(org_id, agent_id)

    def _default_scope(self) -> ServedScope | None:
        if not self.credentials:
            return None
        return ServedScope.from_pairs(self.credentials.keys())

    def _selected_token(self, org_id: UUID, agent_id: UUID) -> str:
        if self.credentials is None:
            return self._legacy_token()
        token = self.credentials.resolve(org_id, agent_id)
        if token is not None:
            return token
        if self.credentials:
            raise MemoryCredentialUnavailable(_MEMORY_CREDENTIAL_UNAVAILABLE)
        return self._legacy_token()

    def _legacy_token(self) -> str:
        if self.token.strip():
            return self.token
        raise MemoryCredentialUnavailable(_MEMORY_CREDENTIAL_UNAVAILABLE)


class MemoryWriter(Protocol):
    def write(self, request: MemoryWriteRequest) -> None: ...


def memory_idempotency_digest(request: MemoryWriteRequest) -> str:
    """SHA-256 hex digest for identity-based idempotency (no LLM content)."""
    # Residual: ordinal misaligns if retry returns a different memory COUNT.
    return sha256(
        f"{request.org_id}:{request.session_id}:{request.turn_index}:"
        f"{request.ordinal}".encode()
    ).hexdigest()


def memory_idempotency_key(request: MemoryWriteRequest) -> str:
    """X-Idempotency-Key value for one memory write."""
    return str(uuid5(_IDEM_NS, memory_idempotency_digest(request)))


def content_derived_idempotency_digest(
    *,
    org_id: UUID,
    session_id: UUID,
    turn_index: int,
    content: str,
) -> str:
    """Pre-3.5.B.3 digest (content-keyed) — retained for regression tests only."""
    return sha256(
        f"{org_id}:{session_id}:{turn_index}:{content}".encode()
    ).hexdigest()


class HttpMemoryWriter:
    """POST /v1/memories with labels + temporal fields. Tenant is the bearer token."""

    def __init__(
        self,
        config: MemoryHttpConfig,
        client: httpx.Client | None = None,
    ) -> None:
        if not config.base_url.strip():
            raise ValueError("memory_base_url is required for extraction writes")
        if not config.token.strip() and not config.credentials:
            raise ValueError("memory_api_token or memory_credentials is required")
        self._config = config
        self._client = client or httpx.Client()
        self._owns_client = client is None

    def require_credential(self, org_id: UUID, agent_id: UUID) -> None:
        """Fail before provider work when the pair has no credential."""
        self._config.token_for(org_id, agent_id)

    def write(self, request: MemoryWriteRequest) -> None:
        payload = _memory_payload(request)
        headers = _memory_headers(
            self._config, request, memory_idempotency_key(request)
        )
        response = _post_memory(self._client, self._config, payload, headers)
        _raise_for_memory_status(response)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


def _memory_payload(request: MemoryWriteRequest) -> dict[str, object]:
    memory = request.memory
    payload: dict[str, object] = {
        "agent_id": str(request.agent_id),
        "content": memory.content,
        "confidence": memory.confidence,
        "labels": [
            {"label": item.label, "confidence": item.confidence}
            for item in memory.categories
        ],
        "session_id": str(request.session_id),
        "expected_session_revision": request.expected_session_revision,
    }
    if memory.valid_from is not None:
        payload["valid_from"] = memory.valid_from.isoformat()
    if memory.valid_until is not None:
        payload["valid_until"] = memory.valid_until.isoformat()
    return payload


def _memory_headers(
    config: MemoryHttpConfig,
    request: MemoryWriteRequest,
    idempotency_key: str,
) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.token_for(request.org_id, request.agent_id)}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": idempotency_key,
    }


def _post_memory(
    client: httpx.Client,
    config: MemoryHttpConfig,
    payload: dict[str, object],
    headers: dict[str, str],
) -> httpx.Response:
    try:
        return client.post(
            f"{config.base_url.rstrip('/')}/v1/memories",
            headers=headers,
            json=payload,
            timeout=config.timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        raise ExtractionTransportError("memory service timeout") from exc
    except httpx.TransportError as exc:
        raise ExtractionTransportError("memory service transport error") from exc


def _raise_for_memory_status(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    if response.status_code in _RETRYABLE:
        raise ExtractionTransportError(f"memory service HTTP {response.status_code}")
    if response.status_code == 409:
        _raise_for_memory_conflict(response)
        return
    raise ValueError(f"memory service HTTP {response.status_code}")


def _raise_for_memory_conflict(response: httpx.Response) -> None:
    code = _detail_code(response)
    if code in _SUCCESS_409_CODES:
        return
    exception = _CONFLICT_EXCEPTIONS.get(code)
    if exception is None:
        raise ValueError("memory service HTTP 409")
    error_type, message = exception
    raise error_type(message)


def _detail_code(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    # Rolling-upgrade dual-read: current memory responses nest the code under
    # ``error``; legacy pre-P1-42 responses nested it under ``detail``. Fall
    # back to ``detail`` when ``error`` is not a usable string code.
    for key in ("error", "detail"):
        body = payload.get(key)
        if not isinstance(body, dict):
            continue
        code = body.get("code")
        if isinstance(code, str):
            return code
    return None
