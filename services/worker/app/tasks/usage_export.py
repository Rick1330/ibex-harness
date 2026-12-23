"""ADR-0101 usage-export outbox delivery task."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.celery_app import celery_app
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.task_names import TASK_DELIVER_USAGE_EXPORT
from app.tasks.base import IbexTask
from app.usage_export import (
    DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS,
    UsageExportAuthError,
    UsageExportTransientError,
    deliver_pending_usage_events,
    prune_poison_usage_events,
    validate_clickhouse_dsn,
)

logger = logging.getLogger(__name__)

_COUNT_KEYS = ("delivered", "failed", "poisoned", "skipped", "pruned_poison")


def _counts_view(counts: dict[str, int]) -> dict[str, int]:
    return {key: int(counts.get(key, 0)) for key in _COUNT_KEYS}


def _delivery_skip_reason(clickhouse_dsn: str) -> str | None:
    if not clickhouse_dsn:
        return "missing_clickhouse_dsn"
    try:
        validate_clickhouse_dsn(clickhouse_dsn)
    except UsageExportTransientError:
        return "invalid_clickhouse_dsn"
    return None


def _log_counts(counts: dict[str, int], *, skip_reason: str | None = None) -> None:
    view = _counts_view(counts)
    if view["failed"] or view["poisoned"]:
        logger.warning("usage_export_delivery_incomplete", extra=view)
    elif skip_reason == "missing_clickhouse_dsn":
        logger.info("usage_export_delivery_skipped_missing_clickhouse", extra=view)
    elif skip_reason == "invalid_clickhouse_dsn":
        logger.warning("usage_export_delivery_skipped_invalid_clickhouse", extra=view)
    else:
        logger.info("usage_export_delivery_completed", extra=view)
    if view["pruned_poison"]:
        logger.warning(
            "usage_export_poison_pruned", extra={"pruned_poison": view["pruned_poison"]}
        )


async def _deliver_and_dispose(
    engine: Any, factory: Any, clickhouse_dsn: str
) -> dict[str, int]:
    """Run delivery and dispose the pool in the same event loop."""
    try:
        return await deliver_pending_usage_events(
            session_factory=factory,
            clickhouse_dsn=clickhouse_dsn,
        )
    finally:
        await engine.dispose()


async def _prune_and_dispose(engine: Any, factory: Any) -> int:
    """Prune poison rows without requiring ClickHouse, then dispose the pool."""
    try:
        return await prune_poison_usage_events(factory)
    finally:
        await engine.dispose()


@celery_app.task(
    bind=True,
    base=IbexTask,
    name=TASK_DELIVER_USAGE_EXPORT,
    queue="maintenance",
    soft_time_limit=DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS,
    time_limit=180,
)
def deliver_usage_export(self: IbexTask, **kwargs: Any) -> dict[str, Any]:
    """Claim and deliver a bounded batch of durable worker usage events."""
    del self, kwargs
    settings = get_settings()
    db_url = getattr(settings, "database_url", None)
    clickhouse_dsn_raw = getattr(settings, "clickhouse_dsn", None)
    clickhouse_dsn = str(clickhouse_dsn_raw).strip() if clickhouse_dsn_raw else ""
    if not db_url:
        logger.info("usage_export_delivery skipped: missing postgres dsn")
        return {"status": "skipped", "reason": "missing_dsn"}
    skip_reason = _delivery_skip_reason(clickhouse_dsn)
    if skip_reason is not None:
        engine = create_engine(settings)
        factory = create_session_factory(engine)
        pruned = asyncio.run(_prune_and_dispose(engine, factory))
        counts = {"pruned_poison": pruned}
        _log_counts(counts, skip_reason=skip_reason)
        return {
            "status": "skipped",
            "reason": skip_reason,
            **_counts_view(counts),
        }
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        counts = asyncio.run(_deliver_and_dispose(engine, factory, clickhouse_dsn))
    except UsageExportAuthError as exc:
        logger.warning(
            "usage_export_delivery_auth_rejected", extra={"reason": str(exc)}
        )
        return {"status": "degraded", "reason": str(exc), **_counts_view({})}
    _log_counts(counts)
    status = "degraded" if counts.get("failed") or counts.get("poisoned") else "ok"
    return {"status": status, **counts}
