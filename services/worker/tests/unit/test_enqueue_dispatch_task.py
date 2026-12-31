"""Celery task wrapper tests for the worker outbox dispatch task."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from _enqueue_dispatch_task_support import _install_task_fakes
from celery.exceptions import SoftTimeLimitExceeded

from app.tasks import enqueue_dispatch as task_module


@pytest.mark.parametrize(
    "settings,expected",
    [
        pytest.param(
            SimpleNamespace(
                database_url=None, resolved_broker_url="redis://localhost:6379/1"
            ),
            {"status": "skipped", "reason": "missing_dsn"},
            id="missing-dsn",
        ),
        pytest.param(
            SimpleNamespace(
                database_url="postgres://localhost/ibex",
                resolved_broker_url=None,
                broker_url=None,
                redis_url=None,
            ),
            {"status": "skipped", "reason": "missing_broker"},
            id="missing-broker",
        ),
    ],
)
def test_task_skips_missing_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    settings: SimpleNamespace,
    expected: dict[str, str],
) -> None:
    monkeypatch.setattr(task_module, "get_settings", lambda: settings)
    assert task_module.dispatch_worker_enqueue.run() == expected


def test_task_runs_delivery_and_dispose_in_one_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []

    async def _deliver(*, session_factory: object) -> dict[str, int]:
        assert session_factory is factory
        events.append(("deliver", asyncio.get_running_loop()))
        return {"claimed": 1, "dispatched": 1}

    factory = _install_task_fakes(monkeypatch, events, _deliver)
    result = task_module.dispatch_worker_enqueue.run()
    assert result == {
        "status": "ok",
        "claimed": 1,
        "dispatched": 1,
        "failed": 0,
        "poisoned": 0,
        "skipped": 0,
        "pruned_poison": 0,
    }
    assert [name for name, _loop in events] == ["deliver", "dispose"]
    assert events[0][1] is events[1][1]


def test_task_soft_time_limit_is_not_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []

    async def _deliver(**_kwargs: object) -> dict[str, int]:
        raise SoftTimeLimitExceeded()

    _install_task_fakes(monkeypatch, events, _deliver)
    with pytest.raises(SoftTimeLimitExceeded):
        task_module.dispatch_worker_enqueue.run()
    assert [name for name, _loop in events] == ["dispose"]
