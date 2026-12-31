"""ADR-0104 idempotency reconciliation maintenance task."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.celery_app import celery_app
from app.config import get_settings
from app.db import create_engine, create_session_factory
from app.idempotency_reconcile import (
    RECONCILE_TASK_SOFT_TIME_LIMIT_SECONDS,
    run_reconcile_batch,
    zero_counts,
)
from app.task_names import TASK_RECONCILE_IDEMPOTENCY
from app.tasks.base import IbexTask

logger = logging.getLogger(__name__)


async def _run_and_dispose(engine: Any, factory: Any) -> dict[str, int]:
    """Run one reconciliation batch and dispose the pool in the same loop."""
    try:
        return await run_reconcile_batch(factory)
    finally:
        await engine.dispose()


@celery_app.task(
    bind=True,
    base=IbexTask,
    name=TASK_RECONCILE_IDEMPOTENCY,
    queue="maintenance",
    soft_time_limit=RECONCILE_TASK_SOFT_TIME_LIMIT_SECONDS,
    time_limit=180,
)
def reconcile_idempotency(self: IbexTask, **kwargs: Any) -> dict[str, Any]:
    """Claim and settle a bounded batch of due idempotency reconciliation rows."""
    del self, kwargs
    settings = get_settings()
    if not getattr(settings, "database_url", None):
        logger.info("idempotency_reconcile skipped: missing postgres dsn")
        return {"status": "skipped", "reason": "missing_dsn"}
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        counts = asyncio.run(_run_and_dispose(engine, factory))
    except Exception as exc:  # noqa: BLE001 - task boundary reports degraded
        error_type = type(exc).__name__
        logger.warning("idempotency_reconcile failed error_type=%s", error_type)
        return {
            "status": "degraded",
            "reason": "reconcile_failed",
            "error": error_type,
            **zero_counts(),
        }
    status = "degraded" if counts.get("error", 0) else "ok"
    return {"status": status, **counts}
