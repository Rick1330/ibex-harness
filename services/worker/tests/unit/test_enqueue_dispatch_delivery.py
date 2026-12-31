"""Delivery-phase tests for the durable worker-enqueue outbox dispatcher."""

from __future__ import annotations

import asyncio
import json
import threading
from contextlib import suppress
from typing import Any

import pytest
from _enqueue_dispatch_support import (
    _TURN_TEXT,
    _install_sessions,
    _recording_publisher,
    _Result,
    _row,
    _run_single_row,
    _Session,
)

from app import enqueue_dispatch as mod


@pytest.mark.asyncio
async def test_claim_rows_uses_limit_one_and_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session(_Result(rows=[]))
    _install_sessions(monkeypatch, [session])
    await mod._claim_rows(object())  # type: ignore[arg-type]
    sql, params = session.calls[0]
    assert "worker_enqueue_outbox_claim_pending" in sql
    assert params == {"limit": 1, "lease_seconds": 60.0}


def test_publish_extraction_task_uses_preassigned_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class _Task:
        def apply_async(self, **kwargs: Any) -> None:
            calls.append(kwargs)

    from app.tasks import extraction as extraction_module

    monkeypatch.setattr(extraction_module, "extract_session_memories", _Task())
    mod.publish_extraction_task({"org_id": "x"}, "task-id")
    assert calls == [
        {"kwargs": {"org_id": "x"}, "task_id": "task-id", "retry": False}
    ]


@pytest.mark.asyncio
async def test_begin_fence_false_skips_without_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row()
    out, session = await _run_single_row(monkeypatch, row, [_Result(scalar=False)])
    assert out["claimed"] == 1
    assert out["skipped"] == 1
    assert out["dispatched"] == 0
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_ack_fence_false_skips_after_publish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row()
    calls: list[tuple[dict[str, Any], str]] = []
    out, session = await _run_single_row(
        monkeypatch,
        row,
        [_Result(scalar=True), _Result(scalar=False)],
        _recording_publisher(calls),
    )
    assert out["skipped"] == 1
    assert out["dispatched"] == 0
    assert len(calls) == 1
    assert len(session.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("as_json", [True, False], ids=["jsonb-string", "jsonb-map"])
async def test_publish_success_acks_and_dispatches(
    monkeypatch: pytest.MonkeyPatch, as_json: bool
) -> None:
    row = _row()
    if not as_json:
        row["payload"] = json.loads(row["payload"])
    calls: list[tuple[dict[str, Any], str]] = []
    out, _ = await _run_single_row(
        monkeypatch,
        row,
        [_Result(scalar=True), _Result(scalar=True)],
        _recording_publisher(calls),
    )
    assert out["claimed"] == 1
    assert out["dispatched"] == 1
    assert len(calls) == 1
    assert calls[0][1] == row["task_id"]
    assert calls[0][0]["org_id"] == row["org_id"]
    assert calls[0][0]["turns"][0]["content"] == _TURN_TEXT


@pytest.mark.asyncio
async def test_publish_error_at_attempt_eight_poisons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _row({"attempts": 8})

    def _publish(_kwargs: dict[str, Any], _task_id: str) -> None:
        raise RuntimeError("broker down with private turn text")

    out, session = await _run_single_row(
        monkeypatch, row, [_Result(scalar=True), _Result()], _publish
    )
    assert out["poisoned"] == 1
    assert out["failed"] == 0
    _, params = session.calls[1]
    assert params["error"] == "publish_failed:RuntimeError"
    assert params["delay_seconds"] == 0.0


@pytest.mark.asyncio
async def test_publish_with_fence_waits_for_thread_on_cancellation() -> None:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def _blocking_publish(_kwargs: dict[str, Any], _task_id: str) -> None:
        started.set()
        release.wait(5)
        finished.set()

    ctx = mod._DispatchContext(
        session_factory=object(),  # type: ignore[arg-type]
        publisher=_blocking_publish,
        rng=lambda: 0.0,
    )
    task = asyncio.create_task(mod._publish_with_fence(ctx, {}, "task-id"))
    try:
        await asyncio.wait_for(asyncio.to_thread(started.wait, 2), timeout=3)
        task.cancel()
        await asyncio.sleep(0.05)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=3)
        assert finished.is_set()
    finally:
        release.set()
        if not task.done():
            with suppress(BaseException):
                await asyncio.wait_for(task, timeout=3)
