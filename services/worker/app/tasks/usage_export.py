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
from app.usage_export import deliver_pending_usage_events

logger = logging.getLogger(__name__)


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


@celery_app.task(
    bind=True,
    base=IbexTask,
    name=TASK_DELIVER_USAGE_EXPORT,
    queue="maintenance",
    soft_time_limit=120,
    time_limit=180,
)
def deliver_usage_export(self: IbexTask, **kwargs: Any) -> dict[str, Any]:
    """Claim and deliver a bounded batch of durable worker usage events."""
    del self, kwargs
    settings = get_settings()
    db_url = getattr(settings, "database_url", None)
    clickhouse_dsn = getattr(settings, "clickhouse_dsn", None)
    if not db_url or not clickhouse_dsn:
        logger.info("usage_export_delivery skipped: missing postgres or clickhouse dsn")
        return {"status": "skipped", "reason": "missing_dsn"}
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    counts = asyncio.run(_deliver_and_dispose(engine, factory, str(clickhouse_dsn)))
    return {"status": "ok", **counts}
