"""ADR-0101 durable worker usage-export outbox delivery and pruning."""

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

import httpx
from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_as_usage_export
from app.extraction.clickhouse_traces import _http_endpoint, shared_clickhouse_client
from app.usage_fact_contract import (
    UsageFactEvent,
    usage_fact_from_outbox_row,
)

logger = logging.getLogger(__name__)

# 8 rows x 10s worst-case insert = 80s, leaving 40s of the 120s task soft limit
# for PostgreSQL fencing, prune, and task overhead. Rows are claimed one at a
# time so an interrupted run cannot burn retries on rows it never attempted.
DELIVERY_BATCH_SIZE = 8
DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS = 120
DELIVERY_LEASE_SECONDS = 60.0
MAX_DELIVERY_ATTEMPTS = 8
POISON_RETENTION_DAYS = 30
_CLICKHOUSE_TIMEOUT_SECONDS = 10.0
_RETRY_JITTER_FRACTION = 0.25
_RETRY_CAP_SECONDS = 300.0

USAGE_EXPORT_OUTCOME_COUNTER = Counter(
    "ibex_worker_usage_export_outcome_total",
    "Worker usage-export outbox delivery outcomes by outcome",
    ["outcome"],
)

_INSERT_SQL = (
    "INSERT INTO ibex.usage_fact_events ("
    "event_id, request_id, org_id, agent_id, provider, model, "
    "original_model, fallback_model, fallback_reason, "
    "input_tokens, output_tokens, total_tokens, "
    "estimated_cost_cents, actual_cost_cents, rate_card_version, "
    "completeness, occurred_at, received_at"
    ") FORMAT JSONEachRow"
)

_CLAIM_SQL = (
    "SELECT event_id, org_id, agent_id, request_id, provider, model, "
    "original_model, fallback_model, fallback_reason, "
    "input_tokens, output_tokens, total_tokens, estimated_cost_cents, "
    "rate_card_version, completeness, occurred_at, attempts "
    "FROM ibex_core.usage_export_outbox_claim_pending(:limit, :lease_seconds)"
)
_BEGIN_SQL = (
    "SELECT ibex_core.usage_export_outbox_begin_delivery("
    ":event_id, :org_id, :attempts)"
)
_ACK_SQL = (
    "SELECT ibex_core.usage_export_outbox_ack_delivered("
    ":event_id, :org_id, :attempts)"
)
_FAIL_SQL = (
    "SELECT ibex_core.usage_export_outbox_mark_failure("
    ":event_id, :org_id, :attempts, :status, :delay_seconds, :error)"
)
_PRUNE_SQL = "SELECT ibex_core.usage_export_outbox_prune_poison(:before)"


# Prospector D203 conflicts with D211; repo class docstrings have no leading blank line.
class UsageExportTransientError(RuntimeError):  # noqa: D203, RUF100
    """A delivery failure that may succeed on retry."""


# Prospector D203 conflicts with D211; repo class docstrings have no leading blank line.
class UsageExportPermanentError(RuntimeError):  # noqa: D203, RUF100
    """A delivery failure that must become terminal poison."""


# Prospector D203 conflicts with D211; repo class docstrings have no leading blank line.
class UsageExportAuthError(RuntimeError):  # noqa: D203, RUF100
    """ClickHouse rejected the delivery credentials; abort without poisoning rows."""


@dataclass(frozen=True, slots=True)
class _OutboxClaim:
    event_id: UUID
    org_id: UUID
    attempts: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> _OutboxClaim:
        return cls(
            event_id=UUID(str(row["event_id"])),
            org_id=UUID(str(row["org_id"])),
            attempts=int(row["attempts"]),
        )

    def params(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "org_id": self.org_id,
            "attempts": self.attempts,
        }


@dataclass(frozen=True, slots=True)
class _DeliveryContext:
    session_factory: async_sessionmaker[AsyncSession]
    clickhouse_dsn: str
    client: httpx.Client | None
    max_attempts: int


@dataclass(frozen=True, slots=True)
class _FailureMark:
    claim: _OutboxClaim
    status: str
    delay_seconds: float
    error: str


@dataclass(frozen=True, slots=True)
class _AttemptOutcome:
    count_key: str
    failure: _FailureMark | None = None


_AUTH_STATUSES = frozenset({401, 403})
_RETRYABLE_STATUSES = frozenset({404, 408, 429})


def _require_dsn(dsn: str) -> None:
    if not dsn or not dsn.strip():
        raise UsageExportTransientError("clickhouse_dsn_missing")


