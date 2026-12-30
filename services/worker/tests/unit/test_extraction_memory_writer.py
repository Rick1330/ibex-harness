"""Unit tests for extraction memory HTTP writer."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from app.credentials.memory_credentials import parse_memory_credentials
from app.extraction.memory_writer import (
    HttpMemoryWriter,
    MemoryCredentialUnavailable,
    MemoryHttpConfig,
    MemoryWriteRequest,
    content_derived_idempotency_digest,
    memory_idempotency_digest,
    memory_idempotency_key,
)
from app.extraction.provider import ExtractionLifecycleConflict, ExtractionTransportError
from app.extraction.schema import ExtractedMemory


def _memory(*, content: str = "User prefers dark mode in the IDE") -> ExtractedMemory:
    return ExtractedMemory.model_validate(
        {
            "content": content,
            "categories": [
                {"label": "preference", "confidence": 0.9},
                {"label": "behavioral", "confidence": 0.6},
            ],
            "confidence": 0.88,
            "valid_from": datetime(2026, 9, 1, tzinfo=UTC),
            "valid_until": datetime(2026, 9, 8, tzinfo=UTC),
        }
    )


def _request(memory: ExtractedMemory | None = None) -> MemoryWriteRequest:
    return _request_for(uuid4(), uuid4(), memory)


def _request_for(
    org_id, agent_id, memory: ExtractedMemory | None = None
) -> MemoryWriteRequest:
    return MemoryWriteRequest(
        org_id=org_id,
        agent_id=agent_id,
        session_id=uuid4(),
        turn_index=3,
        memory=memory or _memory(),
        ordinal=0,
        expected_session_revision=1,
    )


def _writer(handler, *, token: str = "t") -> HttpMemoryWriter:
    return HttpMemoryWriter(
        MemoryHttpConfig(base_url="http://memory.example", token=token),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _lookup(entries: list[tuple]) -> object:
    return parse_memory_credentials(
        json.dumps(
            [
                {"org_id": str(org), "agent_id": str(agent), "token": token}
                for org, agent, token in entries
            ]
        )
    )


def _capture_auth(handler_tokens: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        handler_tokens.append(request.headers.get("authorization", ""))
        return httpx.Response(201, json={"data": {"id": str(uuid4())}})

    return handler


def _scoped_writer(handler, *, legacy: str, entries: list[tuple]) -> HttpMemoryWriter:
    return HttpMemoryWriter(
        MemoryHttpConfig(
            base_url="http://memory.example",
            token=legacy,
            credentials=_lookup(entries),
        ),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_writer_selects_exact_scoped_token() -> None:
    org, agent = uuid4(), uuid4()
    scoped = _pat("s")
    seen: list[str] = []
    writer = _scoped_writer(_capture_auth(seen), legacy="", entries=[(org, agent, scoped)])
    writer.write(_request_for(org, agent))
    assert seen == [f"Bearer {scoped}"]


def test_writer_unmapped_pair_with_nonempty_map_fails_before_http() -> None:
    legacy = _pat("l")
    seen: list[str] = []
    writer = _scoped_writer(
        _capture_auth(seen), legacy=legacy, entries=[(uuid4(), uuid4(), _pat("m"))]
    )
    request = _request_for(uuid4(), uuid4())
    with pytest.raises(MemoryCredentialUnavailable):
        writer.require_credential(request.org_id, request.agent_id)
    with pytest.raises(MemoryCredentialUnavailable):
        writer.write(request)
    assert seen == []


def test_writer_uses_legacy_token_when_credentials_map_is_empty() -> None:
    legacy = _pat("l")
    seen: list[str] = []
    writer = _scoped_writer(_capture_auth(seen), legacy=legacy, entries=[])
    writer.write(_request_for(uuid4(), uuid4()))
    assert seen == [f"Bearer {legacy}"]


def test_writer_missing_credential_without_legacy_fails_before_http() -> None:
    seen: list[str] = []
    writer = _scoped_writer(
        _capture_auth(seen), legacy="", entries=[(uuid4(), uuid4(), _pat("x"))]
    )
    request = _request_for(uuid4(), uuid4())
    with pytest.raises(MemoryCredentialUnavailable):
        writer.write(request)
    assert seen == []


def test_writer_nonempty_map_requires_both_org_and_agent() -> None:
    org, agent, other_agent, other_org = uuid4(), uuid4(), uuid4(), uuid4()
    scoped, legacy = _pat("s"), _pat("l")
    seen: list[str] = []
    writer = _scoped_writer(
        _capture_auth(seen), legacy=legacy, entries=[(org, agent, scoped)]
    )
    with pytest.raises(MemoryCredentialUnavailable):
        writer.write(_request_for(org, other_agent))
    with pytest.raises(MemoryCredentialUnavailable):
        writer.write(_request_for(other_org, agent))
    assert seen == []


def test_writer_posts_labels_and_temporal_fields() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["auth"] = request.headers.get("authorization")
        captured["idem"] = request.headers.get("x-idempotency-key")
        captured["json"] = request.content
        return httpx.Response(201, json={"data": {"id": str(uuid4())}})

    req = MemoryWriteRequest(
        org_id=uuid4(),
        agent_id=uuid4(),
        session_id=uuid4(),
        turn_index=5,
        memory=_memory(),
        ordinal=2,
        expected_session_revision=4,
    )
    writer = _writer(handler, token="mem-token")
    writer.write(req)
    body = json.loads(captured["json"])  # type: ignore[arg-type]
    assert captured["path"] == "/v1/memories"
    assert captured["auth"] == "Bearer mem-token"
    assert captured["idem"] == memory_idempotency_key(req)
    assert "org_id" not in body
    assert body["confidence"] == 0.88
    assert body["labels"][0]["label"] == "preference"
    assert "valid_from" in body
    assert "valid_until" in body
    assert body["expected_session_revision"] == 4


def test_identity_key_stable_when_llm_wording_differs() -> None:
    """Core fix: same turn+ordinal → same key despite different wording."""
    org_id = uuid4()
    session_id = uuid4()
    wording_a = "User prefers dark mode"
    wording_b = "The user likes dark theme"
    old_a = content_derived_idempotency_digest(
        org_id=org_id, session_id=session_id, turn_index=0, content=wording_a
    )
    old_b = content_derived_idempotency_digest(
        org_id=org_id, session_id=session_id, turn_index=0, content=wording_b
    )
    assert old_a != old_b
    slot_a = MemoryWriteRequest(
        org_id=org_id,
        agent_id=uuid4(),
        session_id=session_id,
        turn_index=0,
        memory=_memory(content=wording_a),
        ordinal=0,
        expected_session_revision=1,
    )
    slot_b = MemoryWriteRequest(
        org_id=org_id,
        agent_id=uuid4(),
        session_id=session_id,
        turn_index=0,
        memory=_memory(content=wording_b),
        ordinal=0,
        expected_session_revision=1,
    )
    assert memory_idempotency_digest(slot_a) == memory_idempotency_digest(slot_b)
    assert memory_idempotency_key(slot_a) == memory_idempotency_key(slot_b)


def test_writer_sends_same_key_on_retry_with_different_wording() -> None:
    keys: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["x-idempotency-key"])
        return httpx.Response(201, json={"data": {"id": str(uuid4())}})

    org_id, session_id = uuid4(), uuid4()
    writer = _writer(handler)
    for content in ("First wording of preference xx", "Second wording of preference yy"):
        writer.write(
            MemoryWriteRequest(
                org_id=org_id,
                agent_id=uuid4(),
                session_id=session_id,
                turn_index=7,
                memory=_memory(content=content),
                ordinal=1,
        expected_session_revision=1,
            )
        )
    assert len(keys) == 2
    assert keys[0] == keys[1]


def _409(code: str, **extra: object) -> httpx.Response:
    error: dict[str, object] = {"code": code, "message": code}
    error.update(extra)
    return httpx.Response(409, json={"error": error})


def _legacy_409(code: str, **extra: object) -> httpx.Response:
    detail: dict[str, object] = {"code": code, "message": code}
    detail.update(extra)
    return httpx.Response(409, json={"detail": detail})


def _dual_409(code: str, **extra: object) -> httpx.Response:
    error: dict[str, object] = {"code": code, "message": code}
    error.update(extra)
    return httpx.Response(409, json={"error": error, "detail": dict(error)})


@pytest.mark.parametrize(
    "code",
    ["IDEMPOTENCY_CONFLICT", "DUPLICATE_CONTENT"],
)
def test_writer_treats_definitive_409_as_success(code: str) -> None:
    extra = {"existing_memory_id": str(uuid4())} if code == "DUPLICATE_CONTENT" else {}
    writer = _writer(lambda _r: _409(code, **extra))
    writer.write(_request())


def test_writer_retries_idempotency_in_progress() -> None:
    writer = _writer(lambda _r: _409("IDEMPOTENCY_IN_PROGRESS"))
    request = _request()
    with pytest.raises(ExtractionTransportError, match="IDEMPOTENCY_IN_PROGRESS"):
        writer.write(request)


@pytest.mark.parametrize(
    "code",
    ["IDEMPOTENCY_CONFLICT", "DUPLICATE_CONTENT"],
)
def test_writer_treats_legacy_definitive_409_as_success(code: str) -> None:
    extra = {"existing_memory_id": str(uuid4())} if code == "DUPLICATE_CONTENT" else {}
    writer = _writer(lambda _r: _legacy_409(code, **extra))
    writer.write(_request())


def test_writer_retries_legacy_idempotency_in_progress() -> None:
    writer = _writer(lambda _r: _legacy_409("IDEMPOTENCY_IN_PROGRESS"))
    request = _request()
    with pytest.raises(ExtractionTransportError, match="IDEMPOTENCY_IN_PROGRESS"):
        writer.write(request)


@pytest.mark.parametrize(
    "code",
    ["IDEMPOTENCY_CONFLICT", "DUPLICATE_CONTENT"],
)
def test_writer_treats_dual_shape_definitive_409_as_success(code: str) -> None:
    extra = {"existing_memory_id": str(uuid4())} if code == "DUPLICATE_CONTENT" else {}
    writer = _writer(lambda _r: _dual_409(code, **extra))
    writer.write(_request())


def test_writer_retries_dual_shape_idempotency_in_progress() -> None:
    writer = _writer(lambda _r: _dual_409("IDEMPOTENCY_IN_PROGRESS"))
    request = _request()
    with pytest.raises(ExtractionTransportError, match="IDEMPOTENCY_IN_PROGRESS"):
        writer.write(request)


def test_writer_dual_shape_prefers_canonical_error_code() -> None:
    response = httpx.Response(
        409,
        json={
            "error": {"code": "IDEMPOTENCY_IN_PROGRESS", "message": "in progress"},
            "detail": {"code": "DUPLICATE_CONTENT", "message": "duplicate"},
        },
    )
    writer = _writer(lambda _r: response)
    request = _request()
    with pytest.raises(ExtractionTransportError, match="IDEMPOTENCY_IN_PROGRESS"):
        writer.write(request)


def test_writer_dual_shape_falls_back_when_error_detail_is_malformed() -> None:
    response = httpx.Response(
        409,
        json={
            "error": {"message": "missing code"},
            "detail": {"code": "IDEMPOTENCY_IN_PROGRESS", "message": "in progress"},
        },
    )
    writer = _writer(lambda _r: response)
    request = _request()
    with pytest.raises(ExtractionTransportError, match="IDEMPOTENCY_IN_PROGRESS"):
        writer.write(request)


def test_writer_dual_shape_falls_back_when_error_code_is_not_a_string() -> None:
    response = httpx.Response(
        409,
        json={
            "error": {"code": 123, "message": "bad code type"},
            "detail": {"code": "DUPLICATE_CONTENT", "message": "duplicate"},
        },
    )
    writer = _writer(lambda _r: response)
    writer.write(_request())


@pytest.mark.parametrize(
    ("code", "legacy_response"),
    [
        ("STALE_LIFECYCLE_REVISION", True),
        ("STALE_LIFECYCLE_REVISION", False),
        ("STALE_MEMORY_REVISION", True),
        ("STALE_MEMORY_REVISION", False),
    ],
)
def test_writer_stale_409_shapes_map_to_expected_errors(
    code: str, legacy_response: bool
) -> None:
    build = _legacy_409 if legacy_response else _dual_409
    writer = _writer(lambda _r: build(code))
    request = _request()
    if code == "STALE_LIFECYCLE_REVISION":
        with pytest.raises(ExtractionLifecycleConflict, match="stale session revision"):
            writer.write(request)
    else:
        with pytest.raises(ExtractionTransportError, match="fresh candidates"):
            writer.write(request)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(409, json={"error": {"code": "OTHER", "message": "nope"}}),
        httpx.Response(409, text="not-json"),
    ],
)
def test_writer_unknown_or_unparsed_409_is_hard_failure(response: httpx.Response) -> None:
    writer = _writer(lambda _r: response)
    request = _request()
    with pytest.raises(ValueError, match="409"):
        writer.write(request)


def test_writer_rejects_empty_base_url() -> None:
    config = MemoryHttpConfig(base_url="  ", token="t")
    with pytest.raises(ValueError, match="memory_base_url"):
        HttpMemoryWriter(config)


def test_writer_rejects_empty_token() -> None:
    config = MemoryHttpConfig(base_url="http://memory.example", token="")
    with pytest.raises(ValueError, match="memory_api_token"):
        HttpMemoryWriter(config)


def _status_503(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, text="no")


def _status_400(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(400, text="bad")


def _timeout(_request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


def _connect_error(_request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("down")


@pytest.mark.parametrize(
    ("handler", "exc_type", "match"),
    [
        (_status_503, ExtractionTransportError, None),
        (_status_400, ValueError, "400"),
        (_timeout, ExtractionTransportError, "timeout"),
        (_connect_error, ExtractionTransportError, "transport"),
    ],
)
def test_writer_error_paths(
    handler, exc_type: type[Exception], match: str | None
) -> None:
    writer = _writer(handler)
    request = _request()
    with pytest.raises(exc_type, match=match):
        writer.write(request)


def test_writer_close_owned_client() -> None:
    writer = HttpMemoryWriter(MemoryHttpConfig(base_url="http://memory.example", token="t"))
    writer.close()
    writer.close()


def test_writer_maps_stale_lifecycle_conflict_to_non_retryable_typed_error() -> None:
    writer = _writer(lambda _r: _409("STALE_LIFECYCLE_REVISION"))
    request = _request()
    with pytest.raises(ExtractionLifecycleConflict, match="stale session revision"):
        writer.write(request)


def test_writer_maps_stale_memory_target_to_retryable_transport_error() -> None:
    writer = _writer(lambda _r: _409("STALE_MEMORY_REVISION"))
    request = _request()
    with pytest.raises(ExtractionTransportError, match="fresh candidates"):
        writer.write(request)
