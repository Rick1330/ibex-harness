"""Internal Starlette surface for extraction enqueue (ADR-0072)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from ibex_idempotency import (
    KIND_TERMINAL_FAILED,
    HeartbeatOptions,
    LeaseHeartbeat,
    start_lease_heartbeat,
)
from redis.exceptions import RedisError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from app.config import Settings, get_settings
from app.db import app_org_scope, app_probe_scope, create_engine, create_session_factory
from app.extraction.batch import TurnPayload, parse_turns
from app.idempotency_ledger import (
    CanonicalizationError,
    ClaimOutcome,
    ClaimPrincipal,
    ClaimRequest,
    PostgresIdempotencyLedger,
    fingerprint_enqueue,
)
from app.task_names import TASK_EXTRACT_SESSION_MEMORIES
from app.tasks.extraction import extract_session_memories

logger = logging.getLogger(__name__)

# Slightly above MAX_BATCH_CONTENT_BYTES to allow JSON framing.
MAX_ENQUEUE_BODY_BYTES = 600_000
_DISPATCH_CONCURRENCY = 32

# Tenant claim minted by the proxy (S01). The static bearer is transport auth; the
# claim authorizes *which* tenant this request may act for.
CLAIM_HEADER = "x-ibex-claim"
_CLAIM_VERSION = "v1"
_CLAIM_PARTS = 7
# Tolerated clock skew between the proxy and this worker, applied to expiry only.
_CLAIM_SKEW_SECONDS = 5

_enqueue_started = False
_enqueue_lock = threading.Lock()
_dispatch_sem = threading.Semaphore(_DISPATCH_CONCURRENCY)


class DispatchBusyError(RuntimeError):
    """Raised when enqueue dispatch concurrency is exhausted."""


@dataclass(frozen=True, slots=True)
class _Claim:
    """A verified tenant claim: the ids the worker is allowed to act for."""

    org_id: str
    agent_id: str
    session_id: str
    jti: str
    expires_at: int


@dataclass(frozen=True, slots=True)
class _ValidatedEnqueue:
    kwargs: dict[str, Any]
    idempotency_key: str
    ledger: Any
    claim: _Claim


@dataclass(frozen=True, slots=True)
class _EnqueueDispatchContext:
    """Inputs for the dispatch-then-finalize step of a keyed enqueue."""

    request: Request
    ledger: Any
    kwargs: dict[str, Any]
    outcome: ClaimOutcome
    heartbeat: LeaseHeartbeat | None = None


def _bearer_matches(provided: str, expected: str) -> bool:
    if not expected:
        return False
    a = provided.encode("utf-8")
    b = expected.encode("utf-8")
    if len(a) != len(b):
        return False
    return hmac.compare_digest(a, b)


def _parse_uuid(raw: object, field: str) -> UUID:
    if raw is None:
        raise ValueError(f"{field} is required")
    try:
        return UUID(str(raw))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a UUID") from exc


def _enqueue_token(settings: Settings) -> str:
    token = getattr(settings, "enqueue_api_token", None)
    if token is None:
        return ""
    return token.get_secret_value().strip()


def _enqueue_claim_key(settings: Settings) -> str:
    key = getattr(settings, "enqueue_claim_key", None)
    if key is None:
        return ""
    return key.get_secret_value().strip()


def _claim_key_error(settings: Settings) -> str | None:
    """Return a fixed reason when the bearer or claim key is unusable, else None."""
    token = _enqueue_token(settings)
    claim_key = _enqueue_claim_key(settings)
    if not token:
        return "missing_IBEX_WORKER_ENQUEUE_API_TOKEN"
    if not claim_key:
        return "missing_IBEX_WORKER_ENQUEUE_CLAIM_KEY"
    if hmac.compare_digest(token.encode("utf-8"), claim_key.encode("utf-8")):
        return "IBEX_WORKER_ENQUEUE_CLAIM_KEY_matches_api_token"
    return None


def _claim_secret(settings: Settings) -> str:
    if _claim_key_error(settings) is not None:
        return ""
    return _enqueue_claim_key(settings)


def _claim_mac(secret: str, payload: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _claim_denied(reason: str) -> JSONResponse:
    return JSONResponse({"error": reason}, status_code=403)


def _split_claim(raw: str) -> tuple[str, ...] | None:
    """Split the claim into its fields, or ``None`` when it is not v1-shaped."""
    parts = raw.split(":")
    if len(parts) != _CLAIM_PARTS or parts[0] != _CLAIM_VERSION:
        return None
    return parts


def _claim_mac_matches(parts: tuple[str, ...], secret: str) -> bool:
    """Compare the claim's MAC against the HMAC of everything before it."""
    payload = ":".join(parts[: _CLAIM_PARTS - 1])
    return hmac.compare_digest(_claim_mac(secret, payload), parts[-1].lower())


