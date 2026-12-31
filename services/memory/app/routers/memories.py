"""Memory write HTTP routes."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from ibex_idempotency import (
    IDEMPOTENCY_CONTRACT,
    CanonicalizationError,
    fingerprint_request,
)
from sqlalchemy.exc import SQLAlchemyError

from app.auth.client import ValidateResult
from app.cache.hot_keys import HOT_CACHE_CAPACITY
from app.deps import (
    CreateMemoryContext,
    FeedbackMemoryContext,
    HotMemoryContext,
    LineageMemoryContext,
    SearchMemoryContext,
    get_create_memory_context,
    get_feedback_memory_context,
    get_hot_memory_context,
    get_lineage_memory_context,
    get_memory_cache_writer,
    get_search_memory_context,
    get_session_factory,
    require_memory_write,
)
from app.exceptions import EmbeddingServiceError, MemoryNotFoundError, ValidationError
from app.feedback.models import ApplyFeedbackCommand, FeedbackKind
from app.feedback.persist import require_agent_id
from app.lifecycle import ForgetMemory
from app.read.lineage import DEFAULT_LINEAGE_DEPTH, MAX_LINEAGE_DEPTH, LineageQuery
from app.read.models import HotMemoryQuery
from app.routers.memory_forget_support import (
    ForgetAddress,
    ForgetEviction,
    forget_cache_scope,
    forget_memory_with_error_mapping,
    invalidate_forgotten_memory,
    read_forget_erasure,
)
from app.routers.memory_lineage_support import lineage_response_from_result
from app.routers.memory_search_support import (
    SearchMemoriesExecution,
    embed_query_text,
    ensure_search_agent_authorized,
    http_error_for_search,
    log_search_database_failure,
    resolve_search_agent_id,
    run_memory_search,
    search_response_from_results,
)
from app.routers.memory_write_authz import (
    ensure_write_agent_authorized,
    require_agent_scope,
)
from app.routers.memory_write_idempotency import Principal, begin_idempotency
from app.routers.memory_write_support import (
    KeyedResponseHolder,
    create_memory_outcome,
    created_by_user_from_token,
    created_response_payload,
    keyed_before_commit,
    memory_command_from_request,
    quarantine_response_payload,
)
from app.schemas.feedback import (
    FeedbackErrorEnvelope,
    RecordFeedbackData,
    RecordFeedbackRequest,
    RecordFeedbackResponse,
)
from app.schemas.lineage import LineageErrorEnvelope, MemoryLineageResponse
from app.schemas.memories import (
    CreateMemoryRequest,
    ForgetMemoryData,
    ForgetMemoryRequest,
    ForgetMemoryResponse,
)
from app.schemas.search import SearchMemoriesRequest, SearchMemoriesResponse
from app.write.models import WriteOutcomeKind

router = APIRouter(prefix="/v1/memories", tags=["memories"])

CREATE_MEMORY_PATH = "/v1/memories"


@dataclass(frozen=True, slots=True)
class ForgetMemoryContext:
    """Authenticated scope and dependencies for the forget route."""

    token: ValidateResult
    session_factory: Any
    cache_writer: Any


def get_forget_memory_context(
    token: Annotated[ValidateResult, Depends(require_memory_write)],
    session_factory: Annotated[Any, Depends(get_session_factory)],
    cache_writer: Annotated[Any, Depends(get_memory_cache_writer)],
) -> ForgetMemoryContext:
    return ForgetMemoryContext(
        token=token,
        session_factory=session_factory,
        cache_writer=cache_writer,
    )


@router.post(
    "",
    status_code=201,
    summary="Create a memory",
    responses={
        400: {"description": "Request body outside the canonical JSON domain"},
        403: {"description": "Agent-scoped token and a different agent_id"},
        404: {"description": "Agent not found in the caller's organization"},
    },
)
async def create_memory(
    request: CreateMemoryRequest,
    response: Response,
    ctx: Annotated[CreateMemoryContext, Depends(get_create_memory_context)],
) -> Any:
    """Create one memory inside the validated token's organization.
    The tenant comes from the validated token, never the request body; an
    agent-scoped token may only write its own agent, and an unknown agent is a
    404 through the composite ``(agent_id, org_id)`` foreign key. A keyed write
    replays its stored response and fails closed with 503 when its ledger claim
    cannot be claimed or finalized; a failed write releases the slot.
    """
    ensure_write_agent_authorized(ctx.token, request.agent_id)
    start = time.perf_counter()
    try:
        request_hash = fingerprint_request(
            contract=IDEMPOTENCY_CONTRACT,
            method="POST",
            path=CREATE_MEMORY_PATH,
            payload=request.model_dump(mode="json"),
        )
    except CanonicalizationError as exc:
        # The body is outside the I-JSON/JCS domain (for example an integer
        # the double range cannot carry). Reject it; never fall back to a
        # different serialization.
        raise HTTPException(
            status_code=400,
            detail={
                "code": "VALIDATION_ERROR",
                "message": "Request body is outside the canonical JSON domain",
            },
        ) from exc
    command = memory_command_from_request(
        request,
        ctx.token.org_id,
        created_by_user=created_by_user_from_token(ctx.token),
    )
    idem = await begin_idempotency(
        ledger=ctx.idempotency_ledger,
        principal=Principal(org_id=ctx.token.org_id, agent_id=request.agent_id),
        idempotency_key=ctx.idempotency_key,
        request_hash=request_hash,
    )
    if isinstance(idem, JSONResponse):
        return idem

    holder = KeyedResponseHolder()
    before_commit = (
        keyed_before_commit(
            idem=idem,
            org_id=ctx.token.org_id,
            start=start,
            holder=holder,
        )
        if idem.active
        else None
    )
    outcome = await create_memory_outcome(
        ctx.orchestrator,
        command,
        idem,
        before_commit=before_commit,
    )
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if outcome.kind == WriteOutcomeKind.QUARANTINED:
        response.status_code = 202
        if holder.payload is not None:
            return holder.payload
        return quarantine_response_payload(outcome)
    response.headers["X-Idempotency-Replayed"] = "false"
    if holder.payload is not None:
        return holder.payload
    return created_response_payload(outcome, ctx.token.org_id, elapsed_ms)


@router.post(
    "/{memory_id}/forget",
    summary="Forget a memory",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Agent-scoped token and memory:write permission required"},
        404: {"description": "Memory not found in caller scope"},
        409: {"description": "Expected lifecycle revision is stale"},
        400: {"description": "Invalid memory UUID or expected_revision body"},
        503: {"description": "Authentication or database service unavailable"},
    },
)
async def forget_memory(
    memory_id: UUID,
    request: ForgetMemoryRequest,
    ctx: Annotated[ForgetMemoryContext, Depends(get_forget_memory_context)],
) -> ForgetMemoryResponse:
    """Tombstone a memory in the authenticated token's org and agent scope.

    Authorisation is ``memory:write`` plus an agent-scoped token, matching the
    documented provisional contract. The agent scope is enforced separately
    because a memory is addressed within exactly one agent: an org-scoped token
    gets ``AGENT_SCOPE_REQUIRED`` rather than acting for an arbitrary agent.
    """
    agent_id = require_agent_scope(ctx.token)
    address = ForgetAddress(
        org_id=ctx.token.org_id, agent_id=agent_id, memory_id=memory_id
    )
    # The cache addresses are recorded in the forget transaction itself, so the
    # worker can still evict them if this request dies after the commit. They are
    # derived even when no cache writer is configured: an absent ref means "not
    # recorded", never "proved absent", and the worker must be able to reach an
    # entry a deployment lost the configuration for.
    cache_scope = forget_cache_scope(address)
    revision = await forget_memory_with_error_mapping(
        session_factory=ctx.session_factory,
        command=ForgetMemory(
            org_id=ctx.token.org_id,
            agent_id=agent_id,
            memory_id=memory_id,
            expected_revision=request.expected_revision,
        ),
        cache_scope=cache_scope,
    )
    await invalidate_forgotten_memory(
        ctx.cache_writer,
        session_factory=ctx.session_factory,
        eviction=ForgetEviction(address=address, revision=revision),
    )
    erasure = await read_forget_erasure(
        ctx.session_factory,
        org_id=ctx.token.org_id,
        memory_id=memory_id,
        revision=revision,
    )
    return ForgetMemoryResponse(
        data=ForgetMemoryData(memory_id=memory_id, revision=revision, tombstoned=True),
        erasure=erasure,
    )


@router.post(
    "/search",
    summary="Semantic search over memories",
    responses={
        400: {"description": "Invalid X-Ibex-Org-Id header"},
        403: {"description": "Memory read not permitted, or X-Ibex-Org-Id names another org"},
    },
)
async def search_memories(
    request: SearchMemoriesRequest,
    ctx: Annotated[SearchMemoryContext, Depends(get_search_memory_context)],
) -> SearchMemoriesResponse:
    """Semantic search inside the validated token's organization.

    The tenant is the token's org. A caller that also sends ``X-Ibex-Org-Id``
    must name that same org: a different org is refused with 403 before any
    read, rather than being silently scoped to the token's org. Sending no
    header keeps the token-only behaviour.
    """
    agent_id = resolve_search_agent_id(ctx.token, request.agent_id)
    try:
        await ensure_search_agent_authorized(
            ctx.session_factory,
            org_id=ctx.token.org_id,
            agent_id=agent_id,
        )
        embedding = await embed_query_text(
            ctx.embedding_client,
            org_id=ctx.token.org_id,
            query=request.query,
        )
        results = await run_memory_search(
            ctx.read_repository,
            SearchMemoriesExecution.from_request(
                org_id=ctx.token.org_id,
                agent_id=agent_id,
                request=request,
                query_embedding=embedding,
            ),
        )
    except (EmbeddingServiceError, ValueError) as exc:
        raise http_error_for_search(exc) from exc
    except SQLAlchemyError as exc:
        log_search_database_failure(exc, org_id=ctx.token.org_id)
        raise http_error_for_search(exc) from exc
    return search_response_from_results(results)


@router.get(
    "/hot",
    summary="List hot-cache memories for an agent",
    responses={
        400: {"description": "Invalid X-Ibex-Org-Id header"},
        403: {"description": "Memory read not permitted, or X-Ibex-Org-Id names another org"},
    },
)
async def list_hot_memories(
    ctx: Annotated[HotMemoryContext, Depends(get_hot_memory_context)],
    agent_id: Annotated[UUID, Query()],
    limit: Annotated[int, Query(ge=1, le=HOT_CACHE_CAPACITY)] = 20,
    min_confidence: Annotated[float, Query(ge=0.0, le=1.0)] = 0.0,
) -> SearchMemoriesResponse:
    """Expose MemoryHotCacheReader over HTTP for context assembly (3.5.C.2).

    Response shape matches POST /v1/memories/search so assemblers can treat
    hot and cold hits uniformly (``source=hot_cache``).

    ``X-Ibex-Org-Id`` is checked exactly as on the search route: it must match
    the token's org when present, and a mismatch is a 403 before the cache read.
    """
    resolved_agent_id = resolve_search_agent_id(ctx.token, agent_id)
    try:
        await ensure_search_agent_authorized(
            ctx.session_factory,
            org_id=ctx.token.org_id,
            agent_id=resolved_agent_id,
        )
        results = await ctx.hot_cache_reader.get_hot_memories(
            HotMemoryQuery(
                org_id=ctx.token.org_id,
                agent_id=resolved_agent_id,
                limit=limit,
                min_confidence=min_confidence,
                suppress_conflicts=ctx.settings.conflict_suppression_enabled,
            )
        )
    except ValueError as exc:
        raise http_error_for_search(exc) from exc
    except SQLAlchemyError as exc:
        log_search_database_failure(exc, org_id=ctx.token.org_id)
        raise http_error_for_search(exc) from exc
    return search_response_from_results(results)


@router.get(
    "/{memory_id}/lineage",
    summary="Read the bounded relationship lineage of a memory",
    responses={
        404: {
            "model": LineageErrorEnvelope,
            "description": "Memory not visible to this organization and agent",
        },
        503: {
            "model": LineageErrorEnvelope,
            "description": "Database unavailable while walking the relationship graph",
        },
    },
)
async def read_memory_lineage(
    memory_id: UUID,
    ctx: Annotated[LineageMemoryContext, Depends(get_lineage_memory_context)],
    max_depth: Annotated[int, Query(ge=1, le=MAX_LINEAGE_DEPTH)] = DEFAULT_LINEAGE_DEPTH,
) -> MemoryLineageResponse:
    """Walk typed relationship edges from one memory, in both directions.

    The depth cap and the cycle break are part of the traversal query, so no
    request can ask for an unbounded walk. An agent-scoped token only sees
    memories belonging to its own agent, and a memory outside the token
    organization is a plain 404 -- making "wrong tenant" distinguishable from
    "does not exist" would be an existence leak, not a UX improvement.
    """
    try:
        result = await ctx.lineage_repository.get_lineage(
            LineageQuery(
                org_id=ctx.token.org_id,
                memory_id=memory_id,
                agent_id=ctx.token.agent_id,
                max_depth=max_depth,
            )
        )
    except ValueError as exc:
        raise http_error_for_search(exc) from exc
    except SQLAlchemyError as exc:
        log_search_database_failure(exc, org_id=ctx.token.org_id)
        raise http_error_for_search(exc) from exc
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Memory not found"},
        )
    return lineage_response_from_result(result)


@router.post(
    "/{memory_id}/feedback",
    summary="Record usefulness feedback for a memory",
    responses={
        400: {
            "model": FeedbackErrorEnvelope,
            "description": "Validation error (missing agent scope or invalid body)",
        },
        404: {
            "model": FeedbackErrorEnvelope,
            "description": "Memory not found in the caller's organization",
        },
        503: {
            "model": FeedbackErrorEnvelope,
            "description": "Database unavailable while applying feedback",
        },
    },
)
async def record_memory_feedback(
    memory_id: UUID,
    request: RecordFeedbackRequest,
    ctx: Annotated[FeedbackMemoryContext, Depends(get_feedback_memory_context)],
) -> RecordFeedbackResponse:
    try:
        agent_id = require_agent_id(ctx.token.agent_id)
        result = await ctx.feedback_service.apply(
            ApplyFeedbackCommand(
                org_id=ctx.token.org_id,
                agent_id=agent_id,
                memory_id=memory_id,
                feedback=FeedbackKind(request.feedback),
                session_id=request.session_id,
                trace_id=request.trace_id,
                notes=request.notes,
            )
        )
    except (MemoryNotFoundError, ValidationError) as exc:
        raise http_error_for_feedback(exc) from exc
    except SQLAlchemyError as exc:
        raise http_error_for_feedback_database(exc) from exc
    return RecordFeedbackResponse(
        data=RecordFeedbackData(
            memory_id=result.memory_id,
            feedback=result.feedback.value,  # type: ignore[arg-type]
            new_usefulness_score=result.new_usefulness_score,
            total_positive_feedback=result.total_positive_feedback,
            total_negative_feedback=result.total_negative_feedback,
        )
    )


def _feedback_validation_message(field_code: str | None) -> str:
    if field_code == "MISSING_AGENT_ID":
        return "agent-scoped token required for feedback"
    if field_code == "INVALID_ENUM":
        return "feedback must be positive, negative, or neutral"
    return "Invalid feedback request"


def http_error_for_feedback(exc: BaseException) -> HTTPException:
    if isinstance(exc, MemoryNotFoundError):
        return HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "Memory not found"},
        )
    if isinstance(exc, ValidationError):
        return HTTPException(
            status_code=400,
            detail={
                "code": "VALIDATION_ERROR",
                "message": _feedback_validation_message(exc.field_code),
            },
        )
    raise exc


def http_error_for_feedback_database(_exc: BaseException) -> HTTPException:
    """Map SQLAlchemy failures to a stable 503 envelope (documented in responses)."""
    return HTTPException(
        status_code=503,
        detail={"code": "DATABASE_UNAVAILABLE", "message": "Database unavailable"},
    )
