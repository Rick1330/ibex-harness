"""FastAPI host for the memory substrate."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from apierror_py.body_limit import BodyLimitConfig, BodyLimitMiddleware
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from ibex_idempotency import PostgresIdempotencyLedger
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import probes
from app.auth.client import GRPCTokenValidator, TokenValidator
from app.capability_login import assert_capability_login
from app.clients.embedding import EmbeddingClient
from app.clients.rerank import RerankClient, RerankClientConfig
from app.config import Settings, get_settings
from app.db import create_engine, create_session_factory
from app.errors import http_exception_handler, unhandled_error_handler
from app.feedback.service import MemoryFeedbackService
from app.http_metrics import HTTPMetricsMiddleware
from app.http_validation import request_validation_error_handler
from app.ledger_scope import probe_scope, tenant_scope
from app.middleware.request_id import RequestIdMiddleware
from app.pii.service import PiiService
from app.probes import probe_router
from app.read.hot_cache import MemoryHotCacheReader
from app.read.lineage import MemoryLineageRepository
from app.read.repository import MemoryReadRepository
from app.reqid import require_current
from app.routers.memories import router as memories_router
from app.tracing import TracingMiddleware, configure_tracing, shutdown_tracing
from app.vectorstore.pgvector_store import PgVectorStore
from app.write.after_commit import AfterCommitHandler
from app.write.cache import MemoryCacheWriter
from app.write.factory import build_embedding_callable, build_write_orchestrator
from app.write.orchestrator import MemoryWriteOrchestrator
from app.write.pipeline_deps import WritePipelineDeps

logger = logging.getLogger(__name__)


@dataclass
class MemoryAppState:
    ready: bool = True
    ready_error: str | None = None
    settings: Settings | None = field(default=None, repr=False)
    engine: AsyncEngine | None = field(default=None, repr=False)
    session_factory: async_sessionmaker[AsyncSession] | None = field(default=None, repr=False)
    store: PgVectorStore | None = field(default=None, repr=False)
    validator: TokenValidator | None = field(default=None, repr=False)
    redis: Redis | None = field(default=None, repr=False)
    idempotency_ledger: PostgresIdempotencyLedger | None = field(default=None, repr=False)
    write_orchestrator: MemoryWriteOrchestrator | None = field(default=None, repr=False)
    read_repository: MemoryReadRepository | None = field(default=None, repr=False)
    hot_cache_reader: MemoryHotCacheReader | None = field(default=None, repr=False)
    lineage_repository: MemoryLineageRepository | None = field(default=None, repr=False)
    embedding_client: EmbeddingClient | None = field(default=None, repr=False)
    rerank_client: RerankClient | None = field(default=None, repr=False)
    pii: PiiService | None = field(default=None, repr=False)
    cache_writer: MemoryCacheWriter | None = field(default=None, repr=False)
    feedback_service: MemoryFeedbackService | None = field(default=None, repr=False)


class _MemoryFastAPI(FastAPI):
    """FastAPI host whose OpenAPI validation responses match the 400 handler."""

    def openapi(self) -> dict[str, Any]:
        schema = super().openapi()
        _drop_auto_422(schema)
        return schema


_VALIDATION_RESPONSE_DESCRIPTION = "Request validation failed"


def _mapping(value: object) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    return None


def _drop_auto_422(schema: dict[str, Any]) -> None:
    """Replace FastAPI's automatic 422 response with the 400 validation status."""
    paths = _mapping(schema.get("paths"))
    if paths is None:
        return
    for path_item in paths.values():
        _drop_path_auto_422(path_item)


def _drop_path_auto_422(path_item: object) -> None:
    operations = _mapping(path_item)
    if operations is None:
        return
    for operation in operations.values():
        _replace_auto_422(operation)


def _replace_auto_422(operation: object) -> None:
    responses = _operation_responses(operation)
    if responses is not None:
        _replace_responses_auto_422(responses)


