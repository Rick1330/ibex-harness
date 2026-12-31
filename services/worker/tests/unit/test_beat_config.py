"""Unit tests for beat schedule registration."""

from __future__ import annotations

from datetime import timedelta

from app.celery_app import create_celery_app
from app.config import Settings
from app.task_names import (
    TASK_BUDGET_RESERVATION_SWEEP,
    TASK_BUDGET_SPENT_ROLLUP,
    TASK_DISPATCH_WORKER_ENQUEUE,
    TASK_LIFECYCLE_ERASE_MEMORY,
    TASK_MAINTENANCE_RETENTION_SWEEP,
    TASK_RECONCILE_IDEMPOTENCY,
    TASK_RECONCILE_USAGE_ACTUALS,
)


def test_beat_schedule_registered() -> None:
    settings = Settings(
        broker_url="redis://localhost:6379/1",
        result_backend="redis://localhost:6379/3",
        maintenance_beat_seconds=120.0,
        env="development",
    )
    app = create_celery_app(settings)
    schedule = app.conf.beat_schedule or {}
    assert "maintenance-noop-sweep" not in schedule
    assert set(schedule) == {
        "reconcile-usage-actuals",
        "budget-spent-rollup",
        "budget-reservation-sweep",
        "usage-export-delivery",
        "worker-enqueue-dispatch",
        "retention-sweep",
        "reconcile-idempotency",
        "lifecycle-erase-memory",
    }
    assert "reconcile-usage-actuals" in schedule
    assert "budget-spent-rollup" in schedule
    assert schedule["reconcile-usage-actuals"]["task"] == TASK_RECONCILE_USAGE_ACTUALS
    assert schedule["reconcile-usage-actuals"]["options"]["queue"] == "maintenance"
    assert schedule["reconcile-usage-actuals"]["schedule"].run_every == timedelta(seconds=120)
    assert schedule["budget-spent-rollup"]["task"] == TASK_BUDGET_SPENT_ROLLUP
    assert schedule["budget-reservation-sweep"]["task"] == TASK_BUDGET_RESERVATION_SWEEP
    assert schedule["budget-reservation-sweep"]["options"]["queue"] == "maintenance"
    # Retention runs on every deployment: the Postgres windows do not depend on
    # ClickHouse, so the entry is unconditional.
    assert schedule["retention-sweep"]["task"] == TASK_MAINTENANCE_RETENTION_SWEEP
    assert schedule["retention-sweep"]["options"]["queue"] == "maintenance"
    assert schedule["retention-sweep"]["schedule"].run_every == timedelta(seconds=120)
    assert schedule["reconcile-idempotency"]["task"] == TASK_RECONCILE_IDEMPOTENCY
    assert schedule["reconcile-idempotency"]["options"]["queue"] == "maintenance"
    assert schedule["reconcile-idempotency"]["schedule"].run_every == timedelta(seconds=120)
    assert schedule["lifecycle-erase-memory"]["task"] == TASK_LIFECYCLE_ERASE_MEMORY
    assert schedule["lifecycle-erase-memory"]["options"]["queue"] == "maintenance"
    assert schedule["lifecycle-erase-memory"]["schedule"].run_every == timedelta(seconds=120)
    assert schedule["worker-enqueue-dispatch"]["task"] == TASK_DISPATCH_WORKER_ENQUEUE
    assert schedule["worker-enqueue-dispatch"]["options"]["queue"] == "maintenance"
    assert schedule["worker-enqueue-dispatch"]["schedule"].run_every == timedelta(seconds=120)