def _claim_expires_at(parts: tuple[str, ...]) -> int | None:
    """Parse the claim's expiry, or ``None`` when it is not an integer."""
    try:
        return int(parts[_CLAIM_PARTS - 2])
    except ValueError:
        return None


def _claim_from_parts(parts: tuple[str, ...], expires_at: int) -> _Claim:
    return _Claim(
        org_id=parts[1],
        agent_id=parts[2],
        session_id=parts[3],
        jti=parts[4],
        expires_at=expires_at,
    )


def _parse_claim(raw: str, secret: str) -> _Claim | JSONResponse:
    """Turn a claim header into its ids, or the denial that refuses it."""
    parts = _split_claim(raw)
    if parts is None or not _claim_mac_matches(parts, secret):
        return _claim_denied("claim_invalid")
    expires_at = _claim_expires_at(parts)
    if expires_at is None:
        return _claim_denied("claim_invalid")
    if expires_at + _CLAIM_SKEW_SECONDS < int(time.time()):
        return _claim_denied("claim_expired")
    return _claim_from_parts(parts, expires_at)


def _claim_scope_error(claim: _Claim, kwargs: dict[str, Any]) -> JSONResponse | None:
    """Refuse a claim that names a different (org, agent, session) than the body."""
    for field, claimed in (
        ("org_id", claim.org_id),
        ("agent_id", claim.agent_id),
        ("session_id", claim.session_id),
    ):
        if claimed != kwargs[field]:
            return _claim_denied("claim_scope_mismatch")
    return None


def _verify_claim(
    request: Request, settings: Settings, kwargs: dict[str, Any]
) -> _Claim | JSONResponse:
    """Verify the proxy's tenant claim and bind it to the request body (S01).

    The claim is ``v1:<org_id>:<agent_id>:<session_id>:<jti>:<exp>:<mac_hex>``
    with ``mac_hex`` the HMAC-SHA256, under ``IBEX_WORKER_ENQUEUE_CLAIM_KEY``, of
    everything before it. A symmetric key is acceptable here: the worker already
    reads every tenant's rows, so the claim is not a capability it lacks — it is
    proof that the proxy, which did authenticate the caller, named this tenant.
    Without it the static bearer would let any token holder act for any tenant.

    The claim key is distinct from the bearer (``IBEX_WORKER_ENQUEUE_API_TOKEN``),
    so a leaked bearer alone cannot forge a claim. Missing, blank, or
    bearer-equal claim-key configuration fails closed and refuses the claim.

    The claim is bounded in time (``exp``) rather than single-use. A replay store
    would need new durable state for no extra protection: a replayed claim can
    only re-assert the same (org, agent, session) tuple, and the worker already
    dedupes that tuple by Idempotency-Key.

    Rotation contract: exactly one claim key is active and there is no grace
    period. Proxy and worker must switch to the new key together; a claim signed
    with the previous key is rejected.
    """
    secret = _claim_secret(settings)
    if not secret:
        return _claim_denied("claim_invalid")
    raw = (request.headers.get(CLAIM_HEADER) or "").strip()
    if not raw:
        return _claim_denied("claim_required")
    claim = _parse_claim(raw, secret)
    if isinstance(claim, JSONResponse):
        return claim
    scope_error = _claim_scope_error(claim, kwargs)
    if scope_error is not None:
        return scope_error
    return claim


def _authorize(request: Request, settings: Settings) -> JSONResponse | None:
    expected = ""
    if settings.enqueue_api_token is not None:
        expected = settings.enqueue_api_token.get_secret_value()
    auth = request.headers.get("authorization") or ""
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not _bearer_matches(token.strip(), expected):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return None


def health(_request: Request) -> Response:
    return JSONResponse({"status": "ok"})


