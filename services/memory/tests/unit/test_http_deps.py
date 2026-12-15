"""Unit tests for FastAPI deps and auth helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.auth.client import StaticTokenValidator, ValidateResult, parse_authorization_header
from app.auth.errors import AuthFailedError
from app.deps import (
    _require_app_settings,
    get_embedding_client,
    get_feedback_service,
    get_hot_cache_reader,
    get_idempotency_ledger,
    get_lineage_repository,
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








@pytest.mark.parametrize(
    ("getter", "expected_message"),
    [
        (get_validator, "Auth not configured"),
        (get_write_orchestrator, "Write path not configured"),
        (get_session_factory, "Database not configured"),
        (get_read_repository, "Read path not configured"),
        (get_embedding_client, "Embedding client not configured"),
        (get_feedback_service, "Feedback path not configured"),
        (get_lineage_repository, "Lineage read path not configured"),
        (get_hot_cache_reader, "Hot cache read path not configured"),
    ],
)
def test_memory_getter_missing_returns_fixed_503(
    getter, expected_message: str
) -> None:
    request = MagicMock()
    request.app.state.memory = MemoryAppState()
    with pytest.raises(HTTPException) as exc:
        getter(request)
    assert exc.value.status_code == 503
    assert exc.value.detail == {
        "code": "SERVICE_DEGRADED",
        "message": expected_message,
    }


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




def test_get_lineage_repository_from_state() -> None:
    state = MemoryAppState()
    sentinel = object()
    state.lineage_repository = sentinel  # type: ignore[assignment]
    request = MagicMock()
    request.app.state.memory = state
    assert get_lineage_repository(request) is sentinel




def test_get_hot_cache_reader_from_state() -> None:
    state = MemoryAppState()
    sentinel = object()
    state.hot_cache_reader = sentinel  # type: ignore[assignment]
    request = MagicMock()
    request.app.state.memory = state
    assert get_hot_cache_reader(request) is sentinel


def test_require_app_settings_missing_raises_runtime_error() -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    with pytest.raises(RuntimeError, match="application settings are not configured"):
        _require_app_settings(request)  # type: ignore[arg-type]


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
