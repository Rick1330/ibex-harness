"""Unit tests for FastAPI deps and auth helpers."""

from __future__ import annotations

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.auth.client import StaticTokenValidator, ValidateResult, parse_authorization_header
from app.auth.errors import AuthFailedError
from app.deps import (
    get_embedding_client,
    get_feedback_service,
    get_idempotency_ledger,
    get_memory_cache_writer,
    get_read_repository,
    get_redis,
    get_session_factory,
    get_validator,
    get_write_orchestrator,
    require_memory_read,
    require_memory_read_for_org,
    require_memory_write,
    require_token,
)
from app.main import MemoryAppState
from app.permissions import MEMORY_READ, MEMORY_WRITE


def test_parse_authorization_header_valid() -> None:
    assert parse_authorization_header("Bearer abc") == "abc"


def test_parse_authorization_header_missing() -> None:
    with pytest.raises(AuthFailedError):
        parse_authorization_header(None)


def test_get_validator_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_validator(request)
    assert exc.value.status_code == 503


def test_get_write_orchestrator_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_write_orchestrator(request)
    assert exc.value.status_code == 503


def test_get_session_factory_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_session_factory(request)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_require_token_success() -> None:
    org_id = uuid4()
    validator = StaticTokenValidator(
        {"tok": ValidateResult(org_id=org_id, permissions=MEMORY_WRITE)}
    )
    got = await require_token("Bearer tok", validator)
    assert got.org_id == org_id


@pytest.mark.asyncio
async def test_require_token_auth_failed() -> None:
    validator = StaticTokenValidator({})
    with pytest.raises(HTTPException) as exc:
        await require_token("Bearer bad", validator)
    assert exc.value.status_code == 401
    assert exc.value.detail == {"code": "MISSING_TOKEN", "message": "Authentication required"}


@pytest.mark.asyncio
async def test_require_token_missing_header_is_fixed_401() -> None:
    validator = StaticTokenValidator({})
    with pytest.raises(HTTPException) as exc:
        await require_token(None, validator)
    assert exc.value.status_code == 401
    assert exc.value.detail == {"code": "MISSING_TOKEN", "message": "Authentication required"}


@pytest.mark.asyncio
async def test_require_token_rejects_sentinel_auth_exception_text() -> None:
    sentinel = "S14-SENTINEL-AUTH"

    class _SentinelValidator:
        async def validate(self, _token: str) -> ValidateResult:
            raise AuthFailedError(sentinel)

    validator = _SentinelValidator()
    with pytest.raises(HTTPException) as exc:
        await require_token("Bearer tok", validator)  # type: ignore[arg-type]
    assert exc.value.status_code == 401
    assert exc.value.detail == {"code": "MISSING_TOKEN", "message": "Authentication required"}
    assert sentinel not in str(exc.value.detail)


@pytest.mark.asyncio
async def test_require_memory_write_forbidden() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_READ)
    with pytest.raises(HTTPException) as exc:
        require_memory_write(token)
    assert exc.value.status_code == 403


def test_require_memory_read_forbidden() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_WRITE)
    with pytest.raises(HTTPException) as exc:
        require_memory_read(token)
    assert exc.value.status_code == 403


def test_require_memory_read_success() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_READ)
    assert require_memory_read(token) is token


def test_require_memory_read_for_org_absent_header_is_token_org() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_READ)
    assert require_memory_read_for_org(token, None) is token


def test_require_memory_read_for_org_matching_header_passes() -> None:
    org_id = uuid4()
    token = ValidateResult(org_id=org_id, permissions=MEMORY_READ)
    assert require_memory_read_for_org(token, str(org_id)) is token


def test_require_memory_read_for_org_mismatch_is_403() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_READ)
    with pytest.raises(HTTPException) as exc:
        require_memory_read_for_org(token, str(uuid4()))
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "ORG_MISMATCH"


def test_require_memory_read_for_org_malformed_header_is_400() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=MEMORY_READ)
    with pytest.raises(HTTPException) as exc:
        require_memory_read_for_org(token, "not-a-uuid")
    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "INVALID_ORG_HEADER"


def test_get_read_repository_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_read_repository(request)
    assert exc.value.status_code == 503


def test_get_embedding_client_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_embedding_client(request)
    assert exc.value.status_code == 503


def test_get_feedback_service_missing_returns_503() -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        get_feedback_service(request)
    assert exc.value.status_code == 503


def test_get_feedback_service_from_state() -> None:
    state = MemoryAppState()
    sentinel = object()
    state.feedback_service = sentinel  # type: ignore[assignment]
    request = MagicMock()
    request.app.state.memory = state
    assert get_feedback_service(request) is sentinel


def test_get_memory_cache_writer_optional() -> None:
    state = MemoryAppState()
    request = MagicMock()
    request.app.state.memory = state
    assert get_memory_cache_writer(request) is None
    sentinel = object()
    state.cache_writer = sentinel  # type: ignore[assignment]
    assert get_memory_cache_writer(request) is sentinel


def test_get_idempotency_and_redis_from_state() -> None:
    state = MemoryAppState()
    sentinel_ledger = object()
    sentinel_redis = object()
    state.idempotency_ledger = sentinel_ledger  # type: ignore[assignment]
    state.redis = sentinel_redis  # type: ignore[assignment]
    request = MagicMock()
    request.app.state.memory = state
    assert get_idempotency_ledger(request) is sentinel_ledger
    assert get_redis(request) is sentinel_redis


@pytest.mark.asyncio
async def test_static_validator_unavailable() -> None:
    validator = StaticTokenValidator({}, available=False)
    with pytest.raises(HTTPException):
        await require_token("Bearer x", validator)


@pytest.mark.asyncio
async def test_require_token_auth_unavailable() -> None:
    validator = StaticTokenValidator({}, available=False)
    with pytest.raises(HTTPException) as exc:
        await require_token("Bearer tok", validator)
    assert exc.value.status_code == 503