async def ready(request: Request) -> Response:
    """Report readiness only when auth, PostgreSQL ledger, and Redis are available."""
    settings: Settings = request.app.state.settings
    if not _enqueue_auth_ready(settings):
        return JSONResponse({"status": "not_ready"}, status_code=503)
    ledger = getattr(request.app.state, "ledger", None)
    if ledger is None:
        return JSONResponse({"status": "not_ready"}, status_code=503)
    try:
        await asyncio.wait_for(ledger.ping(), timeout=0.5)
    except Exception:
        logger.exception("worker_enqueue_database_not_ready")
        return JSONResponse({"status": "not_ready"}, status_code=503)
    broker_url = _broker_url(settings)
    if not broker_url:
        return JSONResponse({"status": "not_ready"}, status_code=503)
    return await _ping_broker(broker_url)


def _enqueue_auth_ready(settings: Settings) -> bool:
    return _claim_key_error(settings) is None


def _broker_url(settings: Settings) -> str | None:
    resolved = getattr(settings, "resolved_broker_url", None)
    if isinstance(resolved, str) and resolved.strip():
        return resolved
    redis_url = getattr(settings, "redis_url", None)
    if isinstance(redis_url, str) and redis_url.strip():
        return redis_url
    return None


async def _ping_broker(broker_url: str) -> Response:
    client = None
    try:
        from redis.asyncio import Redis

        client = Redis.from_url(broker_url, socket_timeout=0.5)
        await asyncio.wait_for(client.ping(), timeout=0.5)
    except (RedisError, OSError):
        return JSONResponse({"status": "not_ready"}, status_code=503)
    finally:
        if client is not None:
            await client.aclose()
    return JSONResponse({"status": "ready", "service": "worker"})


def _turns_kwargs(turns: list[TurnPayload]) -> list[dict[str, Any]]:
    return [{"turn_index": t.turn_index, "role": t.role, "content": t.content} for t in turns]


def _parse_enqueue_body(payload: object) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise TypeError("invalid_json")
    org_id = _parse_uuid(payload.get("org_id"), "org_id")
    agent_id = _parse_uuid(payload.get("agent_id"), "agent_id")
    session_id = _parse_uuid(payload.get("session_id"), "session_id")
    turns = parse_turns(payload.get("turns"))
    return {
        "org_id": str(org_id),
        "agent_id": str(agent_id),
        "session_id": str(session_id),
        "turns": _turns_kwargs(turns),
    }


def _check_content_length(request: Request) -> None:
    raw = request.headers.get("content-length")
    if raw is None:
        return
    try:
        length = int(raw)
    except ValueError as exc:
        raise ValueError("invalid_content_length") from exc
    if length > MAX_ENQUEUE_BODY_BYTES:
        raise ValueError("payload_too_large")


async def _read_json_limited(request: Request) -> object:
    _check_content_length(request)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_ENQUEUE_BODY_BYTES:
            raise ValueError("payload_too_large")
    if not body:
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError("invalid_json") from exc


def _dispatch_extract(request: Request, kwargs: dict[str, Any]) -> str:
    apply_async = getattr(request.app.state, "apply_async", None)
    if apply_async is None:
        result = extract_session_memories.apply_async(kwargs=kwargs)
    else:
        result = apply_async(kwargs)
    return str(getattr(result, "id", None) or result)


async def _dispatch_extract_bounded(request: Request, kwargs: dict[str, Any]) -> str:
    if not _dispatch_sem.acquire(blocking=False):
        raise DispatchBusyError("dispatch_busy")
    try:
        return await asyncio.to_thread(_dispatch_extract, request, kwargs)
    finally:
        _dispatch_sem.release()


def _bad_request(exc: Exception) -> JSONResponse:
    msg = str(exc)
    if msg in {"invalid_json", "payload_too_large", "invalid_content_length"}:
        return JSONResponse({"error": msg}, status_code=400)
    return JSONResponse({"error": msg}, status_code=400)


def _unavailable() -> JSONResponse:
    return JSONResponse({"error": "unavailable"}, status_code=503)


