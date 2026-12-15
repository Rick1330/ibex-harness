"""HTTP helpers for POST /v1/memories/search."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import ValidateResult
from app.clients.embedding import (
    EmbeddingClient,
    EmbeddingClientError,
    EmbeddingInvalidResponseError,
)
from app.error_metadata import int_metadata_label
from app.exceptions import EmbeddingServiceError
from app.org_context import set_service_org
from app.read.models import FindSimilarQuery, MemorySearchResult
from app.read.repository import MemoryReadRepository
from app.schemas.search import (
    SearchMemoriesData,
    SearchMemoriesRequest,
    SearchMemoriesResponse,
    SearchMemoryHit,
    SearchResultItem,
)

logger = logging.getLogger(__name__)

_EMBEDDING_UNAVAILABLE_MESSAGE = "Embedding service unavailable"
_EMBEDDING_DIMENSIONS_UNAVAILABLE_MESSAGE = "Embedding service unavailable: dimensions"


def log_search_database_failure(exc: BaseException, *, org_id: UUID | None = None) -> None:
    """Log database failures with type and stack trace; never log query text or memory content."""
    logger.exception(
        "memory search database failure exc_type=%s org_id=%s",
        type(exc).__name__,
        str(org_id) if org_id is not None else None,
    )


def _http_status_embedding_message(
    reason: str | None, status_code: int | None
) -> str | None:
    if reason == "validation_error":
        return f"embedder validation error ({int_metadata_label(status_code)})"
    if reason == "auth_rejected":
        return f"embedder auth rejected ({int_metadata_label(status_code)})"
    if reason == "rate_limited":
        return "embedder rate limited (429)"
    if reason == "gateway_unavailable":
        return f"embedder gateway/service unavailable ({int_metadata_label(status_code)})"
    if reason == "unexpected_status":
        return f"embedder unexpected status {int_metadata_label(status_code)}"
    return None


def _search_embedding_message(
    reason: str | None, status_code: int | None, field: str | None
) -> str:
    if field == "dimensions":
        return _EMBEDDING_DIMENSIONS_UNAVAILABLE_MESSAGE
    status_message = _http_status_embedding_message(reason, status_code)
    if status_message is not None:
        return status_message
    if reason == "timeout":
        return "embedder /v1/embed timed out"
    if reason == "connection_error":
        return "embedder /v1/embed connection error"
    return _EMBEDDING_UNAVAILABLE_MESSAGE


def http_error_for_search(exc: BaseException) -> HTTPException:
    if isinstance(exc, EmbeddingServiceError):
        message = _search_embedding_message(exc.reason, exc.status_code, exc.field)
        return HTTPException(
            status_code=503,
            detail={"code": "EMBEDDING_FAILED", "message": message},
        )
    if isinstance(exc, ValueError):
        return HTTPException(
            status_code=400,
            detail={"code": "VALIDATION_ERROR", "message": "Invalid request"},
        )
    if isinstance(exc, SQLAlchemyError):
        return HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Database unavailable"},
        )
    raise exc


def resolve_search_agent_id(token: ValidateResult, requested_agent_id: UUID) -> UUID:
    """Reject agent-scoped tokens that target a different agent."""
    if token.agent_id is not None and token.agent_id != requested_agent_id:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "AGENT_NOT_AUTHORIZED",
                "message": "Token is not authorized for the requested agent",
            },
        )
    return requested_agent_id


_AGENT_ORG_CHECK_SQL = """
SELECT 1
FROM ibex_core.agents
WHERE id = :agent_id
  AND org_id = :org_id
LIMIT 1
"""


async def ensure_search_agent_authorized(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    org_id: UUID,
    agent_id: UUID,
) -> None:
    """Reject search when the requested agent does not belong to the token org."""
    async with session_factory() as session:
        await set_service_org(session, org_id)
        found = (
            await session.execute(
                text(
                    _AGENT_ORG_CHECK_SQL
                ),  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
                {"agent_id": str(agent_id), "org_id": str(org_id)},
            )
        ).scalar()
    if found is None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "AGENT_NOT_AUTHORIZED",
                "message": "Agent does not belong to the authenticated organization",
            },
        )


async def embed_query_text(
    client: EmbeddingClient,
    *,
    org_id: UUID,
    query: str,
) -> list[float]:
    try:
        result = await client.embed([query], org_id=org_id)
    except EmbeddingInvalidResponseError as exc:
        if exc.field == "dimensions":
            raise EmbeddingServiceError(
                _EMBEDDING_DIMENSIONS_UNAVAILABLE_MESSAGE,
                field="dimensions",
                reason="invalid_response",
            ) from exc
        raise EmbeddingServiceError(
            _EMBEDDING_UNAVAILABLE_MESSAGE,
            field=exc.field,
            reason=exc.reason or "invalid_response",
        ) from exc
    except EmbeddingClientError as exc:
        raise EmbeddingServiceError(
            _EMBEDDING_UNAVAILABLE_MESSAGE,
            field=exc.field,
            reason=exc.reason,
            status_code=exc.status_code,
        ) from exc
    return list(result.vectors[0])


def search_response_from_results(results: list[MemorySearchResult]) -> SearchMemoriesResponse:
    items = [
        SearchResultItem(
            memory=SearchMemoryHit(
                id=item.id,
                agent_id=item.agent_id,
                org_id=item.org_id,
                content=item.content,
                category=item.category,
                confidence=item.confidence,
                status=item.status,
                created_at=item.created_at,
                updated_at=item.updated_at,
                lifecycle_revision=item.lifecycle_revision,
                conflict_groups=list(item.conflict_groups),
            ),
            similarity=item.similarity,
            rank=index,
            source=item.source,
        )
        for index, item in enumerate(results, start=1)
    ]
    return SearchMemoriesResponse(data=SearchMemoriesData(results=items))


@dataclass(frozen=True, slots=True)
class SearchMemoriesExecution:
    """Authenticated search inputs for the read repository."""

    org_id: UUID
    agent_id: UUID
    request: SearchMemoriesRequest
    query_embedding: list[float]

    @classmethod
    def from_request(
        cls,
        *,
        org_id: UUID,
        agent_id: UUID,
        request: SearchMemoriesRequest,
        query_embedding: list[float],
    ) -> SearchMemoriesExecution:
        return cls(
            org_id=org_id,
            agent_id=agent_id,
            request=request,
            query_embedding=query_embedding,
        )


async def run_memory_search(
    repo: MemoryReadRepository,
    execution: SearchMemoriesExecution,
) -> list[MemorySearchResult]:
    return await repo.find_similar(
        find_similar_query_from_execution(execution),
        embedding_model=execution.request.embedding_model,
    )


def find_similar_query_from_execution(
    execution: SearchMemoriesExecution,
) -> FindSimilarQuery:
    return FindSimilarQuery(
        org_id=execution.org_id,
        agent_id=execution.agent_id,
        query_embedding=execution.query_embedding,
        query_text=execution.request.query,
        limit=execution.request.limit,
        min_similarity=execution.request.min_similarity,
        min_confidence=execution.request.min_confidence,
    )
