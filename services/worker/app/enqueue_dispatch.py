"""ADR-0105 durable worker-enqueue outbox dispatch and pruning."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from celery.exceptions import SoftTimeLimitExceeded
from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_enqueue_dispatch
from app.enqueue_outbox import MAX_OUTBOX_PAYLOAD_BYTES

logger = logging.getLogger(__name__)

__all__ = ["MAX_OUTBOX_PAYLOAD_BYTES"]

# 8 rows x one publish each stays far inside the 120s task soft limit, leaving
# room for PostgreSQL fencing, prune, and task overhead. Rows are claimed one at
# a time so an interrupted run cannot burn retries on rows it never attempted.
DISPATCH_BATCH_SIZE = 8
DISPATCH_LEASE_SECONDS = 60.0
DISPATCH_MAX_ATTEMPTS = 8
DISPATCH_BACKOFF_BASE_SECONDS = 30.0
DISPATCH_BACKOFF_CAP_SECONDS = 3600.0
DISPATCH_JITTER_FRACTION = 0.25
DISPATCH_TASK_SOFT_TIME_LIMIT_SECONDS = 120
DISPATCH_TASK_TIME_LIMIT_SECONDS = 180
POISON_RETENTION_DAYS = 30
_MAX_ERROR_CHARS = 256

DISPATCH_OUTCOMES: tuple[str, ...] = (
    "claimed",
    "dispatched",
    "failed",
    "poisoned",
    "skipped",
    "pruned_poison",
)

ENQUEUE_DISPATCH_OUTCOME_COUNTER = Counter(
    "ibex_worker_enqueue_dispatch_outcome_total",
    "Worker enqueue outbox dispatch outcomes by outcome",
    ["outcome"],
)

_CLAIM_SQL = (
    "SELECT task_id, org_id, agent_id, session_id, payload, attempts "
    "FROM ibex_core.worker_enqueue_outbox_claim_pending(:limit, :lease_seconds)"
)
_BEGIN_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_begin_delivery("
    ":task_id, :org_id, :attempts)"
)
_ACK_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_ack_delivered("
    ":task_id, :org_id, :attempts)"
)
_FAIL_SQL = (
    "SELECT ibex_core.worker_enqueue_outbox_mark_failure("
    ":task_id, :org_id, :attempts, :delay_seconds, :error)"
)
_PRUNE_SQL = "SELECT ibex_core.worker_enqueue_outbox_prune_poison(:before)"


@dataclass(frozen=True, slots=True)
class _OutboxClaim:
    task_id: UUID
    org_id: UUID
    attempts: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> _OutboxClaim:
        return cls(
            task_id=UUID(str(row["task_id"])),
            org_id=UUID(str(row["org_id"])),
            attempts=int(row["attempts"]),
        )

    def params(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "org_id": self.org_id,
            "attempts": self.attempts,
        }


@dataclass(frozen=True, slots=True)
class _DispatchContext:
    session_factory: async_sessionmaker[AsyncSession]
    publisher: Callable[[dict[str, Any], str], None]
    rng: Callable[[], float]


@dataclass(frozen=True, slots=True)
class _FailureMark:
    claim: _OutboxClaim
    delay_seconds: float
    error: str


@dataclass(frozen=True, slots=True)
class _FailureOutcome:
    count_key: str
    mark: _FailureMark


@dataclass(frozen=True, slots=True)
class DispatchConfig:
    """Options for one bounded dispatch run."""

    publisher: Callable[[dict[str, Any], str], None] | None = None
    rng: Callable[[], float] = random.random
    now: datetime | None = None


def retry_delay(attempts: int, jitter: float = 0.0) -> float:
    """Capped exponential delay; ``jitter`` is a bounded fraction multiplier."""
    exponent = min(max(attempts, 1) - 1, 8)
    base = min(
        DISPATCH_BACKOFF_CAP_SECONDS,
        DISPATCH_BACKOFF_BASE_SECONDS * (2**exponent),
    )
    delay = base * (1.0 + DISPATCH_JITTER_FRACTION * jitter)
    return min(DISPATCH_BACKOFF_CAP_SECONDS, delay)


def publish_extraction_task(kwargs: Mapping[str, Any], task_id: str) -> None:
    """Publish the extraction task for one durable outbox row."""
    from app.tasks.extraction import extract_session_memories

    extract_session_memories.apply_async(
        kwargs=dict(kwargs), task_id=task_id, retry=False
    )


def _decode_payload(raw: object) -> object:
    if isinstance(raw, str):
        return json.loads(raw)
    if isinstance(raw, Mapping):
        return dict(raw)
    raise TypeError("payload must be an object")


def _uuid_text(value: object) -> str:
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        return ""


def _payload_matches_row(
    payload: Mapping[str, Any], row: Mapping[str, Any]
) -> bool:
    return all(
        payload.get(field) == _uuid_text(row.get(field))
        for field in ("org_id", "agent_id", "session_id")
    )


def _validation_kwargs(row: Mapping[str, Any]) -> dict[str, Any] | None:
    from app.enqueue_http import _parse_enqueue_body

    try:
        payload = _parse_enqueue_body(_decode_payload(row.get("payload")))
    except (KeyError, TypeError, ValueError):
        return None
    if not _payload_matches_row(payload, row):
        return None
    return payload


def _failure_outcome(
    claim: _OutboxClaim, error: str, ctx: _DispatchContext
) -> _FailureOutcome:
    sanitized = error[:_MAX_ERROR_CHARS]
    if claim.attempts >= DISPATCH_MAX_ATTEMPTS:
        mark = _FailureMark(claim=claim, delay_seconds=0.0, error=sanitized)
        return _FailureOutcome(count_key="poisoned", mark=mark)
    delay = retry_delay(claim.attempts, ctx.rng())
    mark = _FailureMark(claim=claim, delay_seconds=delay, error=sanitized)
    return _FailureOutcome(count_key="failed", mark=mark)


async def _claim_rows(
    session_factory: async_sessionmaker[AsyncSession], *, limit: int = 1
) -> list[dict[str, Any]]:
    async with session_as_enqueue_dispatch(session_factory) as session:
        result = await session.execute(
            text(_CLAIM_SQL),
            {
                "limit": int(limit),
                "lease_seconds": float(DISPATCH_LEASE_SECONDS),
            },
        )
        return [dict(row) for row in result.mappings().all()]


async def _fence_scalar(
    session: AsyncSession, statement: str, claim: _OutboxClaim
) -> bool:
    result = await session.execute(text(statement), claim.params())
    return bool(result.scalar_one())


async def _mark_failure(session: AsyncSession, mark: _FailureMark) -> None:
    params = mark.claim.params() | {
        "delay_seconds": float(mark.delay_seconds),
        "error": mark.error[:_MAX_ERROR_CHARS],
    }
    await session.execute(text(_FAIL_SQL), params)


async def _drain_publish_task(task: asyncio.Task[None]) -> None:
    """Wait for the publish thread even when the waiter is cancelled again."""
    while not task.done():
        try:
            await asyncio.shield(task)
        except (asyncio.CancelledError, SoftTimeLimitExceeded):
            # A cancellation or soft-time-limit during cleanup must not release
            # the org fence while the publish thread is still running; finish
            # waiting and then re-raise.
            await _drain_publish_task(task)
            raise
        except Exception:  # noqa: BLE001 — preserve the original interruption
            break


async def _publish_with_fence(
    ctx: _DispatchContext, kwargs: dict[str, Any], task_id: str
) -> None:
    """Keep the PostgreSQL org fence held until the publish thread finishes."""
    # _deliver_one runs inside a transaction whose begin_delivery call takes the
    # org advisory lock shared with org deletion. Cancellation or a Celery
    # soft-limit exception while the worker-thread publish is still pending
    # must wait for that thread before the session context rolls back and
    # releases the lock.
    task = asyncio.create_task(
        asyncio.to_thread(ctx.publisher, kwargs, task_id)
    )
    try:
        await asyncio.shield(task)
    finally:
        if not task.done():
            await _drain_publish_task(task)
        if task.done() and not task.cancelled():
            task.exception()


async def _mark_row_failure(
    session: AsyncSession, outcome: _FailureOutcome
) -> str:
    await _mark_failure(session, outcome.mark)
    return outcome.count_key


async def _deliver_row_payload(
    ctx: _DispatchContext,
    session: AsyncSession,
    claim: _OutboxClaim,
    row: Mapping[str, Any],
) -> str:
    kwargs = _validation_kwargs(row)
    if kwargs is None:
        return await _mark_row_failure(
            session, _failure_outcome(claim, "validation_error", ctx)
        )
    try:
        await _publish_with_fence(ctx, kwargs, str(claim.task_id))
    except SoftTimeLimitExceeded:
        # The fence has drained; let the transaction roll back and the batch
        # exit rather than marking a healthy row failed with a publish error.
        raise
    except Exception as exc:  # noqa: BLE001 — every publish error is a row failure
        error = f"publish_failed:{type(exc).__name__}"
        return await _mark_row_failure(session, _failure_outcome(claim, error, ctx))
    if await _fence_scalar(session, _ACK_SQL, claim):
        return "dispatched"
    return "skipped"


async def _deliver_one(
    ctx: _DispatchContext, row: Mapping[str, Any]
) -> str:
    claim = _OutboxClaim.from_row(row)
    async with session_as_enqueue_dispatch(ctx.session_factory) as session:
        if not await _fence_scalar(session, _BEGIN_SQL, claim):
            return "skipped"
        return await _deliver_row_payload(ctx, session, claim, row)


def _record_outcome(outcome: str, count: int) -> None:
    if count > 0:
        ENQUEUE_DISPATCH_OUTCOME_COUNTER.labels(outcome=outcome).inc(count)


async def prune_poison_worker_enqueues(
    session_factory: async_sessionmaker[AsyncSession], *, now: datetime | None = None
) -> int:
    """Prune terminal poison rows past the recovery window."""
    before = (now or datetime.now(UTC)) - timedelta(days=POISON_RETENTION_DAYS)
    async with session_as_enqueue_dispatch(session_factory) as session:
        result = await session.execute(text(_PRUNE_SQL), {"before": before})
        deleted = int(result.scalar_one() or 0)
    _record_outcome("pruned_poison", deleted)
    return deleted


def _empty_counts() -> dict[str, int]:
    return {outcome: 0 for outcome in DISPATCH_OUTCOMES}


async def deliver_pending_worker_enqueues(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    config: DispatchConfig | None = None,
) -> dict[str, int]:
    """Claim, validate, publish, and settle one bounded batch of enqueues."""
    cfg = config or DispatchConfig()
    ctx = _DispatchContext(
        session_factory=session_factory,
        publisher=cfg.publisher or publish_extraction_task,
        rng=cfg.rng,
    )
    counts = _empty_counts()
    for _ in range(DISPATCH_BATCH_SIZE):
        rows = await _claim_rows(session_factory, limit=1)
        if not rows:
            break
        counts["claimed"] += 1
        _record_outcome("claimed", 1)
        outcome = await _deliver_one(ctx, rows[0])
        counts[outcome] += 1
        _record_outcome(outcome, 1)
    counts["pruned_poison"] = await prune_poison_worker_enqueues(
        session_factory, now=cfg.now
    )
    return counts
