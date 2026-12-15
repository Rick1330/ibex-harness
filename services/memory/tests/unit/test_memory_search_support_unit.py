"""Unit tests for memory search HTTP helpers."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
import respx
from fastapi import HTTPException
from httpx import Response
from sqlalchemy.exc import DBAPIError

from app.auth.client import ValidateResult
from app.clients.embedding import (
    EmbeddingClient,
    EmbeddingClientConfig,
    EmbeddingClientError,
    EmbeddingInvalidResponseError,
)
from app.exceptions import EmbeddingServiceError
from app.read.models import FindSimilarQuery, MemorySearchResult
from app.routers.memory_search_support import (
    SearchMemoriesExecution,
    embed_query_text,
    ensure_search_agent_authorized,
    find_similar_query_from_execution,
    http_error_for_search,
    log_search_database_failure,
    resolve_search_agent_id,
    run_memory_search,
    search_response_from_results,
)
from app.schemas.search import SearchMemoriesRequest


def _result() -> MemorySearchResult:
    now = datetime.now(UTC)
    return MemorySearchResult(
        id=uuid4(),
        org_id=uuid4(),
        agent_id=uuid4(),
        content="content",
        category="factual",
        confidence=0.9,
        status="active",
        similarity=0.95,
        source="vector",
        created_at=now,
        updated_at=now,
    )


def test_search_response_from_results_assigns_rank() -> None:
    item = _result()
    response = search_response_from_results([item])
    assert response.data.results[0].rank == 1
    assert response.data.results[0].similarity == pytest.approx(0.95)
    assert response.data.results[0].source == "vector"


def test_http_error_for_search_embedding() -> None:
    exc = http_error_for_search(EmbeddingServiceError("down"))
    assert exc.status_code == 503
    assert exc.detail["code"] == "EMBEDDING_FAILED"


@pytest.mark.parametrize(
    ("reason", "status_code", "expected"),
    [
        ("validation_error", 400, "embedder validation error (400)"),
        ("auth_rejected", 401, "embedder auth rejected (401)"),
        ("rate_limited", 429, "embedder rate limited (429)"),
        (
            "gateway_unavailable",
            503,
            "embedder gateway/service unavailable (503)",
        ),
        ("unexpected_status", 418, "embedder unexpected status 418"),
        ("timeout", None, "embedder /v1/embed timed out"),
        ("connection_error", None, "embedder /v1/embed connection error"),
        ("other", None, "Embedding service unavailable"),
    ],
)
def test_http_error_for_search_preserves_fixed_embedding_reasons(
    reason: str, status_code: int | None, expected: str
) -> None:
    exc = http_error_for_search(
        EmbeddingServiceError(
            "raw upstream sentinel",
            reason=reason,
            status_code=status_code,
        )
    )
    assert exc.status_code == 503
    assert exc.detail == {"code": "EMBEDDING_FAILED", "message": expected}
    assert "raw upstream sentinel" not in str(exc.detail)


def test_http_error_for_search_status_metadata_is_runtime_checked() -> None:
    sentinel = "S14-SENTINEL-STATUS"
    exc = http_error_for_search(
        EmbeddingServiceError(
            "down", reason="auth_rejected", status_code=sentinel  # type: ignore[arg-type]
        )
    )
    assert exc.detail["message"] == "embedder auth rejected (unknown)"
    assert sentinel not in str(exc.detail)


def test_http_error_for_search_validation() -> None:
    sentinel = "S14-SENTINEL-VALIDATION"
    exc = http_error_for_search(ValueError(sentinel))
    assert exc.status_code == 400
    assert exc.detail == {"code": "VALIDATION_ERROR", "message": "Invalid request"}
    assert sentinel not in exc.detail["message"]


def test_http_error_for_search_database() -> None:
    exc = http_error_for_search(DBAPIError("stmt", {}, Exception("db down")))
    assert exc.status_code == 503
    assert exc.detail["code"] == "DATABASE_UNAVAILABLE"


def test_http_error_for_search_reraises_unknown() -> None:
    unknown = RuntimeError("boom")
    with pytest.raises(RuntimeError):
        http_error_for_search(unknown)


def test_log_search_database_failure_logs_exc_type() -> None:
    org_id = uuid4()
    with patch("app.routers.memory_search_support.logger") as mock_logger:
        log_search_database_failure(DBAPIError("stmt", {}, Exception("db down")), org_id=org_id)
    mock_logger.exception.assert_called_once()
    call_args = mock_logger.exception.call_args
    assert "exc_type=%s" in call_args.args[0]
    assert call_args.args[1] == "DBAPIError"
    assert call_args.args[2] == str(org_id)


def test_find_similar_query_from_execution() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    request = SearchMemoriesRequest(agent_id=agent_id, query="q", limit=3, min_similarity=0.5)
    execution = SearchMemoriesExecution.from_request(
        org_id=org_id,
        agent_id=agent_id,
        request=request,
        query_embedding=[0.0] * 1024,
    )
    query = find_similar_query_from_execution(execution)
    assert query == FindSimilarQuery(
        org_id=org_id,
        agent_id=agent_id,
        query_embedding=[0.0] * 1024,
        query_text="q",
        limit=3,
        min_similarity=0.5,
        min_confidence=0.0,
    )


def test_resolve_search_agent_id_allows_org_scoped_token() -> None:
    agent_id = uuid4()
    token = ValidateResult(org_id=uuid4(), permissions=0)
    assert resolve_search_agent_id(token, agent_id) is agent_id


def test_resolve_search_agent_id_rejects_mismatch() -> None:
    token = ValidateResult(org_id=uuid4(), permissions=0, agent_id=uuid4())
    with pytest.raises(HTTPException) as exc:
        resolve_search_agent_id(token, uuid4())
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "AGENT_NOT_AUTHORIZED"


def _mock_session_factory(scalar: object | None) -> MagicMock:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=MagicMock(scalar=MagicMock(return_value=scalar)))
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=session)
    factory.return_value.__aexit__ = AsyncMock(return_value=None)
    return factory


async def _assert_ensure_search_agent_authorized(
    *,
    scalar: object | None,
    expect_forbidden: bool,
) -> None:
    factory = _mock_session_factory(scalar)
    raises = pytest.raises(HTTPException) if expect_forbidden else nullcontext()
    with (
        patch(
            "app.routers.memory_search_support.set_service_org",
            new_callable=AsyncMock,
        ),
        raises as exc_info,
    ):
        await ensure_search_agent_authorized(
            factory,
            org_id=uuid4(),
            agent_id=uuid4(),
        )
    if expect_forbidden:
        assert exc_info.value.status_code == 403
        assert exc_info.value.detail["code"] == "AGENT_NOT_AUTHORIZED"


@pytest.mark.asyncio
async def test_ensure_search_agent_authorized_rejects_missing_agent() -> None:
    await _assert_ensure_search_agent_authorized(scalar=None, expect_forbidden=True)


@pytest.mark.asyncio
async def test_ensure_search_agent_authorized_allows_member_agent() -> None:
    await _assert_ensure_search_agent_authorized(scalar=1, expect_forbidden=False)


@pytest.mark.asyncio
async def test_embed_query_text_success() -> None:
    client = MagicMock()
    client.embed = AsyncMock(
        return_value=MagicMock(vectors=[[0.1] * 1024], model_id="m", dimensions=1024)
    )
    vec = await embed_query_text(client, org_id=uuid4(), query="hello")
    assert len(vec) == 1024


@pytest.mark.asyncio
async def test_embed_query_text_maps_client_error() -> None:
    client = MagicMock()
    client.embed = AsyncMock(side_effect=EmbeddingClientError("down"))
    with pytest.raises(EmbeddingServiceError):
        await embed_query_text(client, org_id=uuid4(), query="hello")


@pytest.mark.asyncio
async def test_embed_query_text_non_dimensions_invalid_response_maps_clean_503() -> None:
    sentinel = "S14-SENTINEL-INVALID-RESPONSE"
    client = MagicMock()
    client.embed = AsyncMock(
        side_effect=EmbeddingInvalidResponseError(sentinel, field="model_id")
    )
    with pytest.raises(EmbeddingServiceError) as excinfo:
        await embed_query_text(client, org_id=uuid4(), query="hello")
    err = excinfo.value
    assert err.field == "model_id"
    assert err.reason == "invalid_response"
    assert err.message == "Embedding service unavailable"
    assert sentinel not in err.message
    http_exc = http_error_for_search(err)
    assert http_exc.status_code == 503
    assert http_exc.detail == {
        "code": "EMBEDDING_FAILED",
        "message": "Embedding service unavailable",
    }
    assert sentinel not in str(http_exc.detail)


@pytest.mark.asyncio
@respx.mock
async def test_actual_dimensions_parser_error_maps_to_clean_503_detail() -> None:
    sentinel = "S14-SENTINEL-DIMS"
    respx.post("https://embedder.test/v1/embed").mock(
        return_value=Response(
            200,
            json={
                "vectors": [[]],
                "model_id": "m",
                "dimensions": sentinel,
                "backend": "tei",
            },
        )
    )
    client = EmbeddingClient(
        "https://embedder.test",
        "test-token",
        config=EmbeddingClientConfig(connect_timeout=1.0, read_timeout=1.0, max_retries=0),
    )
    try:
        with pytest.raises(EmbeddingServiceError) as excinfo:
            await embed_query_text(client, org_id=uuid4(), query="hello")
    finally:
        await client.aclose()
    err = excinfo.value
    assert err.code == "EMBEDDING_FAILED"
    assert "dimensions" in err.message
    assert sentinel not in err.message
    http_exc = http_error_for_search(err)
    assert http_exc.status_code == 503
    assert http_exc.detail["code"] == "EMBEDDING_FAILED"
    assert "dimensions" in http_exc.detail["message"]
    assert sentinel not in http_exc.detail["message"]


@pytest.mark.asyncio
async def test_run_memory_search_delegates() -> None:
    repo = MagicMock()
    repo.find_similar = AsyncMock(return_value=[])
    org_id = uuid4()
    agent_id = uuid4()
    request = SearchMemoriesRequest(agent_id=agent_id, query="q", limit=3, min_similarity=0.5)
    execution = SearchMemoriesExecution.from_request(
        org_id=org_id,
        agent_id=agent_id,
        request=request,
        query_embedding=[0.0] * 1024,
    )
    await run_memory_search(repo, execution)
    repo.find_similar.assert_awaited_once_with(
        find_similar_query_from_execution(execution),
        embedding_model=None,
    )


@pytest.mark.asyncio
async def test_run_memory_search_forwards_the_model_fence() -> None:
    """An unforwarded request field would be an inert filter: the store would never see it."""
    repo = MagicMock()
    repo.find_similar = AsyncMock(return_value=[])
    org_id = uuid4()
    agent_id = uuid4()
    request = SearchMemoriesRequest(
        agent_id=agent_id,
        query="q",
        limit=3,
        embedding_model="bge-m3",
    )
    execution = SearchMemoriesExecution.from_request(
        org_id=org_id,
        agent_id=agent_id,
        request=request,
        query_embedding=[0.0] * 1024,
    )
    await run_memory_search(repo, execution)
    assert repo.find_similar.await_args.kwargs["embedding_model"] == "bge-m3"