async def _claim_or_response(
    ledger: Any, kwargs: dict[str, Any], idem_key: str, claim: _Claim
) -> tuple[ClaimOutcome | None, LeaseHeartbeat | None, Response | None]:
    try:
        request_hash = fingerprint_enqueue(kwargs)
    except CanonicalizationError:
        # Outside the JCS/I-JSON domain: a client error, not a ledger outage.
        logger.warning(
            "worker_enqueue_payload_not_canonicalizable org_id=%s", claim.org_id
        )
        return None, None, JSONResponse({"error": "invalid_payload"}, status_code=400)
    try:
        # The verified claim, not the body, names the tenant. Verification has
        # already proved the two agree, so a body org can never reach the scope.
        outcome: ClaimOutcome = await ledger.claim(
            ClaimRequest(
                principal=ClaimPrincipal(
                    org_id=UUID(claim.org_id),
                    agent_id=UUID(claim.agent_id),
                ),
                key=idem_key,
                request_hash=request_hash,
                operation="worker.extraction.enqueue",
            )
        )
    except Exception:
        logger.exception("worker_enqueue_idempotency_claim_failed")
        return (
            None,
            None,
            JSONResponse({"error": "idempotency_unavailable"}, status_code=503),
        )
    response = _claim_outcome_response(outcome)
    if response is not None:
        return None, None, response
    if outcome.claim is None:
        return (
            None,
            None,
            JSONResponse({"error": "idempotency_unavailable"}, status_code=503),
        )
    heartbeat = await _start_heartbeat(ledger, outcome.claim, claim)
    return outcome, heartbeat, None


async def _start_heartbeat(
    ledger: Any, claim_token: Any, claim: _Claim
) -> LeaseHeartbeat | None:
    """Start the shared lease heartbeat for an owned enqueue claim."""
    def _on_error(exc: BaseException) -> None:
        logger.warning(
            "worker_enqueue_heartbeat_failed error_class=%s org_id=%s",
            type(exc).__name__,
            claim.org_id,
        )

    def _on_lost() -> None:
        logger.warning(
            "worker_enqueue_claim_lost org_id=%s", claim.org_id
        )

    return start_lease_heartbeat(
        ledger,
        claim_token,
        HeartbeatOptions(on_error=_on_error, on_lost=_on_lost),
    )


def _claim_outcome_response(outcome: ClaimOutcome) -> Response | None:
    if outcome.kind == "replay":
        return Response(
            content=outcome.response or b"{}",
            status_code=outcome.status or 202,
            media_type="application/json",
        )
    if outcome.kind == "conflict":
        return JSONResponse({"error": "idempotency_conflict"}, status_code=409)
    if outcome.kind == "in_progress":
        return JSONResponse(
            {"error": "idempotency_in_progress"},
            status_code=409,
            headers={"Retry-After": str(outcome.retry_after or 1)},
        )
    if outcome.kind == KIND_TERMINAL_FAILED:
        return JSONResponse({"error": "idempotency_terminal_failure"}, status_code=409)
    return None


async def _prepare_enqueue_request(
    request: Request,
) -> _ValidatedEnqueue | Response:
    settings: Settings = request.app.state.settings
    denied = _authorize(request, settings)
    if denied is not None:
        return denied
    try:
        payload = await _read_json_limited(request)
        kwargs = _parse_enqueue_body(payload)
    except (ValueError, TypeError) as exc:
        return _bad_request(exc)

    claim = _verify_claim(request, settings, kwargs)
    if isinstance(claim, JSONResponse):
        return claim

    idem_key = (request.headers.get("idempotency-key") or "").strip()
    if not idem_key:
        return JSONResponse({"error": "idempotency_key_required"}, status_code=400)
    if len(idem_key) > 256:
        return JSONResponse({"error": "idempotency_key_too_long"}, status_code=400)
    ledger = getattr(request.app.state, "ledger", None)
    if ledger is None:
        return JSONResponse({"error": "idempotency_unavailable"}, status_code=503)
    return _ValidatedEnqueue(
        kwargs=kwargs, idempotency_key=idem_key, ledger=ledger, claim=claim
    )


async def _stop_heartbeat(heartbeat: LeaseHeartbeat | None) -> None:
    if heartbeat is not None:
        await heartbeat.stop()