def _operation_responses(operation: object) -> dict[str, Any] | None:
    operation_mapping = _mapping(operation)
    if operation_mapping is None:
        return None
    return _mapping(operation_mapping.get("responses"))


def _replace_responses_auto_422(responses: dict[str, Any]) -> None:
    if responses.pop("422", None) is not None:
        responses.setdefault(
            "400", {"description": _VALIDATION_RESPONSE_DESCRIPTION}
        )


@dataclass(frozen=True, slots=True)
class _RedisResources:
    client: Redis | None
    cache_writer: MemoryCacheWriter | None


@dataclass(frozen=True, slots=True)
class _WriteReadBootstrap:
    state: MemoryAppState
    cfg: Settings
    session_factory: async_sessionmaker[AsyncSession]
    store: PgVectorStore
    pii: PiiService
    redis: _RedisResources
    embed_callable: object


def create_app(
    *,
    settings: Settings | None = None,
    validator: TokenValidator | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    state = MemoryAppState(settings=cfg)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        async with _memory_service_lifespan(state, cfg, validator):
            yield

    application = _MemoryFastAPI(
        title="IBEX Memory",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.memory = state
    application.state.settings = cfg
    application.add_exception_handler(RequestValidationError, request_validation_error_handler)
    application.add_exception_handler(StarletteHTTPException, http_exception_handler)
    application.add_exception_handler(Exception, unhandled_error_handler)
    application.include_router(probe_router)
    application.include_router(memories_router)
    # BodyLimit sits inside RequestId/Tracing/HTTPMetrics so its envelopes carry the
    # context request id and are measured like every other response.
    application.add_middleware(
        BodyLimitMiddleware,
        config=BodyLimitConfig(
            max_body_bytes=cfg.max_request_body_bytes,
            docs_base_url=cfg.docs_base_url,
            request_id=require_current,
        ),
    )
    application.add_middleware(HTTPMetricsMiddleware)
    application.add_middleware(TracingMiddleware)
    # Last added is outermost: the request id is set before routing, every
    # exception handler runs inside it, and every response carries the header.
    application.add_middleware(RequestIdMiddleware)
    return application


@asynccontextmanager
async def _not_ready_lifespan(auth: TokenValidator) -> AsyncGenerator[None, None]:
    """Yield the not-ready app, releasing the exporter and the gRPC channel on exit.

    The not-ready path never reaches ``_shutdown_memory``, so it flushes here; the
    gRPC channel and the exporter must be released on every exit shape, including
    a consumer exception thrown into this generator.
    """
    try:
        yield
    finally:
        # ADR-0019 §8: flush the exporter before dependency teardown, and
        # before anything that can raise — a close failure must not swallow
        # the flush.
        #
        # The flush is nested so a raising exporter (timeout, collector
        # down) cannot skip the close and leak the gRPC channel. If both
        # fail, the close error propagates with the flush error chained as
        # its __context__: the caller sees the later failure, and the
        # flush fault stays in the traceback instead of being discarded.
        try:
            shutdown_tracing()
        finally:
            await auth.aclose()


@dataclass(frozen=True, slots=True)
class _CoreResources:
    """The engine-backed resources every request path is built on."""

    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    store: PgVectorStore
    pii: PiiService


def _build_core_resources(cfg: Settings, state: MemoryAppState) -> _CoreResources:
    """Build the engine, store, PII service, and the pinned idempotency ledger."""
    engine = create_engine(cfg)
    session_factory = create_session_factory(engine)
    store = PgVectorStore(session_factory, cfg)
    pii = PiiService(cfg)
    state.engine = engine
    state.session_factory = session_factory
    state.store = store
    state.pii = pii
    state.idempotency_ledger = PostgresIdempotencyLedger(
        session_factory,
        session_scope=tenant_scope(session_factory),
        # The probe must measure ibex_app, the identity the ledger writes as.
        # ibex_runtime is NOINHERIT and holds no table grant itself, so an
        # unpinned probe would report the ledger as not ready forever.
        probe_scope=probe_scope(session_factory),
    )
    return _CoreResources(
        engine=engine,
        session_factory=session_factory,
        store=store,
        pii=pii,
    )


@asynccontextmanager
async def _memory_service_lifespan(
    state: MemoryAppState,
    cfg: Settings,
    validator: TokenValidator | None,
) -> AsyncGenerator[None, None]:
    """Yield either the not-ready app or a fully wired service, and tear down.

    Missing database configuration takes the short path: the app answers 503 and
    never builds an engine. Otherwise the engine, store, PII service, Redis,
    embedding and rerank clients are constructed, readiness is refreshed, and
    ``_shutdown_memory`` releases them on the way out.
    """
    logger.info("memory service starting port=%s", cfg.port)
    configure_tracing(cfg.otel_endpoint)
    auth = validator or GRPCTokenValidator(
        cfg.auth_grpc_addr,
        timeout_seconds=cfg.auth_timeout_ms / 1000.0,
        ca_file=cfg.auth_grpc_ca_file,
    )
    state.validator = auth

    if not cfg.database_url:
        state.ready = False
        state.ready_error = "IBEX_MEMORY_DATABASE_URL not set"
        logger.error("memory not ready: %s", state.ready_error)
        async with _not_ready_lifespan(auth):
            yield
        return

    core = _build_core_resources(cfg, state)
    redis = _configure_redis(cfg, state)
    embedding_holder: dict[str, EmbeddingClient | None] = {"client": None}
    embed_callable = _build_embed(cfg, embedding_holder)
    state.embedding_client = embedding_holder.get("client")
    state.rerank_client = _build_rerank(cfg)
    _configure_write_and_read_paths(
        _WriteReadBootstrap(
            state=state,
            cfg=cfg,
            session_factory=core.session_factory,
            store=core.store,
            pii=core.pii,
            redis=redis,
            embed_callable=embed_callable,
        )
    )
    await _refresh_readiness(state, auth=auth, engine=core.engine)

    try:
        if state.ready:
            # A wrong login starts silently and re-enables the RLS bypass the
            # tenancy guarantee rests on, so it fails startup rather than the
            # first request. Gated on readiness: an unreachable database stays
            # a not-ready state, not a crash loop.
            await assert_capability_login(core.engine)
        yield
    finally:
        await _shutdown_memory(
            state,
            auth=auth,
            engine=core.engine,
            embedding_holder=embedding_holder,
        )


def _configure_redis(cfg: Settings, state: MemoryAppState) -> _RedisResources:
    if not cfg.redis_url:
        return _RedisResources(client=None, cache_writer=None)

    redis_client = Redis.from_url(
        cfg.redis_url,
        socket_connect_timeout=cfg.redis_timeout_seconds,
        socket_timeout=cfg.redis_timeout_seconds,
    )
    state.redis = redis_client
    cache_writer = MemoryCacheWriter(redis_client, cfg)
    state.cache_writer = cache_writer
    return _RedisResources(client=redis_client, cache_writer=cache_writer)


def _configure_write_and_read_paths(bootstrap: _WriteReadBootstrap) -> None:
    after_commit = AfterCommitHandler(
        cache=bootstrap.redis.cache_writer,
        store=bootstrap.store,
    ).__call__
    bootstrap.state.write_orchestrator = build_write_orchestrator(
        WritePipelineDeps(
            settings=bootstrap.cfg,
            session_factory=bootstrap.session_factory,
            store=bootstrap.store,
            pii=bootstrap.pii,
            embed=bootstrap.embed_callable,
        ),
        after_commit=after_commit,
    )
    bootstrap.state.read_repository = MemoryReadRepository(
        bootstrap.session_factory,
        bootstrap.store,
        bootstrap.cfg,
        rerank_client=bootstrap.state.rerank_client,
    )
    bootstrap.state.hot_cache_reader = MemoryHotCacheReader(
        bootstrap.redis.client,
        bootstrap.session_factory,
    )
    bootstrap.state.lineage_repository = MemoryLineageRepository(
        bootstrap.session_factory,
    )
    bootstrap.state.feedback_service = MemoryFeedbackService(
        bootstrap.session_factory,
        cache_writer=bootstrap.redis.cache_writer,
    )


async def _refresh_readiness(
    state: MemoryAppState,
    *,
    auth: TokenValidator,
    engine: AsyncEngine,
) -> None:
    if not await auth.ready():
        state.ready = False
        state.ready_error = "auth gRPC not reachable"
    elif not await probes.postgres_ready(engine):
        state.ready = False
        state.ready_error = "database not reachable"
    else:
        state.ready = True
        state.ready_error = None


async def _shutdown_memory(
    state: MemoryAppState,
    *,
    auth: TokenValidator,
    engine: AsyncEngine,
    embedding_holder: dict[str, EmbeddingClient | None],
) -> None:
    state.ready = False
    # ADR-0019 §8: flush the exporter before dependency teardown.
    shutdown_tracing()
    client = embedding_holder.get("client")
    if client is not None:
        await client.aclose()
    if state.rerank_client is not None:
        await state.rerank_client.aclose()
    if state.redis is not None:
        await state.redis.aclose()
    await auth.aclose()
    await engine.dispose()
    logger.info("memory service shutdown complete")


def _build_embed(
    cfg: Settings, holder: dict[str, EmbeddingClient | None]
) -> object:
    token = cfg.embedding_api_token.get_secret_value() if cfg.embedding_api_token else ""
    if not token:
        async def _noop_embed(_text: str) -> list[float]:
            await asyncio.sleep(0)
            msg = "embedding client not configured"
            raise RuntimeError(msg)

        return _noop_embed

    client = EmbeddingClient(cfg.embedding_base_url, token)
    holder["client"] = client
    return build_embedding_callable(client)


# TEI's default ``--max-client-batch-size``. The client splits at the configured
# batch size, so anything above this only works if the operator raised the server
# flag too; otherwise the server answers 413 and every search degrades silently.
_TEI_DEFAULT_CLIENT_BATCH_SIZE = 32


def _build_rerank(cfg: Settings) -> RerankClient | None:
    """Reranking is opt-in, and only meaningful on the fused hybrid window."""
    if not cfg.rerank_enabled:
        return None
    if not cfg.search_hybrid_enabled:
        logger.warning(
            "IBEX_MEMORY_RERANK_ENABLED is set but hybrid retrieval is off; "
            "reranking applies to the fused window only and will not run"
        )
        return None
    # A request carries at most min(batch size, window cap) texts, so the window cap
    # can keep a large batch size harmless.
    largest_request = min(cfg.rerank_client_batch_size, cfg.rerank_max_candidates)
    if largest_request > _TEI_DEFAULT_CLIENT_BATCH_SIZE:
        logger.warning(
            "reranking can send %d texts per request, above the TEI default "
            "--max-client-batch-size=%d; a server left at its default answers 413 "
            "and affected reranks degrade to the fused order",
            largest_request,
            _TEI_DEFAULT_CLIENT_BATCH_SIZE,
        )
    token = cfg.rerank_api_token.get_secret_value() if cfg.rerank_api_token else None
    return RerankClient(
        cfg.rerank_base_url,
        token,
        config=RerankClientConfig(
            connect_timeout=cfg.rerank_connect_timeout_ms / 1000,
            read_timeout=cfg.rerank_timeout_ms / 1000,
            max_retries=cfg.rerank_max_retries,
            client_batch_size=cfg.rerank_client_batch_size,
        ),
    )


app = create_app()
