"""asyncio gRPC ContextAssemblyService (milestone 3.5.C.6 / ADR-0071 / ADR-0096).

Registers generic handlers against ``ibex.context.v1`` message types from
``packages/proto/gen/python`` (local ``buf generate``; not committed).
``SearchMemories`` / ``RecordMemoryFeedback`` return UNIMPLEMENTED (ADR-0038).

ADR-0096 adds the missing caller boundary: a shared service token in
``x-ibex-context-service-token`` metadata, a mandatory verified
``principal_context``, selector binding, and a loopback-only bind. The token
authenticates the *caller*; it does not authorize the asserted tenant.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import signal
from dataclasses import dataclass
from typing import Any, Final

import grpc
from grpc import aio as grpc_aio
from grpc_health.v1 import health as grpc_health
from grpc_health.v1 import health_pb2, health_pb2_grpc
from pydantic import SecretStr

from app.assemble import AssembleRequest, AssemblyResult, ContextAssembler
from app.clients.directive import EmptyDirectiveLookup, RedisDirectiveLookup
from app.clients.memory import (
    CREDENTIAL_SOURCE_DB,
    CREDENTIAL_SOURCE_ENV,
    MemoryHttpClient,
    MemoryHttpConfig,
)
from app.clients.memory_credentials import (
    MemoryCredentialLookup,
    parse_memory_credentials,
    resolve_served_scope,
)
from app.config import (
    ContextSettings,
    load_process_settings,
    require_explicit_environment,
    validate_environment,
)
from app.db_memory_config import (
    _build_db_credential_runtime,
    _credential_source,
    _validate_db_memory_config,
)
from app.grpc_auth import (
    guard_handler,
    require_service_token,
    secret_value,
    validate_service_token,
)
from app.policy_config import build_policy_snapshot_verifier
from app.policy_snapshot import PolicySnapshotVerifier
from app.principal import (
    PrincipalError,
    PrincipalInvalid,
    PrincipalMismatch,
    PrincipalMissing,
    PrincipalProofInvalid,
    PrincipalProofMissing,
    VerifiedPrincipal,
    bind_selectors,
    verify_principal,
)
from app.request_mapping import _request_from_proto, _response_to_proto
from app.retrieval import ParallelRetriever

logger = logging.getLogger(__name__)

_SERVICE_NAME = "ibex.context.v1.ContextAssemblyService"
_ASSEMBLE = "AssembleContext"
_SEARCH = "SearchMemories"
_FEEDBACK = "RecordMemoryFeedback"
_SHUTDOWN_GRACE_S = 5.0
# H3: without so_reuseport a same-UID process can share the port and capture
# the caller token (ADR-0096).
_SERVER_OPTIONS: tuple[tuple[str, int], ...] = (("grpc.so_reuseport", 0),)
# Bind allow-list: IP literals only. A hostname would be resolved twice (once by
# the guard, once by gRPC), and the second lookup could answer differently.
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1"})

PRINCIPAL_REQUIRED_DETAILS = "verified principal context required"
PRINCIPAL_INVALID_DETAILS = "principal context is invalid or expired"
PRINCIPAL_PROOF_INVALID_DETAILS = "principal policy proof is required or invalid"
SELECTOR_MISMATCH_DETAILS = "request tenant does not match verified principal"

def _load_pb2():
    """Import generated protobuf module (requires ``make proto-gen`` / CI script)."""
    try:
        from ibex.context.v1 import context_pb2 as pb2
    except ImportError as exc:  # pragma: no cover - env misconfig
        msg = (
            "ibex.context.v1.context_pb2 not found — run "
            "`bash infra/scripts/context-proto-gen.sh` (or `make proto-gen`) "
            "and ensure packages/proto/gen/python is on PYTHONPATH"
        )
        raise ImportError(msg) from exc
    return pb2


class ContextAssemblyServicer:
    """RPC handlers backed by ``ContextAssembler``.

    The caller token is enforced here as well as in the registered handler
    wrapper (ADR-0096 H12): constructing the servicer directly must not create
    an unauthenticated path.
    """

    def __init__(
        self,
        assembler: ContextAssembler,
        *,
        service_token: SecretStr | str,
        policy_verifier: PolicySnapshotVerifier | None = None,
        require_policy_proof: bool = False,
    ) -> None:
        if require_policy_proof and policy_verifier is None:
            raise ValueError(
                "require_policy_proof requires a policy snapshot verifier"
            )
        self._assembler = assembler
        self._service_token = validate_service_token(service_token)
        self._policy_verifier = policy_verifier
        self._require_policy_proof = require_policy_proof
        self._pb2 = _load_pb2()

    async def assemble_context(
        self,
        request: object,
        context: grpc_aio.ServicerContext,
    ) -> object:
        await _abort_if_cancelled(context)
        await require_service_token(
            context,
            self._service_token,
            method=_ASSEMBLE,
        )
        verified = await _require_principal(
            request,
            context,
            policy_verifier=self._policy_verifier,
            require_policy_proof=self._require_policy_proof,
        )
        domain = await _parse_assemble_request(request, context, verified)
        result = await self._assemble_or_deadline(domain, context)
        await _abort_if_cancelled(context)
        return _response_to_proto(self._pb2, result)

    async def _assemble_or_deadline(
        self,
        domain: AssembleRequest,
        context: grpc_aio.ServicerContext,
    ) -> AssemblyResult:
        try:
            return await self._assembler.assemble(domain)
        except asyncio.CancelledError:
            await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, "deadline exceeded")
            raise

    async def search_memories(
        self,
        _request: object,
        context: grpc_aio.ServicerContext,
    ) -> object:
        await require_service_token(context, self._service_token, method=_SEARCH)
        return await _abort_unimplemented(context, _SEARCH)

    async def record_memory_feedback(
        self,
        _request: object,
        context: grpc_aio.ServicerContext,
    ) -> object:
        await require_service_token(context, self._service_token, method=_FEEDBACK)
        return await _abort_unimplemented(context, _FEEDBACK)


async def _abort_if_cancelled(
    context: grpc_aio.ServicerContext,
    *,
    details: str = "cancelled",
) -> None:
    if not context.cancelled():
        return
    await context.abort(grpc.StatusCode.DEADLINE_EXCEEDED, details)
    raise AssertionError("unreachable")  # pragma: no cover


async def _require_principal(
    request: object,
    context: grpc_aio.ServicerContext,
    *,
    policy_verifier: PolicySnapshotVerifier | None = None,
    require_policy_proof: bool = False,
) -> VerifiedPrincipal:
    """Verify the principal and bind the selectors before any downstream call."""
    if require_policy_proof and policy_verifier is None:
        await _abort_principal(
            context,
            PrincipalProofInvalid("policy snapshot verifier is required"),
        )
        raise AssertionError("unreachable")  # pragma: no cover
    try:
        verified = verify_principal(request, policy_verifier=policy_verifier)
        bind_selectors(request, verified)
    except PrincipalError as exc:
        await _abort_principal(context, exc)
        raise AssertionError("unreachable")  # pragma: no cover
    return verified


async def _abort_principal(
    context: grpc_aio.ServicerContext,
    exc: PrincipalError,
) -> None:
    code, details = _principal_abort(exc)
    logger.warning(
        "context_assembly_principal_rejected reason=%s detail=%s",
        exc.reason,
        details,
    )
    await context.abort(code, details)


def _principal_abort(exc: PrincipalError) -> tuple[grpc.StatusCode, str]:
    if isinstance(exc, PrincipalProofMissing):
        return grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_PROOF_INVALID_DETAILS
    if isinstance(exc, PrincipalProofInvalid):
        return grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_PROOF_INVALID_DETAILS
    if isinstance(exc, PrincipalMismatch):
        return grpc.StatusCode.PERMISSION_DENIED, SELECTOR_MISMATCH_DETAILS
    if isinstance(exc, PrincipalMissing):
        return grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_REQUIRED_DETAILS
    if isinstance(exc, PrincipalInvalid):
        return grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_INVALID_DETAILS
    return grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_INVALID_DETAILS  # pragma: no cover


async def _parse_assemble_request(
    request: object,
    context: grpc_aio.ServicerContext,
    verified: VerifiedPrincipal,
) -> AssembleRequest:
    try:
        return _request_from_proto(request, verified)
    except ValueError as exc:
        await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
        raise AssertionError("unreachable")  # pragma: no cover


async def _abort_unimplemented(
    context: grpc_aio.ServicerContext,
    method: str,
) -> object:
    await context.abort(
        grpc.StatusCode.UNIMPLEMENTED,
        f"{method} deferred — ADR-0038",
    )
    raise AssertionError("unreachable")  # pragma: no cover


def _split_host_port(addr: str) -> tuple[str, int]:
    """Parse ``host:port`` strictly; raise ``ValueError`` when malformed.

    The bind guard and gRPC's C-core parser must agree, or the guard can accept a
    string that ``add_insecure_port`` then interprets differently (for example the
    unbracketed IPv6 literal ``::1:0``). IPv6 literals must be bracketed.
    """
    host, port_text = _split_host_and_port_text(addr)
    port = _parse_bind_port(addr, port_text)
    return _normalized_host(addr, host), port


def _require_bind_shape(addr: str) -> None:
    """Reject an empty or whitespace-padded listen address."""
    if not addr:
        raise ValueError("IBEX_CONTEXT_GRPC_ADDR must be host:port")
    if addr != addr.strip():
        raise ValueError(
            "IBEX_CONTEXT_GRPC_ADDR must not have leading or trailing whitespace"
        )


def _split_host_and_port_text(addr: str) -> tuple[str, str]:
    """Validate the address shape and split off the trailing port text."""
    _require_bind_shape(addr)
    host, sep, port_text = addr.rpartition(":")
    if not sep:
        raise ValueError(f"IBEX_CONTEXT_GRPC_ADDR must be host:port, got {addr!r}")
    if not host:
        raise ValueError(f"IBEX_CONTEXT_GRPC_ADDR must be host:port, got {addr!r}")
    return host, port_text


def _parse_bind_port(addr: str, port_text: str) -> int:
    """Require an ASCII decimal port in the inclusive ``0..65535`` bind range."""
    if not port_text.isascii() or not port_text.isdigit():
        raise ValueError(
            f"IBEX_CONTEXT_GRPC_ADDR must end in a numeric port, got {addr!r}"
        )
    port = int(port_text)
    if not 0 <= port <= 65535:
        raise ValueError(f"IBEX_CONTEXT_GRPC_ADDR port out of range in {addr!r}")
    return port


def _normalized_host(addr: str, host: str) -> str:
    """Unbracket an IPv6 literal; reject mixed and bare-colon host forms."""
    if host.startswith("[") != host.endswith("]"):
        raise ValueError(f"IBEX_CONTEXT_GRPC_ADDR has a malformed IPv6 bracket: {addr!r}")
    if not host.startswith("[") and ":" in host:
        raise ValueError(
            f"IBEX_CONTEXT_GRPC_ADDR IPv6 literals must be bracketed, got {addr!r}"
        )
    return host.strip("[]").lower()


def _host_from_addr(addr: str) -> str:
    try:
        host, _port = _split_host_port(addr)
    except ValueError:
        return ""
    return host


def _is_loopback_addr(addr: str) -> bool:
    """True only for a well-formed loopback IP literal.

    ``localhost`` is deliberately excluded: it is a name, and a resolver or hosts
    file can point it at a non-loopback address. ``_require_loopback_bind``
    rejects every name outright so the bound socket cannot slip off loopback.
    """
    return _host_from_addr(addr) in _LOOPBACK_HOSTS


def _require_loopback_bind(addr: str) -> None:
    """Refuse to bind anything that is not a loopback IP literal (ADR-0096).

    The address must parse strictly and the host must be the literal
    ``127.0.0.1`` or ``::1``. Hostnames are rejected rather than resolved: a
    guard that resolved the name would still hand the original string to
    ``add_insecure_port``, which resolves it again — and a second lookup could
    return a non-loopback address and serve the plaintext caller token there.
    """
    host, _port = _split_host_port(addr)
    if host in _LOOPBACK_HOSTS:
        return
    msg = (
        "IBEX_CONTEXT_GRPC_ADDR must be a loopback IP literal "
        f"(127.0.0.1 or ::1); refusing bind {addr!r} (ADR-0096)"
    )
    raise ValueError(msg)


def _memory_token_matches(token: str, candidate: str) -> bool:
    """Whether two configured service tokens are byte-identical."""
    if not candidate:
        return False
    return hmac.compare_digest(token.encode("utf-8"), candidate.encode("utf-8"))


def _memory_tokens_collide(legacy: str, credentials) -> bool:
    """Whether a configured legacy token equals any mapped token."""
    if not credentials:
        return False
    if not legacy.strip():
        return False
    return any(_memory_token_matches(legacy, token) for token in credentials.tokens())


def _warn_mixed_memory_credentials(legacy: str, credentials) -> None:
    """Warn when a non-empty per-org map coexists with a legacy memory token."""
    if not credentials:
        return
    if not legacy.strip():
        return
    logger.warning(
        "IBEX_CONTEXT_MEMORY_CREDENTIALS is non-empty; "
        "per-org map is exact-key-only and legacy "
        "IBEX_CONTEXT_MEMORY_API_TOKEN is ignored"
    )


def _reject_reused_service_token(token: str, memory_tokens: list[str]) -> None:
    """Refuse a gRPC caller token that reuses a configured memory token."""
    for memory_token in memory_tokens:
        if _memory_token_matches(token, memory_token):
            msg = (
                "IBEX_CONTEXT_GRPC_SERVICE_TOKEN must differ from "
                "IBEX_CONTEXT_MEMORY_API_TOKEN or a configured memory credential (ADR-0096)"
            )
            raise ValueError(msg)


def _memory_token_list(legacy: str, credentials) -> list[str]:
    tokens = []
    if legacy.strip():
        tokens.append(legacy)
    tokens.extend(credentials.tokens())
    return tokens


def _startup_service_token(settings: ContextSettings) -> str:
    """Validate the configured caller token (fail closed at startup)."""
    token = validate_service_token(settings.grpc_service_token)
    source = _credential_source(settings)
    if source == CREDENTIAL_SOURCE_DB:
        _validate_db_memory_config(settings)
        return token
    legacy = secret_value(settings.memory_api_token)
    credentials = parse_memory_credentials(secret_value(settings.memory_credentials))
    resolve_served_scope(getattr(settings, "served_scopes", "") or "", credentials)
    if _memory_tokens_collide(legacy, credentials):
        raise ValueError(
            "IBEX_CONTEXT_MEMORY_API_TOKEN must differ from every "
            "IBEX_CONTEXT_MEMORY_CREDENTIALS token when both are configured"
        )
    _warn_mixed_memory_credentials(legacy, credentials)
    _reject_reused_service_token(token, _memory_token_list(legacy, credentials))
    return token


def build_server(
    assembler: ContextAssembler,
    *,
    listen_addr: str | None = None,
    settings: ContextSettings | None = None,
    health_servicer: grpc_health.HealthServicer | None = None,
) -> tuple[grpc_aio.Server, int]:
    """Create an aio server with ContextAssemblyService + health registered.

    Returns ``(server, bound_port)``. Raises ``ValueError`` when the caller
    token is missing/invalid or the bind address is not a loopback IP literal.

    The standard ``grpc.health.v1.Health`` service is registered separately
    from the token-guarded assembly RPCs, so health checks stay
    unauthenticated like the standard protocol (ADR-0096 applies only to the
    assembly surface). The caller may pass a servicer to drive its
    ``set(service, status)`` readiness across the server lifecycle.
    """
    pb2 = _load_pb2()
    cfg = settings if settings is not None else load_process_settings()
    token = _startup_service_token(cfg)
    policy_verifier = build_policy_snapshot_verifier(cfg)
    addr = listen_addr if listen_addr is not None else cfg.grpc_addr
    _require_loopback_bind(addr)
    servicer = ContextAssemblyServicer(
        assembler,
        service_token=token,
        policy_verifier=policy_verifier,
        require_policy_proof=(cfg.environment != "development"),
    )
    server = grpc_aio.server(options=_SERVER_OPTIONS)
    server.add_generic_rpc_handlers((_generic_handler(servicer, pb2, token),))
    if health_servicer is None:
        health_servicer = grpc_health.HealthServicer()
        # The servicer defaults the overall service to SERVING at construction;
        # readiness must only be advertised after ``start()``.
        health_servicer.set("", health_pb2.HealthCheckResponse.NOT_SERVING)
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    port = server.add_insecure_port(addr)
    if not port:
        msg = f"failed to bind IBEX_CONTEXT_GRPC_ADDR={addr!r}"
        raise ValueError(msg)
    return server, int(port)


@dataclass(frozen=True, slots=True)
class _UnaryRpc:
    """Registration inputs for one unary RPC (kept together for ``_unary_handler``)."""

    method: str
    behavior: Any
    token: str
    request_deserializer: Any
    response_serializer: Any


def _generic_handler(
    servicer: ContextAssemblyServicer,
    pb2: object,
    token: str,
) -> grpc.GenericRpcHandler:
    assemble = _UnaryRpc(
        method=_ASSEMBLE,
        behavior=servicer.assemble_context,
        token=token,
        request_deserializer=pb2.AssembleContextRequest.FromString,  # type: ignore[attr-defined]
        response_serializer=pb2.AssembleContextResponse.SerializeToString,  # type: ignore[attr-defined]
    )
    search = _UnaryRpc(
        method=_SEARCH,
        behavior=servicer.search_memories,
        token=token,
        request_deserializer=pb2.SearchMemoriesRequest.FromString,  # type: ignore[attr-defined]
        response_serializer=pb2.SearchMemoriesResponse.SerializeToString,  # type: ignore[attr-defined]
    )
    feedback = _UnaryRpc(
        method=_FEEDBACK,
        behavior=servicer.record_memory_feedback,
        token=token,
        request_deserializer=pb2.RecordMemoryFeedbackRequest.FromString,  # type: ignore[attr-defined]
        response_serializer=pb2.RecordMemoryFeedbackResponse.SerializeToString,  # type: ignore[attr-defined]
    )
    handlers = {
        _ASSEMBLE: _unary_handler(assemble),
        _SEARCH: _unary_handler(search),
        _FEEDBACK: _unary_handler(feedback),
    }
    return grpc.method_handlers_generic_handler(_SERVICE_NAME, handlers)


def _unary_handler(rpc: _UnaryRpc) -> grpc.RpcMethodHandler:
    guarded = guard_handler(rpc.behavior, rpc.token, method=rpc.method)
    handler = grpc.unary_unary_rpc_method_handler(
        guarded,
        request_deserializer=rpc.request_deserializer,
        response_serializer=rpc.response_serializer,
    )
    _require_unary(rpc.method, handler)
    return handler


def _require_unary(method: str, handler: grpc.RpcMethodHandler) -> None:
    """Every registered RPC must stay unary so the token guard covers it."""
    if handler.request_streaming or handler.response_streaming:
        msg = f"{method} must be registered as a unary RPC (ADR-0096)"
        raise ValueError(msg)


@dataclass(slots=True)
class AssemblyRuntime:
    """Assembler plus closable I/O clients owned by ``serve_forever``."""

    assembler: ContextAssembler
    memory: MemoryHttpClient
    redis_client: Any | None = None
    credential_store: Any | None = None

    async def start(self) -> None:
        """Start owned resources (the DB credential pool when configured)."""
        if self.credential_store is not None:
            await self.credential_store.start()

    async def aclose(self) -> None:
        try:
            await self.memory.aclose()
        finally:
            if self.credential_store is not None:
                await self.credential_store.close()
            if self.redis_client is not None:
                close = getattr(self.redis_client, "aclose", None)
                if close is not None:
                    await close()


def _build_env_memory_config(settings: ContextSettings) -> MemoryHttpConfig:
    credentials = parse_memory_credentials(
        secret_value(settings.memory_credentials)
    )
    return MemoryHttpConfig(
        base_url=settings.memory_base_url,
        token=secret_value(settings.memory_api_token),
        credentials=credentials,
        scope=resolve_served_scope(
            getattr(settings, "served_scopes", "") or "", credentials
        ),
        credential_source=CREDENTIAL_SOURCE_ENV,
    )


def _build_db_memory_config(settings: ContextSettings) -> tuple[MemoryHttpConfig, Any]:
    store, scope = _build_db_credential_runtime(settings)
    caller_token = validate_service_token(settings.grpc_service_token)
    config = MemoryHttpConfig(
        base_url=settings.memory_base_url,
        credentials=MemoryCredentialLookup.empty(),
        scope=scope,
        credential_source=CREDENTIAL_SOURCE_DB,
        credential_store=store,
        forbidden_tokens=(caller_token,),
    )
    return config, store


def build_runtime_from_settings(settings: ContextSettings) -> AssemblyRuntime:
    """Wire HTTP memory + optional Redis directive; caller must ``aclose``.

    The returned runtime owns an unstarted credential store in db source mode;
    ``serve_forever`` calls ``await runtime.start()`` before serving and
    ``await runtime.aclose()`` on shutdown. Callers driving the runtime directly
    must do the same.
    """
    if not settings.memory_base_url.strip():
        msg = "IBEX_CONTEXT_MEMORY_BASE_URL / MEMORY_BASE_URL is required"
        raise ValueError(msg)
    credential_store: Any | None = None
    if _credential_source(settings) == CREDENTIAL_SOURCE_DB:
        memory_config, credential_store = _build_db_memory_config(settings)
    else:
        memory_config = _build_env_memory_config(settings)
    memory = MemoryHttpClient(memory_config)
    redis_client: Any | None = None
    directive: EmptyDirectiveLookup | RedisDirectiveLookup = EmptyDirectiveLookup()
    if settings.redis_url.strip():
        import redis.asyncio as redis_async

        redis_client = redis_async.from_url(settings.redis_url)
        directive = RedisDirectiveLookup(redis_client)
    retriever = ParallelRetriever(
        settings=settings,
        memory=memory,
        directive=directive,
    )
    return AssemblyRuntime(
        assembler=ContextAssembler(settings=settings, retriever=retriever),
        memory=memory,
        redis_client=redis_client,
        credential_store=credential_store,
    )


def build_assembler_from_settings(settings: ContextSettings) -> ContextAssembler:
    """Wire HTTP memory + optional Redis directive from settings."""
    return build_runtime_from_settings(settings).assembler


async def serve_forever(settings: ContextSettings | None = None) -> None:
    """Entrypoint: build dependencies, start server, wait for termination."""
    if settings is None:
        cfg = load_process_settings()
    else:
        cfg = settings
        validate_environment(getattr(cfg, "environment", None))
    # Fail closed on invalid policy configuration before wiring runtime/listener.
    build_policy_snapshot_verifier(cfg)
    runtime = build_runtime_from_settings(cfg)
    loop = asyncio.get_running_loop()
    shutdown = asyncio.Event()
    server: grpc_aio.Server | None = None
    health_servicer: grpc_health.HealthServicer | None = None
    try:
        # Start the credential pool (DB source) before binding or serving; a
        # failed login assertion fails startup with no listener created.
        await runtime.start()
        server, _port, health_servicer = await _start_listening(runtime, cfg)
        _install_shutdown_signals(loop, shutdown)
        await _run_until_shutdown(server, shutdown)
    finally:
        await _shutdown_runtime(loop, server, runtime, health_servicer)


async def _start_listening(
    runtime: AssemblyRuntime,
    cfg: ContextSettings,
) -> tuple[grpc_aio.Server, int, grpc_health.HealthServicer]:
    health_servicer = grpc_health.HealthServicer()
    health_servicer.set("", health_pb2.HealthCheckResponse.NOT_SERVING)
    server, port = build_server(
        runtime.assembler,
        settings=cfg,
        health_servicer=health_servicer,
    )
    await server.start()
    # Readiness only after the server accepts connections. grpc-health-checking
    # exposes ``set(service, status)`` rather than a ``set_serving()`` helper.
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    logger.info(
        "context_assembly_grpc_listening addr=%s port=%s retrieval_wall_ms=%s",
        cfg.grpc_addr,
        port,
        cfg.retrieval_wall_ms,
    )
    return server, port, health_servicer


async def _shutdown_runtime(
    loop: asyncio.AbstractEventLoop,
    server: grpc_aio.Server | None,
    runtime: AssemblyRuntime,
    health_servicer: grpc_health.HealthServicer | None = None,
) -> None:
    _clear_shutdown_signals(loop)
    # Report NOT_SERVING before draining so callers stop routing to this node.
    if health_servicer is not None:
        health_servicer.set("", health_pb2.HealthCheckResponse.NOT_SERVING)
    if server is not None:
        await server.stop(grace=_SHUTDOWN_GRACE_S)
    await runtime.aclose()


def _install_shutdown_signals(loop: asyncio.AbstractEventLoop, shutdown: asyncio.Event) -> None:
    def _request_shutdown() -> None:
        shutdown.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except RuntimeError:  # pragma: no cover - platform (covers NotImplementedError)
            pass


def _clear_shutdown_signals(loop: asyncio.AbstractEventLoop) -> None:
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.remove_signal_handler(sig)
        except RuntimeError:  # pragma: no cover - platform
            pass


async def _run_until_shutdown(
    server: grpc_aio.Server,
    shutdown: asyncio.Event,
) -> None:
    wait_termination = asyncio.create_task(server.wait_for_termination())
    wait_signal = asyncio.create_task(shutdown.wait())
    done, pending = await asyncio.wait(
        {wait_termination, wait_signal},
        return_when=asyncio.FIRST_COMPLETED,
    )
    await _stop_server_on_signal(server, wait_termination, wait_signal, done)
    await _cancel_tasks(pending)
    if wait_termination in done:
        await wait_termination


async def _stop_server_on_signal(
    server: grpc_aio.Server,
    wait_termination: asyncio.Task[Any],
    wait_signal: asyncio.Task[Any],
    done: set[asyncio.Task[Any]],
) -> None:
    if wait_signal not in done:
        return
    if wait_termination.done():
        return
    await server.stop(grace=_SHUTDOWN_GRACE_S)


async def _cancel_tasks(tasks: set[asyncio.Task[Any]]) -> None:
    for task in tasks:
        task.cancel()
    if not tasks:
        return
    # Absorb cancel outcomes without catching CancelledError (python:S7497).
    await asyncio.gather(*tasks, return_exceptions=True)


def main() -> None:
    require_explicit_environment()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve_forever())


if __name__ == "__main__":  # pragma: no cover - exercised via python -m app
    main()
