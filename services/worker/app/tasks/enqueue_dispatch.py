"""ADR-0105 durable worker-enqueue outbox dispatch task."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded

from app.celery_app import celery_app
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.enqueue_dispatch import (
    DISPATCH_OUTCOMES,
    DISPATCH_TASK_SOFT_TIME_LIMIT_SECONDS,
    DISPATCH_TASK_TIME_LIMIT_SECONDS,
    deliver_pending_worker_enqueues,
)
from app.task_names import TASK_DISPATCH_WORKER_ENQUEUE
from app.tasks.base import IbexTask

logger = logging.getLogger(__name__)


def _counts_view(counts: dict[str, int]) -> dict[str, int]:
    return {key: int(counts.get(key, 0)) for key in DISPATCH_OUTCOMES}


def _zero_counts() -> dict[str, int]:
    return _counts_view({})


def _has_text(settings: Any, attr: str) -> bool:
    value = getattr(settings, attr, None)
    return isinstance(value, str) and bool(value.strip())


def _broker_present(settings: Any) -> bool:
    return any(
        _has_text(settings, attr)
        for attr in ("resolved_broker_url", "broker_url", "redis_url")
    )


def _skip_reason(settings: Any) -> str | None:
    if not _has_text(settings, "database_url"):
        return "missing_dsn"
    if not _broker_present(settings):
        return "missing_broker"
    return None


def _log_counts(counts: dict[str, int]) -> None:
    view = _counts_view(counts)
    if view["failed"] or view["poisoned"]:
        logger.warning("worker_enqueue_dispatch_incomplete", extra=view)
    else:
        logger.info("worker_enqueue_dispatch_completed", extra=view)


async def _deliver_and_dispose(engine: Any, factory: Any) -> dict[str, int]:
    """Run delivery and dispose the pool in the same event loop."""
    try:
        return await deliver_pending_worker_enqueues(session_factory=factory)
    finally:
        await engine.dispose()


@celery_app.task(
    bind=True,
    base=IbexTask,
    name=TASK_DISPATCH_WORKER_ENQUEUE,
    queue="maintenance",
    soft_time_limit=DISPATCH_TASK_SOFT_TIME_LIMIT_SECONDS,
    time_limit=DISPATCH_TASK_TIME_LIMIT_SECONDS,
)
def dispatch_worker_enqueue(self: IbexTask, **kwargs: Any) -> dict[str, Any]:
    """Claim and dispatch a bounded batch of durable worker enqueues."""
    del self, kwargs
    settings = get_settings()
    reason = _skip_reason(settings)
    if reason is not None:
        logger.info("worker_enqueue_dispatch_skipped", extra={"reason": reason})
        return {"status": "skipped", "reason": reason}
    try:
        engine = create_engine(settings)
        factory = create_session_factory(engine)
        counts = asyncio.run(_deliver_and_dispose(engine, factory))
    except SoftTimeLimitExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 — task result must stay sanitized
        logger.warning(
            "worker_enqueue_dispatch_failed", extra={"error": type(exc).__name__}
        )
        return {
            "status": "degraded",
            "reason": "dispatch_failed",
            "error": type(exc).__name__,
            **_zero_counts(),
        }
    _log_counts(counts)
    status = "degraded" if counts.get("failed") or counts.get("poisoned") else "ok"
    return {"status": status, **_counts_view(counts)}