async def _dispatch_and_finalize(context: _EnqueueDispatchContext) -> Response:
    request = context.request
    ledger = context.ledger
    kwargs = context.kwargs
    outcome = context.outcome
    heartbeat = context.heartbeat
    try:
        task_id = await _dispatch_extract_bounded(request, kwargs)
    except asyncio.CancelledError:
        # The dispatch worker thread may still be publishing; stop refreshing
        # the lease but do not release the claim out from under it.
        await _stop_heartbeat(heartbeat)
        raise
    except DispatchBusyError:
        await _release_durable_claim(ledger, outcome, heartbeat)
        return _unavailable()
    except Exception:
        await _release_durable_claim(ledger, outcome, heartbeat)
        logger.exception("worker_enqueue_dispatch_failed")
        return _unavailable()
    body = json.dumps({"task_id": task_id}, separators=(",", ":")).encode("utf-8")
    await _stop_heartbeat(heartbeat)
    try:
        await ledger.finalize(outcome.claim, status=202, response=body)
    except Exception:
        logger.exception("worker_enqueue_idempotency_finalize_failed")
        return JSONResponse({"error": "idempotency_unavailable"}, status_code=503)
    return Response(content=body, status_code=202, media_type="application/json")


async def enqueue_extraction(request: Request) -> Response:
    prepared = await _prepare_enqueue_request(request)
    if isinstance(prepared, Response):
        return prepared
    outcome, heartbeat, response = await _claim_or_response(
        prepared.ledger, prepared.kwargs, prepared.idempotency_key, prepared.claim
    )
    if response is not None:
        return response
    if outcome is None:
        return JSONResponse({"error": "idempotency_unavailable"}, status_code=503)
    return await _dispatch_and_finalize(
        _EnqueueDispatchContext(
            request=request,
            ledger=prepared.ledger,
            kwargs=prepared.kwargs,
            outcome=outcome,
            heartbeat=heartbeat,
        )
    )


async def _release_durable_claim(
    ledger: Any,
    outcome: ClaimOutcome,
    heartbeat: LeaseHeartbeat | None = None,
) -> None:
    await _stop_heartbeat(heartbeat)
    try:
        if outcome.claim is not None:
            await ledger.release(outcome.claim)
    except Exception:
        logger.exception("worker_enqueue_idempotency_release_failed")


def create_enqueue_app(
    settings: Settings | None = None,
    *,
    apply_async: Any | None = None,
    ledger: Any | None = None,
) -> Starlette:
    """Build the worker enqueue ASGI app with its routes and pinned ledger scopes."""
    resolved_settings = settings or get_settings()
    app = Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/ready", ready, methods=["GET"]),
            Route("/internal/extraction/enqueue", enqueue_extraction, methods=["POST"]),
        ]
    )
    app.state.settings = resolved_settings
    app.state.apply_async = apply_async
    if ledger is None and getattr(resolved_settings, "database_url", None):
        engine = create_engine(resolved_settings)
        factory = create_session_factory(engine)
        # The shared ledger defaults only write the retired
        # app.is_service_account GUC; under the ibex_worker login that is 42501
        # and ping() reports not-ready. Inject the worker's pinned scopes here
        # so the package default stays as it is for the memory service.
        ledger = PostgresIdempotencyLedger(
            factory,
            session_scope=app_org_scope(factory),
            probe_scope=app_probe_scope(factory),
        )
    app.state.ledger = ledger
    app.state.task_name = TASK_EXTRACT_SESSION_MEMORIES
    return app


def _run_uvicorn(settings: Settings) -> None:
    import uvicorn

    app = create_enqueue_app(settings)
    config = uvicorn.Config(
        app,
        host=settings.enqueue_host,
        port=settings.enqueue_port,
        log_level="warning",
        access_log=False,
    )
    uvicorn.Server(config).run()


def start_enqueue_server(settings: Settings) -> None:
    """Start uvicorn for the enqueue app in a daemon thread (idempotent)."""
    global _enqueue_started
    with _enqueue_lock:
        if _enqueue_started:
            return
        reason = _claim_key_error(settings)
        if reason is not None:
            logger.warning(
                "worker_enqueue_http_disabled",
                extra={"reason": reason},
            )
            return
        thread = threading.Thread(
            target=_run_uvicorn,
            args=(settings,),
            name="worker-enqueue-http",
            daemon=True,
        )
        thread.start()
        _enqueue_started = True
        logger.info(
            "worker_enqueue_http_ready",
            extra={"enqueue_port": settings.enqueue_port},
        )


def reset_enqueue_http_for_tests() -> None:
    global _enqueue_started
    with _enqueue_lock:
        _enqueue_started = False
