"""FastAPI dependencies for memory write API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request
from ibex_idempotency import PostgresIdempotencyLedger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import TokenValidator, ValidateResult, parse_authorization_header
from app.auth.errors import AuthFailedError, AuthUnavailableError
from app.config import Settings
from app.error_metadata import field_metadata_label
from app.feedback.service import MemoryFeedbackService
from app.permissions import MEMORY_READ, MEMORY_WRITE, has_permission
from app.read.hot_cache import MemoryHotCacheReader
from app.read.lineage import MemoryLineageRepository
from app.read.repository import MemoryReadRepository
from app.write.cache import MemoryCacheWriter
from app.write.orchestrator import MemoryWriteOrchestrator

# Org claim context assembly sends with a memory read. Optional on the wire:
# memory still derives the tenant from the token, so an older context
# deployment that sends nothing keeps its current behaviour.
ORG_HEADER = "X-Ibex-Org-Id"


def _memory_component(request: Request, attr: str) -> object | None:
    return getattr(request.app.state.memory, attr, None)


def _optional_memory_component(request: Request, attr: str) -> object | None:
    return getattr(request.app.state.memory, attr, None)


def get_validator(request: Request) -> TokenValidator:
    value = _memory_component(request, "validator")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Auth not configured"},
        )
    return value  # type: ignore[return-value]


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    value = _memory_component(request, "session_factory")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Database not configured"},
        )
    return value  # type: ignore[return-value]


def get_write_orchestrator(request: Request) -> MemoryWriteOrchestrator:
    value = _memory_component(request, "write_orchestrator")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Write path not configured"},
        )
    return value  # type: ignore[return-value]


async def require_token(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    validator: Annotated[TokenValidator, Depends(get_validator)] = None,
) -> ValidateResult:
    try:
        token_value = parse_authorization_header(authorization)
        return await validator.validate(token_value)
    except AuthFailedError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "MISSING_TOKEN", "message": "Authentication required"},
        ) from exc
    except AuthUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Authentication unavailable"},
        ) from exc


def _require_memory_permission(
    token: ValidateResult,
    permission: int,
    label: str,
) -> ValidateResult:
    if not has_permission(token.permissions, permission):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "INSUFFICIENT_PERMISSIONS",
                "message": f"Permission required: {field_metadata_label(label)}",
            },
        )
    return token


def require_memory_write(
    token: Annotated[ValidateResult, Depends(require_token)],
) -> ValidateResult:
    return _require_memory_permission(token, MEMORY_WRITE, "memory:write")


def require_memory_read(
    token: Annotated[ValidateResult, Depends(require_token)],
) -> ValidateResult:
    return _require_memory_permission(token, MEMORY_READ, "memory:read")


def require_memory_read_for_org(
    token: Annotated[ValidateResult, Depends(require_memory_read)],
    org_header: Annotated[str | None, Header(alias=ORG_HEADER)] = None,
) -> ValidateResult:
    """``memory:read`` plus, when sent, an org claim that must match the token.

    Context assembly sends ``X-Ibex-Org-Id`` for the org it is assembling for.
    The tenant is still derived from the validated token: the header is a check,
    never a second source of truth, and it can only narrow access.

    - header absent: the token's org. Unchanged behaviour on purpose, so an
      older context deployment keeps working during rollout.
    - header names the token's org: unchanged.
    - header names any other org: 403 ``ORG_MISMATCH`` before the route body
      runs, so no read happens for the refused org.
    - header is not a UUID: 400 ``INVALID_ORG_HEADER``.

    Neither error names the organizations involved or says whether the named
    org exists or holds memories: the caller is not authorized for it, so any
    such detail would be an existence leak.
    """
    if org_header is None:
        return token
    try:
        header_org = UUID(org_header.strip())
    except ValueError as exc:
        raise _invalid_org_header() from exc
    if header_org != token.org_id:
        raise _org_mismatch()
    return token


def _invalid_org_header() -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "INVALID_ORG_HEADER", "message": f"{ORG_HEADER} must be a UUID"},
    )


def _org_mismatch() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={
            "code": "ORG_MISMATCH",
            "message": f"{ORG_HEADER} does not match the token's organization",
        },
    )


def get_read_repository(request: Request) -> MemoryReadRepository:
    value = _memory_component(request, "read_repository")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Read path not configured"},
        )
    return value  # type: ignore[return-value]


def get_embedding_client(request: Request):
    value = _memory_component(request, "embedding_client")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Embedding client not configured"},
        )
    return value


def get_idempotency_ledger(request: Request):
    return _optional_memory_component(request, "idempotency_ledger")


def get_redis(request: Request):
    return _optional_memory_component(request, "redis")


@dataclass(frozen=True, slots=True)
class CreateMemoryContext:
    token: ValidateResult
    orchestrator: MemoryWriteOrchestrator
    idempotency_ledger: PostgresIdempotencyLedger | None
    idempotency_key: str | None


@dataclass(frozen=True, slots=True)
class SearchMemoryContext:
    token: ValidateResult
    read_repository: MemoryReadRepository
    embedding_client: object
    session_factory: async_sessionmaker[AsyncSession]


@dataclass(frozen=True, slots=True)
class HotMemoryContext:
    token: ValidateResult
    hot_cache_reader: MemoryHotCacheReader
    session_factory: async_sessionmaker[AsyncSession]
    settings: Settings


@dataclass(frozen=True, slots=True)
class FeedbackMemoryContext:
    token: ValidateResult
    feedback_service: MemoryFeedbackService


@dataclass(frozen=True, slots=True)
class LineageMemoryContext:
    token: ValidateResult
    lineage_repository: MemoryLineageRepository


def get_lineage_repository(request: Request) -> MemoryLineageRepository:
    value = _memory_component(request, "lineage_repository")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Lineage read path not configured"},
        )
    return value  # type: ignore[return-value]


def get_lineage_memory_context(
    token: Annotated[ValidateResult, Depends(require_memory_read)],
    lineage_repository: Annotated[MemoryLineageRepository, Depends(get_lineage_repository)],
) -> LineageMemoryContext:
    return LineageMemoryContext(token=token, lineage_repository=lineage_repository)


def get_feedback_service(request: Request) -> MemoryFeedbackService:
    value = _memory_component(request, "feedback_service")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Feedback path not configured"},
        )
    return value  # type: ignore[return-value]


def _require_app_settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise RuntimeError("application settings are not configured")
    return settings


def get_hot_cache_reader(request: Request) -> MemoryHotCacheReader:
    value = _memory_component(request, "hot_cache_reader")
    if value is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "SERVICE_DEGRADED", "message": "Hot cache read path not configured"},
        )
    return value  # type: ignore[return-value]


def get_search_memory_context(
    token: Annotated[ValidateResult, Depends(require_memory_read_for_org)],
    read_repository: Annotated[MemoryReadRepository, Depends(get_read_repository)],
    embedding_client: Annotated[object, Depends(get_embedding_client)],
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> SearchMemoryContext:
    return SearchMemoryContext(
        token=token,
        read_repository=read_repository,
        embedding_client=embedding_client,
        session_factory=session_factory,
    )


def get_hot_memory_context(
    request: Request,
    token: Annotated[ValidateResult, Depends(require_memory_read_for_org)],
    hot_cache_reader: Annotated[MemoryHotCacheReader, Depends(get_hot_cache_reader)],
    session_factory: Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)],
) -> HotMemoryContext:
    return HotMemoryContext(
        token=token,
        hot_cache_reader=hot_cache_reader,
        session_factory=session_factory,
        # The app's settings, not a fresh environment read: create_app(settings=...) must be
        # what both routes honour, or /search and /hot can disagree about the same switch.
        settings=_require_app_settings(request),
    )


def get_create_memory_context(
    token: Annotated[ValidateResult, Depends(require_memory_write)],
    orchestrator: Annotated[MemoryWriteOrchestrator, Depends(get_write_orchestrator)],
    idempotency_ledger: Annotated[PostgresIdempotencyLedger | None, Depends(get_idempotency_ledger)],
    idempotency_key: Annotated[str | None, Header(alias="X-Idempotency-Key")] = None,
) -> CreateMemoryContext:
    return CreateMemoryContext(
        token=token,
        orchestrator=orchestrator,
        idempotency_ledger=idempotency_ledger,
        idempotency_key=idempotency_key,
    )


def get_feedback_memory_context(
    token: Annotated[ValidateResult, Depends(require_memory_write)],
    feedback_service: Annotated[MemoryFeedbackService, Depends(get_feedback_service)],
) -> FeedbackMemoryContext:
    return FeedbackMemoryContext(token=token, feedback_service=feedback_service)


def get_memory_cache_writer(request: Request) -> MemoryCacheWriter | None:
    return _optional_memory_component(request, "cache_writer")  # type: ignore[return-value]
