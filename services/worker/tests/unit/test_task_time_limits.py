"""Unit tests for 4.P.5 worker soft/hard time limits (F4-020 residual)."""

from __future__ import annotations

import pytest
from celery import Celery
from celery.exceptions import TimeLimitExceeded

from app.celery_app import celery_app as production_celery_app
from app.celery_app import create_celery_app
from app.config import Settings
from app.tasks.base import IbexTask
from app.tasks.billing_reconcile import budget_spent_rollup, reconcile_usage_actuals
from app.tasks.enqueue_dispatch import dispatch_worker_enqueue
from app.tasks.maintenance import retention_sweep


def test_budget_spent_rollup_time_limits() -> None:
    assert budget_spent_rollup.soft_time_limit == 60
    assert budget_spent_rollup.time_limit == 120


def test_reconcile_usage_actuals_time_limits() -> None:
    assert reconcile_usage_actuals.soft_time_limit == 300
    assert reconcile_usage_actuals.time_limit == 600


def test_retention_sweep_time_limits() -> None:
    assert retention_sweep.soft_time_limit == 300
    assert retention_sweep.time_limit == 600


def test_dispatch_worker_enqueue_time_limits() -> None:
    assert dispatch_worker_enqueue.soft_time_limit == 120
    assert dispatch_worker_enqueue.time_limit == 180


def _probe_app() -> Celery:
    return Celery("worker_time_limit_probes")


def _assert_no_unit_probe_tasks(task_name: str | None = None) -> None:
    later_app = create_celery_app(
        Settings(
            broker_url="redis://localhost:6379/1",
            result_backend="redis://localhost:6379/3",
            env="development",
        )
    )
    for app in (production_celery_app, later_app):
        if task_name is not None:
            assert task_name not in app.tasks
        assert not any(name.startswith("tests.unit.") for name in app.tasks)


def test_hard_time_limit_exceeded_is_not_swallowed() -> None:
    """TimeLimitExceeded must propagate through IbexTask (not silently caught)."""
    app = _probe_app()

    @app.task(
        bind=True,
        base=IbexTask,
        name="tests.unit.forced_time_limit",
        soft_time_limit=1,
        time_limit=2,
        shared=False,
    )
    def forced_limit(self: IbexTask) -> None:
        del self
        raise TimeLimitExceeded()

    with pytest.raises(TimeLimitExceeded):
        forced_limit()
    _assert_no_unit_probe_tasks("tests.unit.forced_time_limit")


def test_soft_time_limit_exceeded_is_not_swallowed() -> None:
    """SoftTimeLimitExceeded must also propagate (not in autoretry_for)."""
    from celery.exceptions import SoftTimeLimitExceeded

    assert SoftTimeLimitExceeded not in IbexTask.autoretry_for
    assert TimeLimitExceeded not in IbexTask.autoretry_for
    assert SoftTimeLimitExceeded not in (budget_spent_rollup.autoretry_for or ())
    assert TimeLimitExceeded not in (budget_spent_rollup.autoretry_for or ())

    app = _probe_app()

    @app.task(
        bind=True,
        base=IbexTask,
        name="tests.unit.forced_soft_time_limit",
        soft_time_limit=1,
        time_limit=2,
        shared=False,
    )
    def forced_soft(self: IbexTask) -> None:
        del self
        raise SoftTimeLimitExceeded()

    with pytest.raises(SoftTimeLimitExceeded):
        forced_soft()
    _assert_no_unit_probe_tasks("tests.unit.forced_soft_time_limit")


def test_time_limit_probe_tasks_do_not_leak() -> None:
    _assert_no_unit_probe_tasks()
