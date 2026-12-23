"""FastAPI host for the IBEX management API (m4.A.1 + m4.A.2 + 4.P.0)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from apierror_py import BodyLimitMiddleware
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from ibex_idempotency import PostgresIdempotencyLedger
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from app.auth.client import GRPCTokenValidator, TokenValidator
from app.budget_publish import (
    BudgetPublisher,
    NoopBudgetPublisher,
    RedisBudgetPublisher,
)
from app.config import Settings, get_settings
from app.db import assert_capability_login, create_engine, create_session_factory
from app.drain import DrainState
from app.errors import (
    ApiError,
    api_error_handler,
    http_exception_handler,
    request_validation_error_handler,
    unhandled_error_handler,
)
from app.http_metrics import HTTPMetricsMiddleware
from app.idempotency import IDEMPOTENCY_HEADER, REPLAYED_HEADER
from app.logutil import install_request_id_log_filter, request_id_for_log
from app.middleware.csrf import CSRFMiddleware
from app.middleware.deprecations import (
    DeprecationHeaders,
    DeprecationHeadersMiddleware,
    load_deprecation_headers,
)
from app.middleware.forwarded_scheme import ForwardedSchemeMiddleware
from app.middleware.login_rate_limit import LoginRateLimitMiddleware
from app.middleware.request_id import RequestIdMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.model_policy_publish import (
    ModelPolicyPublisher,
    NoopModelPolicyPublisher,
    RedisModelPolicyPublisher,
)
from app.probes import probe_router
from app.rate_limit import RateLimiter, build_rate_limiter
from app.rate_limit_publish import (
    NoopRateLimitConfigPublisher,
    RateLimitConfigPublisher,
    RedisRateLimitConfigPublisher,
    RedisRateLimitCounter,
)
from app.request_body_limits import build_body_limit_config
from app.revocation_publish import (
    NoopOrgSuspendPublisher,
    OrgSuspendPublisher,
    RedisOrgSuspendPublisher,
    TokenRevocationPublisher,
)
from app.routers.agents import router as agents_router
from app.routers.billing import router as billing_router
from app.routers.capture_policies import router as capture_policies_router
from app.routers.legal_holds import router as legal_holds_router
from app.routers.model_policies import router as model_policies_router
from app.routers.operator_agents import router as operator_agents_router
from app.routers.operator_directives import router as operator_directives_router
from app.routers.operator_events import router as operator_events_router
from app.routers.operator_evidence import router as operator_evidence_router
from app.routers.operator_evidence_deletions import router as operator_evidence_deletions_router
from app.routers.operator_memories import router as operator_memories_router
from app.routers.operator_overview import router as operator_overview_router
from app.routers.operator_sessions import router as operator_sessions_router
from app.routers.operator_timeseries import router as operator_timeseries_router
from app.routers.operator_traces import router as operator_traces_router
from app.routers.organizations import router as organizations_router
from app.routers.platform import router as platform_router
from app.routers.providers import router as providers_router
from app.routers.rate_limits import router as rate_limits_router
from app.routers.session import router as session_router
from app.routers.step_up import router as step_up_router
from app.routers.tenant import router as tenant_router
from app.routers.tokens import router as tokens_router
from app.routers.usage_query import router as usage_query_router
from app.routers.users import router as users_router
from app.sse.operator_events import OperatorSSEHub, redis_fan_in_loop

logger = logging.getLogger(__name__)
install_request_id_log_filter(logger)


@dataclass
class ApiRuntimeOverrides:
    """Optional test/runtime wiring for revokers, publishers, and enqueue hooks."""

    token_revoker: object | None = None
    token_manager: object | None = None
    provider_credential_manager: object | None = None
    org_suspend_publisher: OrgSuspendPublisher | None = None
    token_revocation_publisher: TokenRevocationPublisher | None = None
    rate_limit_config_publisher: RateLimitConfigPublisher | None = None
    rate_limit_counter: RedisRateLimitCounter | None = None
    rate_limiter: RateLimiter | None = None
    model_policy_publisher: ModelPolicyPublisher | None = None
    budget_publisher: BudgetPublisher | None = None
    enqueue_org_deletion: Callable[[str, str], None] | None = None
    # Durable request-idempotency ledger for agent management mutations.
    # Tests inject a fake; production builds it from the API session factory.
    idempotency_ledger: PostgresIdempotencyLedger | None = None
    # Test/runtime wiring for the deprecation emitter: both default to the committed
    # ``engineering/architecture-v2/contracts/`` files. A test points them at a temporary
    # record so the committed one is never mutated.
    deprecation_record: Path | None = None
    deprecation_registry: Path | None = None


@dataclass
class ApiAppState:
    ready: bool = True
    ready_error: str | None = None
    settings: Settings | None = field(default=None, repr=False)
    engine: AsyncEngine | None = field(default=None, repr=False)
    session_factory: async_sessionmaker[AsyncSession] | None = field(default=None, repr=False)
    validator: TokenValidator | None = field(default=None, repr=False)
    token_revoker: object | None = field(default=None, repr=False)
    token_manager: object | None = field(default=None, repr=False)
    provider_credential_manager: object | None = field(default=None, repr=False)
    org_suspend_publisher: OrgSuspendPublisher | None = field(default=None, repr=False)
    token_revocation_publisher: TokenRevocationPublisher | None = field(default=None, repr=False)
    rate_limit_config_publisher: RateLimitConfigPublisher | None = field(default=None, repr=False)
    rate_limit_counter: RedisRateLimitCounter | None = field(default=None, repr=False)
    rate_limiter: RateLimiter | None = field(default=None, repr=False)
    model_policy_publisher: ModelPolicyPublisher | None = field(default=None, repr=False)
    budget_publisher: BudgetPublisher | None = field(default=None, repr=False)
    enqueue_org_deletion: Callable[[str, str], None] | None = field(default=None, repr=False)
    idempotency_ledger: PostgresIdempotencyLedger | None = field(default=None, repr=False)
    # Dedicated pool for the ledger: claims are short, while a request holds a
    # connection from ``engine`` for its whole lifetime.
    idempotency_ledger_engine: AsyncEngine | None = field(default=None, repr=False)
    drain: DrainState = field(default_factory=DrainState)
    operator_sse_hub: OperatorSSEHub | None = field(default=None, repr=False)
    _redis_fan_in_task: asyncio.Task[None] | None = field(default=None, repr=False)
    _redis_fan_in_stop: asyncio.Event | None = field(default=None, repr=False)


def create_app(
    *,
    settings: Settings | None = None,
    validator: TokenValidator | None = None,
    runtime: ApiRuntimeOverrides | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    hooks = runtime or ApiRuntimeOverrides()
    state = ApiAppState(
        settings=cfg,
        token_revoker=hooks.token_revoker,
        token_manager=hooks.token_manager,
        provider_credential_manager=hooks.provider_credential_manager,
        org_suspend_publisher=hooks.org_suspend_publisher,
        token_revocation_publisher=hooks.token_revocation_publisher,
        rate_limit_config_publisher=hooks.rate_limit_config_publisher,
        rate_limit_counter=hooks.rate_limit_counter,
        rate_limiter=hooks.rate_limiter,
        model_policy_publisher=hooks.model_policy_publisher,
        budget_publisher=hooks.budget_publisher,
        enqueue_org_deletion=hooks.enqueue_org_deletion,
        idempotency_ledger=hooks.idempotency_ledger,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        async with _api_service_lifespan(state, cfg, validator):
            yield

    hub = OperatorSSEHub(settings=cfg, drain=state.drain)
    state.operator_sse_hub = hub

    application = FastAPI(
        title="IBEX Management API",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.api = state
    application.state.settings = cfg
    application.state.operator_sse_hub = hub
    application.add_exception_handler(ApiError, api_error_handler)
    application.add_exception_handler(RequestValidationError, request_validation_error_handler)
    application.add_exception_handler(StarletteHTTPException, http_exception_handler)
    application.add_exception_handler(Exception, unhandled_error_handler)
    _mount_routers(application)
    _mount_middleware(
        application,
        cfg,
        # Read once, here: uvicorn constructs the app once per process, and the middleware
        # never touches the record per request. An untrusted record yields an empty map.
        load_deprecation_headers(hooks.deprecation_record, hooks.deprecation_registry),
    )
    return application


def _mount_routers(application: FastAPI) -> None:
    for router in (
        probe_router,
        tenant_router,
        organizations_router,
        users_router,
        agents_router,
        tokens_router,
        providers_router,
        rate_limits_router,
        model_policies_router,
        billing_router,
        usage_query_router,
        legal_holds_router,
        capture_policies_router,
        session_router,
        step_up_router,
        operator_events_router,
        operator_evidence_router,
        operator_evidence_deletions_router,
        operator_directives_router,
        operator_agents_router,
        operator_memories_router,
        operator_sessions_router,
        operator_overview_router,
        operator_timeseries_router,
        operator_traces_router,
        platform_router,
    ):
        application.include_router(router)


def _mount_middleware(
    application: FastAPI,
    cfg: Settings,
    deprecations: DeprecationHeaders,
) -> None:
    # Middleware: last added = outermost. CORS must be outermost (Sonar/FastAPI).
    # CSRF is pure ASGI so RequestId contextvars remain visible to handlers.
    # The deprecation emitter sits closest to the router, where the matched route is
    # already in the scope, and is mounted only when the record produces a route: with
    # today's empty record the stack is byte-for-byte what it was before this middleware.
    if deprecations.routes:
        application.add_middleware(DeprecationHeadersMiddleware, routes=deprecations.routes)
    application.add_middleware(BodyLimitMiddleware, config=build_body_limit_config(cfg))
    application.add_middleware(
        LoginRateLimitMiddleware,
        state=application.state.api,
    )
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(HTTPMetricsMiddleware)
    application.add_middleware(CSRFMiddleware, settings=cfg)
    application.add_middleware(RequestIdMiddleware)
    application.add_middleware(ForwardedSchemeMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Request-ID",
            "X-CSRF-Token",
            # The org-deletion step-up proof. A browser names every non-simple
            # header in its preflight, so leaving this out rejects the DELETE
            # before the handler can ask for the proof.
            "X-IBEX-Step-Up",
            # An idempotent mutation names its key in this header.
            IDEMPOTENCY_HEADER,
            "Last-Event-ID",
            "Accept",
        ],
        expose_headers=[
            "X-Request-ID",
            "X-IBEX-Drain",
            "Deprecation",
            "Sunset",
            "Retry-After",
            # Set on a replayed idempotent response.
            REPLAYED_HEADER,
        ],
        max_age=600,
    )


def _mark_not_ready(state: ApiAppState, message: str) -> None:
    state.ready = False
    state.ready_error = message
    logger.error("api not ready: %s request_id=%s", message, request_id_for_log())


def _wire_runtime_defaults(state: ApiAppState, cfg: Settings) -> None:
    _wire_auth_clients(state, cfg)
    _wire_publishers(state, cfg)
    _wire_rate_limiter(state, cfg)
    if state.enqueue_org_deletion is None:
        from app.services.organizations import unconfigured_org_deletion_enqueue

        state.enqueue_org_deletion = (
            _make_celery_enqueue(cfg.celery_broker_url)
            if cfg.celery_broker_url
            else unconfigured_org_deletion_enqueue
        )


def _auth_timeout_seconds(cfg: Settings) -> float:
    """Auth call deadline, floored so a real Argon2id verify can finish.

    The configured value is a readiness-shaped budget (50 ms by default);
    a PAT validation is given 200 ms so the verify can finish instead of
    failing closed with DEADLINE_EXCEEDED and returning 503. The floor is
    headroom above the verify itself and also covers the revoker,
    token-manager, and provider-credential RPCs wired here.
    """
    return max(cfg.auth_timeout_ms / 1000.0, 0.2)


def _wire_auth_clients(state: ApiAppState, cfg: Settings) -> None:
    timeout = _auth_timeout_seconds(cfg)
    if state.token_revoker is None:
        from authclient.revoke import GRPCTokenRevoker

        state.token_revoker = GRPCTokenRevoker(
            cfg.auth_grpc_addr,
            timeout_seconds=timeout,
            ca_file=cfg.auth_grpc_ca_file,
        )
    if state.token_manager is None:
        from authclient.tokens import GRPCTokenManager

        state.token_manager = GRPCTokenManager(
            cfg.auth_grpc_addr,
            timeout_seconds=timeout,
            ca_file=cfg.auth_grpc_ca_file,
        )
    if state.provider_credential_manager is None:
        from authclient.provider_credentials import GRPCProviderCredentialManager

        state.provider_credential_manager = GRPCProviderCredentialManager(
            cfg.auth_grpc_addr, timeout_seconds=timeout, ca_file=cfg.auth_grpc_ca_file
        )


def _wire_publishers(state: ApiAppState, cfg: Settings) -> None:
    if state.org_suspend_publisher is None:
        state.org_suspend_publisher = (
            RedisOrgSuspendPublisher(cfg.redis_url)
            if cfg.redis_url
            else NoopOrgSuspendPublisher()
        )
    if state.token_revocation_publisher is None:
        publisher = state.org_suspend_publisher
        state.token_revocation_publisher = (
            publisher
            if isinstance(publisher, TokenRevocationPublisher)
            else NoopOrgSuspendPublisher()
        )
    if state.rate_limit_config_publisher is None:
        state.rate_limit_config_publisher = (
            RedisRateLimitConfigPublisher(cfg.redis_url)
            if cfg.redis_url
            else NoopRateLimitConfigPublisher()
        )
    if state.rate_limit_counter is None:
        state.rate_limit_counter = RedisRateLimitCounter(cfg.redis_url)
    if state.model_policy_publisher is None:
        state.model_policy_publisher = (
            RedisModelPolicyPublisher(cfg.redis_url)
            if cfg.redis_url
            else NoopModelPolicyPublisher()
        )
    if state.budget_publisher is None:
        state.budget_publisher = (
            RedisBudgetPublisher(cfg.redis_url)
            if cfg.redis_url
            else NoopBudgetPublisher()
        )


def _wire_rate_limiter(state: ApiAppState, cfg: Settings) -> None:
    if state.rate_limiter is None:
        state.rate_limiter = build_rate_limiter(cfg)


async def _aclose_optional(obj: object | None) -> None:
    if obj is None:
        return
    closer = getattr(obj, "aclose", None)
    if closer is not None:
        await closer()


async def _close_runtime(state: ApiAppState, auth: TokenValidator) -> None:
    state.drain.begin_drain()
    timeout = (
        state.settings.shutdown_timeout_seconds
        if state.settings is not None
        else 30
    )
    if state.operator_sse_hub is not None:
        await state.operator_sse_hub.close_all()
    await state.drain.wait_sse_drain(float(timeout))
    if state._redis_fan_in_stop is not None:
        state._redis_fan_in_stop.set()
    if state._redis_fan_in_task is not None:
        state._redis_fan_in_task.cancel()
        try:
            await asyncio.wait_for(state._redis_fan_in_task, timeout=2.0)
        except (TimeoutError, asyncio.CancelledError):
            pass
    await auth.aclose()
    for obj in (
        state.token_revoker,
        state.token_manager,
        state.provider_credential_manager,
        state.org_suspend_publisher,
        state.token_revocation_publisher,
        state.rate_limit_config_publisher,
        state.rate_limit_counter,
        state.rate_limiter,
        state.model_policy_publisher,
        state.budget_publisher,
    ):
        await _aclose_optional(obj)
    if state.idempotency_ledger_engine is not None:
        await state.idempotency_ledger_engine.dispose()
    if state.engine is not None:
        await state.engine.dispose()
        logger.info("api service stopped request_id=%s", request_id_for_log())


async def _startup_database(
    state: ApiAppState,
    cfg: Settings,
    auth: TokenValidator,
) -> None:
    if not cfg.database_url:
        _mark_not_ready(state, "IBEX_API_DATABASE_URL not set")
        return
    engine = create_engine(cfg)
    state.engine = engine
    state.session_factory = create_session_factory(engine)
    if state.idempotency_ledger is None:
        # The ledger gets its own pool. A request holds one connection from
        # ``engine`` for its whole lifetime (the auth role read opens the
        # request session), so a claim checking out a second connection from
        # that same pool can deadlock at full occupancy: every request holds one
        # and waits for another. Claims are short, so a separate pool serves
        # them without sharing that wait. The ledger still pins its own
        # org-scoped session (ibex_app + org GUC) per claim.
        ledger_engine = create_engine(cfg)
        state.idempotency_ledger_engine = ledger_engine
        state.idempotency_ledger = PostgresIdempotencyLedger(
            create_session_factory(ledger_engine)
        )
    await _refresh_readiness(state, auth=auth, engine=engine)
    if state.ready:
        # A wrong login starts silently and re-enables the RLS bypass the
        # tenancy guarantee rests on, so it fails startup rather than the first
        # request. Gated on readiness: an unreachable database stays a
        # not-ready state, not a crash loop.
        await assert_capability_login(engine)


def _start_redis_fan_in(state: ApiAppState, cfg: Settings) -> None:
    if not cfg.redis_url or state.operator_sse_hub is None:
        return
    stop = asyncio.Event()
    state._redis_fan_in_stop = stop
    state._redis_fan_in_task = asyncio.create_task(
        redis_fan_in_loop(
            state.operator_sse_hub,
            redis_url=cfg.redis_url,
            channel=cfg.operator_events_channel,
            stop=stop,
        ),
        name="operator-sse-redis-fan-in",
    )


@asynccontextmanager
async def _api_service_lifespan(
    state: ApiAppState,
    cfg: Settings,
    validator: TokenValidator | None,
) -> AsyncGenerator[None, None]:
    logger.info("api service starting port=%s request_id=%s", cfg.port, request_id_for_log())
    auth = validator or GRPCTokenValidator(
        cfg.auth_grpc_addr,
        timeout_seconds=_auth_timeout_seconds(cfg),
        ca_file=cfg.auth_grpc_ca_file,
    )
    state.validator = auth
    _wire_runtime_defaults(state, cfg)
    # Drain begins in _close_runtime on lifespan exit (uvicorn SIGTERM) —
    # do not replace the server's SIGTERM handler via add_signal_handler.
    try:
        await _startup_database(state, cfg, auth)
        _start_redis_fan_in(state, cfg)
        yield
    finally:
        await _close_runtime(state, auth)


def _make_celery_enqueue(broker_url: str) -> Callable[[str, str], None]:
    from celery import Celery

    client = Celery("ibex-api", broker=broker_url)

    def _enqueue(job_id: str, org_id: str) -> None:
        client.send_task(
            "ibex.worker.org.delete_organization",
            args=[job_id, org_id],
            queue="maintenance",
        )

    return _enqueue


async def _refresh_readiness(
    state: ApiAppState,
    *,
    auth: TokenValidator,
    engine: AsyncEngine,
) -> None:
    if not await auth.ready():
        _mark_not_ready(state, "auth gRPC not reachable")
        return
    if not await _postgres_ready(engine):
        _mark_not_ready(state, "database not reachable")
        return
    state.ready = True
    state.ready_error = None


async def _postgres_ready(engine: AsyncEngine) -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


app = create_app()