def _endpoint(dsn: str) -> tuple[str, tuple[str, str] | None]:
    try:
        return _http_endpoint(dsn)
    except (ValueError, TypeError) as exc:
        raise UsageExportTransientError("clickhouse_dsn_invalid") from exc


def validate_clickhouse_dsn(dsn: str) -> None:
    """Validate a non-empty delivery DSN before claiming any outbox row."""
    _require_dsn(dsn)
    _endpoint(dsn)


def _post_usage_row(
    url: str,
    auth: object,
    payload: dict[str, Any],
    client: httpx.Client | None,
) -> httpx.Response:
    http = client or shared_clickhouse_client()
    try:
        return http.post(
            url,
            params={"query": _INSERT_SQL},
            content=json.dumps(payload) + "\n",
            headers={"Content-Type": "application/json"},
            auth=auth,
            timeout=_CLICKHOUSE_TIMEOUT_SECONDS,
        )
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise UsageExportTransientError("clickhouse_transport") from exc


def _is_retryable_status(status_code: int) -> bool:
    if status_code in _RETRYABLE_STATUSES:
        return True
    if 300 <= status_code < 400:
        return True
    return status_code >= 500


def _raise_for_insert_status(response: httpx.Response) -> None:
    status_code = response.status_code
    if 200 <= status_code < 300:
        return
    if status_code in _AUTH_STATUSES:
        raise UsageExportAuthError(f"clickhouse_status_{status_code}")
    if _is_retryable_status(status_code):
        raise UsageExportTransientError(f"clickhouse_status_{status_code}")
    raise UsageExportPermanentError(f"clickhouse_status_{status_code}")


def insert_usage_fact_event(
    *,
    dsn: str,
    event: UsageFactEvent,
    client: httpx.Client | None = None,
) -> None:
    """Insert one usage fact into ibex.usage_fact_events. Fail-loud, no content logs."""
    _require_dsn(dsn)
    payload = event.to_clickhouse_row()
    url, auth = _endpoint(dsn)
    response = _post_usage_row(url, auth, payload, client)
    _raise_for_insert_status(response)


async def _claim_rows(
    session_factory: async_sessionmaker[AsyncSession], *, limit: int = 1
) -> list[dict[str, Any]]:
    async with session_as_usage_export(session_factory) as session:
        result = await session.execute(
            text(_CLAIM_SQL),
            {
                "limit": int(limit),
                "lease_seconds": float(DELIVERY_LEASE_SECONDS),
            },
        )
        return [dict(row) for row in result.mappings().all()]


async def _mark_failure(session: AsyncSession, mark: _FailureMark) -> None:
    params = mark.claim.params() | {
        "status": mark.status,
        "delay_seconds": float(mark.delay_seconds),
        "error": mark.error[:256],
    }
    await session.execute(text(_FAIL_SQL), params)


def _retry_delay(attempts: int, rng: Callable[[], float] = random.random) -> float:
    """Capped exponential delay with bounded jitter; ``rng`` is injectable."""
    base = float(min(_RETRY_CAP_SECONDS, max(1, 2 ** min(max(attempts, 1), 8))))
    jitter = _RETRY_JITTER_FRACTION * (2.0 * rng() - 1.0)
    return max(1.0, min(_RETRY_CAP_SECONDS, base * (1.0 + jitter)))


def _poison(claim: _OutboxClaim, error: str) -> _AttemptOutcome:
    return _AttemptOutcome(
        count_key="poisoned",
        failure=_FailureMark(
            claim=claim, status="poison", delay_seconds=0.0, error=error
        ),
    )


def _transient_outcome(
    claim: _OutboxClaim, max_attempts: int, error: str
) -> _AttemptOutcome:
    if claim.attempts >= max_attempts:  # retry budget exhausted -> terminal poison
        return _poison(claim, error)
    return _AttemptOutcome(
        count_key="failed",
        failure=_FailureMark(
            claim=claim,
            status="failed",
            delay_seconds=_retry_delay(claim.attempts),
            error=error,
        ),
    )


async def _attempt_delivery(
    ctx: _DeliveryContext, claim: _OutboxClaim, row: Mapping[str, Any]
) -> _AttemptOutcome:
    try:
        event = usage_fact_from_outbox_row(row)
    except (KeyError, TypeError, ValueError):
        return _poison(claim, "validation_error")
    try:
        await _insert_with_fence(ctx, event)
    except UsageExportPermanentError as exc:
        return _poison(claim, str(exc))
    except UsageExportTransientError as exc:
        return _transient_outcome(claim, ctx.max_attempts, str(exc))
    return _AttemptOutcome(count_key="delivered")


