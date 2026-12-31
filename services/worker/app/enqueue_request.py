"""Request-path orchestration for the worker enqueue surface (ADR-0105).

The enqueue request path resolves an outbox replay, claims an idempotency key,
commits the outbox row atomically with the ledger finalize, and attempts a
best-effort inline dispatch. The HTTP/claim/validation boundary lives in
:mod:`app.enqueue_http`.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from ibex_idempotency import (
    KIND_TERMINAL_FAILED,
    HeartbeatOptions,
    LeaseHeartbeat,
    start_lease_heartbeat,
)
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.enqueue_outbox import (
    ENQUEUE_RESPONSE_STATUS,
    EnqueueRecord,
    OutboxReplay,
    encode_outbox_payload,
    enqueue_response_body,
)
from app.idempotency_ledger import (
    ClaimOutcome,
    ClaimPrincipal,
    ClaimRequest,
)
from app.tasks.extraction import extract_session_memories

logger = logging.getLogger(__name__)

_DISPATCH_CONCURRENCY = 32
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
    outbox: Any
    claim: _Claim
    request_hash: str


@dataclass(frozen=True, slots=True)
class _EnqueueAdmission:
    """Inputs for the commit-then-dispatch step of an owned enqueue claim."""

    request: Request
    ledger: Any
    outbox: Any
    kwargs: dict[str, Any]
    record: EnqueueRecord
    outcome: ClaimOutcome
    heartbeat: LeaseHeartbeat | None = None


def _dispatch_extract(request: Request, kwargs: dict[str, Any], task_id: str) -> None:
    apply_async = getattr(request.app.state, "apply_async", None)
    if apply_async is None:
        extract_session_memories.apply_async(
            kwargs=kwargs, task_id=task_id, retry=False
        )
    else:
        apply_async(kwargs, task_id=task_id)


async def _dispatch_extract_bounded(
    request: Request, kwargs: dict[str, Any], task_id: str
) -> None:
    if not _dispatch_sem.acquire(blocking=False):
        raise DispatchBusyError("dispatch_busy")
    try:
        await asyncio.to_thread(_dispatch_extract, request, kwargs, task_id)
    finally:
        _dispatch_sem.release()


async def _claim_or_response(
    ledger: Any, idem_key: str, request_hash: str, claim: _Claim
) -> tuple[ClaimOutcome | None, LeaseHeartbeat | None, Response | None]:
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


async def _stop_heartbeat(heartbeat: LeaseHeartbeat | None) -> None:
    if heartbeat is not None:
        await heartbeat.stop()


async def _lookup_replay(prepared: _ValidatedEnqueue) -> Response | None:
    """Replay a still-unresolved outbox row before any claim is attempted."""
    try:
        replay: OutboxReplay | None = await prepared.outbox.lookup(
            UUID(prepared.claim.org_id),
            UUID(prepared.claim.agent_id),
            prepared.idempotency_key,
        )
    except Exception as exc:  # noqa: BLE001 - lookup must fail closed as 503
        logger.warning(
            "worker_enqueue_outbox_lookup_failed error_class=%s org_id=%s",
            type(exc).__name__,
            prepared.claim.org_id,
        )
        return JSONResponse({"error": "idempotency_unavailable"}, status_code=503)
    if replay is None:
        return None
    if replay.request_hash != prepared.request_hash:
        return JSONResponse({"error": "idempotency_conflict"}, status_code=409)
    return Response(
        content=enqueue_response_body(replay.task_id),
        status_code=ENQUEUE_RESPONSE_STATUS,
        media_type="application/json",
    )


def _admission(
    request: Request,
    prepared: _ValidatedEnqueue,
    outcome: ClaimOutcome,
    heartbeat: LeaseHeartbeat | None,
) -> _EnqueueAdmission:
    record = EnqueueRecord(
        task_id=uuid4(),
        org_id=UUID(prepared.claim.org_id),
        agent_id=UUID(prepared.claim.agent_id),
        session_id=UUID(prepared.claim.session_id),
        dedupe_key=prepared.idempotency_key,
        request_hash=prepared.request_hash,
        payload=prepared.kwargs,
    )
    return _EnqueueAdmission(
        request=request,
        ledger=prepared.ledger,
        outbox=prepared.outbox,
        kwargs=prepared.kwargs,
        record=record,
        outcome=outcome,
        heartbeat=heartbeat,
    )


async def _commit_outbox(admission: _EnqueueAdmission) -> bytes | Response:
    try:
        payload_json = encode_outbox_payload(admission.kwargs)
        return await admission.outbox.commit_atomic(
            admission.ledger,
            admission.outcome.claim,
            admission.record,
            payload_json=payload_json,
        )
    except Exception as exc:  # noqa: BLE001 - any commit failure rolls back and releases
        await _release_durable_claim(admission.ledger, admission.outcome, None)
        logger.warning(
            "worker_enqueue_outbox_commit_failed error_class=%s org_id=%s",
            type(exc).__name__,
            admission.record.org_id,
        )
        return JSONResponse({"error": "idempotency_unavailable"}, status_code=503)


async def _dispatch_after_commit(admission: _EnqueueAdmission) -> None:
    """Attempt the inline dispatch; failure never changes the committed 202."""
    try:
        await _dispatch_extract_bounded(
            admission.request, admission.kwargs, str(admission.record.task_id)
        )
    except asyncio.CancelledError:
        logger.warning(
            "worker_enqueue_dispatch_cancelled org_id=%s", admission.record.org_id
        )
        raise
    except DispatchBusyError:
        logger.warning("worker_enqueue_dispatch_busy org_id=%s", admission.record.org_id)
    except Exception as exc:  # noqa: BLE001 - post-commit dispatch failure never changes 202
        logger.warning(
            "worker_enqueue_dispatch_failed error_class=%s org_id=%s",
            type(exc).__name__,
            admission.record.org_id,
        )


async def _admit_and_dispatch(admission: _EnqueueAdmission) -> Response:
    await _stop_heartbeat(admission.heartbeat)
    committed = await _commit_outbox(admission)
    if isinstance(committed, Response):
        return committed
    await _dispatch_after_commit(admission)
    return Response(
        content=committed,
        status_code=ENQUEUE_RESPONSE_STATUS,
        media_type="application/json",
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
    except Exception as exc:  # noqa: BLE001 - release is best effort
        org_id = outcome.claim.org_id if outcome.claim is not None else None
        logger.warning(
            "worker_enqueue_idempotency_release_failed error_class=%s org_id=%s",
            type(exc).__name__,
            org_id,
        )
