"""Task-wrapper test doubles for the worker outbox dispatch task tests."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.tasks import enqueue_dispatch as task_module


def _install_task_fakes(
    monkeypatch: pytest.MonkeyPatch,
    events: list[tuple[str, asyncio.AbstractEventLoop]],
    deliver: object,
) -> object:
    class _Engine:
        async def dispose(self) -> None:
            events.append(("dispose", asyncio.get_running_loop()))

    factory = object()
    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://localhost/ibex",
            resolved_broker_url="redis://localhost:6379/1",
        ),
    )
    monkeypatch.setattr(task_module, "create_engine", lambda _settings: _Engine())
    monkeypatch.setattr(task_module, "create_session_factory", lambda _engine: factory)
    monkeypatch.setattr(task_module, "deliver_pending_worker_enqueues", deliver)
    return factory