async def _finish_insert_task(task: asyncio.Task[None]) -> None:
    """Wait for the insert thread even when the waiter is cancelled again."""
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # A second cancellation during cleanup must not release the org
            # fence while the insert thread is still running; finish waiting
            # and then re-raise.
            await _finish_insert_task(task)
            raise
        except Exception:  # noqa: BLE001 — preserve the original cancellation
            break


async def _wait_for_insert_task(task: asyncio.Task[None]) -> None:
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # Finish the cleanup before propagating the original cancellation.
            await _finish_insert_task(task)
            raise
        except Exception:  # noqa: BLE001 — preserve the original cancellation
            break


async def _insert_with_fence(ctx: _DeliveryContext, event: UsageFactEvent) -> None:
    """Keep the PostgreSQL org fence held until the insert thread finishes."""
    # _deliver_one runs inside a transaction whose begin_delivery call takes the
    # org advisory lock shared with org deletion. Cancellation or a Celery
    # soft-limit exception while the asyncio.to_thread insert is still pending
    # must wait for that thread before the session context rolls back and
    # releases the lock.
    task = asyncio.create_task(
        asyncio.to_thread(
            insert_usage_fact_event,
            dsn=ctx.clickhouse_dsn,
            event=event,
            client=ctx.client,
        )
    )
    try:
        await asyncio.shield(task)
    finally:
        if not task.done():
            await _wait_for_insert_task(task)
        if task.done() and not task.cancelled():
            task.exception()


async def _begin_delivery(session: AsyncSession, claim: _OutboxClaim) -> bool:
    result = await session.execute(text(_BEGIN_SQL), claim.params())
    return bool(result.scalar_one())


async def _ack_delivery(session: AsyncSession, claim: _OutboxClaim) -> bool:
    result = await session.execute(text(_ACK_SQL), claim.params())
    return bool(result.scalar_one())


async def _deliver_one(ctx: _DeliveryContext, row: Mapping[str, Any]) -> str:
    claim = _OutboxClaim.from_row(row)
    async with session_as_usage_export(ctx.session_factory) as session:
        if not await _begin_delivery(session, claim):
            return "skipped"
        outcome = await _attempt_delivery(ctx, claim, row)
        if outcome.failure is not None:
            await _mark_failure(session, outcome.failure)
            return outcome.count_key
        if await _ack_delivery(session, claim):
            return outcome.count_key
        return "skipped"


def _record_outcome(outcome: str, count: int) -> None:
    if count > 0:
        USAGE_EXPORT_OUTCOME_COUNTER.labels(outcome=outcome).inc(count)


async def prune_poison_usage_events(
    session_factory: async_sessionmaker[AsyncSession], *, now: datetime | None = None
) -> int:
    """Prune terminal poison rows past the inspection window."""
    # The PostgreSQL prune runs even when no ClickHouse DSN is configured.
    before = (now or datetime.now(UTC)) - timedelta(days=POISON_RETENTION_DAYS)
    async with session_as_usage_export(session_factory) as session:
        result = await session.execute(text(_PRUNE_SQL), {"before": before})
        deleted = int(result.scalar_one() or 0)
    _record_outcome("pruned_poison", deleted)
    return deleted


async def deliver_pending_usage_events(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    clickhouse_dsn: str,
    client: httpx.Client | None = None,
    max_attempts: int = MAX_DELIVERY_ATTEMPTS,
) -> dict[str, int]:
    """Claim, validate, deliver, and settle one bounded batch of usage events."""
    if not clickhouse_dsn or not clickhouse_dsn.strip():
        raise ValueError("clickhouse_dsn is required for usage export delivery")
    # A malformed DSN is a configuration error, not a row failure: validate it
    # before claiming so it cannot consume every row's retry budget and poison
    # the durable worklist.
    validate_clickhouse_dsn(clickhouse_dsn)
    ctx = _DeliveryContext(
        session_factory=session_factory,
        clickhouse_dsn=clickhouse_dsn,
        client=client,
        max_attempts=max_attempts,
    )
    counts = {"delivered": 0, "failed": 0, "poisoned": 0, "skipped": 0}
    for _ in range(DELIVERY_BATCH_SIZE):
        rows = await _claim_rows(session_factory, limit=1)
        if not rows:
            break
        try:
            outcome = await _deliver_one(ctx, rows[0])
        except UsageExportAuthError:
            counts["pruned_poison"] = await prune_poison_usage_events(session_factory)
            raise
        counts[outcome] += 1
        _record_outcome(outcome, 1)
    counts["pruned_poison"] = await prune_poison_usage_events(session_factory)
    return counts
