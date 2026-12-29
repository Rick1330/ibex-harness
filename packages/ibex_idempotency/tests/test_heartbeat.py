"""Unit tests for the shared async claim-lease heartbeat helper."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from ibex_idempotency import HeartbeatOptions, LeaseHeartbeat, start_lease_heartbeat
from ibex_idempotency.heartbeat import _invoke_callback


class _Ledger:
    """Ledger double whose heartbeat behaviour is driven by the test."""

    def __init__(
        self,
        heartbeat: Any,
        *,
        interval: float | None = None,
        **extra: Any,
    ) -> None:
        if interval is not None:
            self.heartbeat_interval_seconds = interval
        self.heartbeat = heartbeat
        for key, value in extra.items():
            setattr(self, key, value)


def _claim() -> SimpleNamespace:
    return SimpleNamespace(org_id="org-1", key="secret-key", request_hash="hash")


def _pending_background_tasks() -> list[asyncio.Task]:
    return [
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task()
        and not task.done()
        and task.get_name() == "ibex-idempotency-lease-heartbeat"
    ]


async def _probe_beat_timing(probe: str, first_seen: asyncio.Event) -> None:
    if probe == "sleep":
        await asyncio.sleep(0.01)
        return
    if probe == "wait_first":
        await asyncio.wait_for(first_seen.wait(), timeout=1.0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("interval", "probe", "expect_beats"),
    [
        (0.05, "sleep", False),
        (0.01, "wait_first", True),
        (60.0, "stop_now", False),
    ],
    ids=["no-beat-before-interval", "beats-after-interval", "stop-during-sleep"],
)
async def test_beat_timing(
    interval: float,
    probe: str,
    expect_beats: bool,
) -> None:
    calls: list[Any] = []
    first_seen = asyncio.Event()

    async def heartbeat(claim: Any) -> bool:
        calls.append(claim)
        first_seen.set()
        return True

    ledger = _Ledger(heartbeat, interval=interval)
    handle = start_lease_heartbeat(ledger, _claim())
    assert isinstance(handle, LeaseHeartbeat)
    assert handle.task is not None
    await _probe_beat_timing(probe, first_seen)
    await handle.stop()
    if expect_beats:
        assert len(calls) >= 1
    else:
        assert calls == []
    assert handle.done()
    assert _pending_background_tasks() == []


@pytest.mark.asyncio
async def test_stop_drains_an_inflight_beat_and_stops_callbacks() -> None:
    events: list[str] = []
    started = asyncio.Event()
    allow = asyncio.Event()

    async def heartbeat(claim: Any) -> bool:
        del claim
        events.append("beat")
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await allow.wait()
            events.append("cleanup")
            raise
        return True

    ledger = _Ledger(heartbeat, interval=0.01)
    handle = start_lease_heartbeat(ledger, _claim())
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(started.wait(), timeout=1.0)

    stop_task = asyncio.create_task(handle.stop())
    await asyncio.sleep(0)
    assert not stop_task.done()
    assert "cleanup" not in events

    allow.set()
    await asyncio.wait_for(stop_task, timeout=1.0)
    assert events == ["beat", "cleanup"]
    await asyncio.sleep(0.03)
    assert events == ["beat", "cleanup"]
    assert _pending_background_tasks() == []


@pytest.mark.asyncio
async def test_error_invokes_on_error_and_continues() -> None:
    errors: list[BaseException] = []
    calls = 0
    second_call = asyncio.Event()

    async def heartbeat(claim: Any) -> bool:
        del claim
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        second_call.set()
        return True

    ledger = _Ledger(heartbeat, interval=0.01)
    handle = start_lease_heartbeat(
        ledger, _claim(), HeartbeatOptions(on_error=errors.append)
    )
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(second_call.wait(), timeout=1.0)
    assert calls >= 2
    assert len(errors) == 1
    assert isinstance(errors[0], RuntimeError)
    await handle.stop()
    assert _pending_background_tasks() == []


@pytest.mark.asyncio
async def test_lost_claim_invokes_on_lost_once_and_stops() -> None:
    calls = 0
    lost = asyncio.Event()
    lost_count = 0

    async def heartbeat(claim: Any) -> bool:
        del claim
        nonlocal calls
        calls += 1
        return False

    def on_lost() -> None:
        nonlocal lost_count
        lost_count += 1
        lost.set()

    ledger = _Ledger(heartbeat, interval=0.01)
    handle = start_lease_heartbeat(
        ledger, _claim(), HeartbeatOptions(on_lost=on_lost)
    )
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(lost.wait(), timeout=1.0)
    await asyncio.sleep(0.05)
    assert calls == 1
    assert lost_count == 1
    assert handle.done()
    await handle.stop()
    assert _pending_background_tasks() == []


@pytest.mark.asyncio
async def test_sync_beat_and_missing_defaults() -> None:
    calls = 0

    def beat() -> bool:
        nonlocal calls
        calls += 1
        return True

    handle = start_lease_heartbeat(
        _Ledger(AsyncMock()),
        _claim(),
        HeartbeatOptions(interval_seconds=0.01, beat=beat),
    )
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.sleep(0.03)
    assert calls >= 1
    await handle.stop()

    no_interval = _Ledger(AsyncMock())
    assert start_lease_heartbeat(no_interval, _claim()) is None


@pytest.mark.asyncio
async def test_error_and_lost_without_callbacks_and_async_callback() -> None:
    state = {"calls": 0}
    finished = asyncio.Event()

    async def error_then_lost(claim: Any) -> bool:
        del claim
        state["calls"] += 1
        if state["calls"] == 1:
            raise RuntimeError("boom")
        finished.set()
        return False

    ledger = _Ledger(error_then_lost, interval=0.01)
    handle = start_lease_heartbeat(ledger, _claim())
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(finished.wait(), timeout=1.0)
    await handle.stop()
    assert state["calls"] == 2

    async_errors: list[BaseException] = []

    async def on_error_async(exc: BaseException) -> None:
        await asyncio.sleep(0)
        async_errors.append(exc)
        raise RuntimeError("callback failure")

    calls = {"n": 0}

    async def raise_once(claim: Any) -> bool:
        del claim
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("first")
        return False

    handle = start_lease_heartbeat(
        _Ledger(raise_once, interval=0.01),
        _claim(),
        HeartbeatOptions(on_error=on_error_async),
    )
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.sleep(0.05)
    await handle.stop()
    assert async_errors and isinstance(async_errors[0], ValueError)


@pytest.mark.asyncio
async def test_returns_none_for_unsupported_ledger() -> None:
    claim = _claim()
    assert start_lease_heartbeat(SimpleNamespace(), claim) is None
    assert (
        start_lease_heartbeat(
            SimpleNamespace(heartbeat=AsyncMock(), heartbeat_interval_seconds=1.0),
            claim,
            HeartbeatOptions(interval_seconds=0),
        )
        is None
    )
    assert (
        start_lease_heartbeat(
            SimpleNamespace(heartbeat=AsyncMock(), heartbeat_interval_seconds=0),
            claim,
        )
        is None
    )
    assert (
        start_lease_heartbeat(
            SimpleNamespace(heartbeat=AsyncMock(), heartbeat_interval_seconds=-1),
            claim,
        )
        is None
    )
    assert (
        start_lease_heartbeat(
            SimpleNamespace(heartbeat=AsyncMock(), heartbeat_interval_seconds="soon"),
            claim,
        )
        is None
    )


@pytest.mark.asyncio
async def test_stop_is_idempotent() -> None:
    async def heartbeat(claim: Any) -> bool:
        del claim
        return True

    ledger = _Ledger(heartbeat, interval=60.0)
    handle = start_lease_heartbeat(ledger, _claim())
    assert isinstance(handle, LeaseHeartbeat)
    await handle.stop()
    await handle.stop()
    assert handle.done()


@pytest.mark.asyncio
async def test_beat_override_and_explicit_interval() -> None:
    calls: list[str] = []
    seen = asyncio.Event()

    async def beat() -> bool:
        calls.append("beat")
        seen.set()
        return True

    ledger = _Ledger(AsyncMock(), interval=60.0)
    handle = start_lease_heartbeat(
        ledger, _claim(), HeartbeatOptions(interval_seconds=0.01, beat=beat)
    )
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(seen.wait(), timeout=1.0)
    assert calls
    ledger.heartbeat.assert_not_awaited()
    await handle.stop()


@pytest.mark.asyncio
async def test_caller_cancellation_during_stop_drains_then_propagates() -> None:
    events: list[str] = []
    started = asyncio.Event()
    stopping = asyncio.Event()
    allow = asyncio.Event()

    async def heartbeat(claim: Any) -> bool:
        del claim
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopping.set()
            await allow.wait()
            events.append("cleanup")
            raise
        return True

    ledger = _Ledger(heartbeat, interval=0.01)
    handle = start_lease_heartbeat(ledger, _claim())
    assert isinstance(handle, LeaseHeartbeat)
    await asyncio.wait_for(started.wait(), timeout=1.0)

    async def stopper() -> None:
        await handle.stop()

    task = asyncio.create_task(stopper())
    await asyncio.wait_for(stopping.wait(), timeout=1.0)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    assert "cleanup" not in events

    allow.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=1.0)
    assert events == ["cleanup"]
    assert handle.done()
    assert _pending_background_tasks() == []


@pytest.mark.asyncio
async def test_invoke_callback_reraises_cancellation() -> None:
    async def cancelling_callback(*_args: Any) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await _invoke_callback(cancelling_callback)
