"""Unit tests for the claim-lease heartbeat around management mutations."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from ibex_idempotency import ClaimToken, LedgerError

from app.errors import ApiError
from app.schemas.agents import AgentResponse
from tests.unit.idempotency_test_support import (
    _agent_response,
    _claim,
    _EventSession,
    _gate,
    _owned,
    _recording_ledger,
    _run_keyed,
)


def _heartbeat_ledger(
    org_id: UUID,
    agent_id: UUID,
    events: list[str],
    *,
    result: bool = True,
) -> tuple[SimpleNamespace, ClaimToken]:
    ledger, claim = _recording_ledger(org_id, agent_id, events)
    ledger.heartbeat_interval_seconds = 0.01

    async def _heartbeat(c: ClaimToken) -> bool:
        assert c == claim
        events.append("heartbeat")
        return result

    ledger.heartbeat = AsyncMock(side_effect=_heartbeat)
    return ledger, claim


def _blocking_heartbeat_ledger(
    org_id: UUID, agent_id: UUID, events: list[str]
) -> tuple[SimpleNamespace, ClaimToken, asyncio.Event]:
    ledger, claim = _recording_ledger(org_id, agent_id, events)
    ledger.heartbeat_interval_seconds = 0.01
    started = asyncio.Event()

    async def _heartbeat(c: ClaimToken) -> bool:
        assert c == claim
        events.append("heartbeat")
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            events.append("heartbeat-cleanup")
        return True

    ledger.heartbeat = AsyncMock(side_effect=_heartbeat)
    return ledger, claim, started


def _pending_difference(before: set[asyncio.Task]) -> list[asyncio.Task]:
    return [
        task
        for task in set(asyncio.all_tasks()) - before
        if not task.done()
    ]


@pytest.mark.asyncio
async def test_slow_mutation_is_heartbeated_before_finalize() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _heartbeat_ledger(org_id, agent_id, events)
    agent: AgentResponse = _agent_response(org_id=org_id, agent_id=agent_id)
    before = set(asyncio.all_tasks())

    async def _mutate() -> AgentResponse:
        events.append("mutate-start")
        await asyncio.sleep(0.06)
        events.append("mutate-end")
        return agent

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    await asyncio.sleep(0)
    assert ledger.heartbeat.await_count >= 1
    assert events.index("mutate-start") < events.index("heartbeat")
    assert events.index("heartbeat") < events.index("mutate-end")
    assert events.index("mutate-end") < events.index("finalize")
    assert events.index("finalize") < events.index("commit")
    assert _pending_difference(before) == []


@pytest.mark.asyncio
async def test_heartbeat_stops_after_the_claim_is_lost() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _heartbeat_ledger(
        org_id, agent_id, events, result=False
    )
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    first_seen = asyncio.Event()

    async def _heartbeat(c: ClaimToken) -> bool:
        assert c == _claim_token
        events.append("heartbeat")
        first_seen.set()
        return False

    ledger.heartbeat = AsyncMock(side_effect=_heartbeat)

    async def _mutate() -> AgentResponse:
        await asyncio.wait_for(first_seen.wait(), timeout=1.0)
        # Give a broken loop ample time to call heartbeat again.
        await asyncio.sleep(0.05)
        return agent

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    assert ledger.heartbeat.await_count == 1


@pytest.mark.asyncio
async def test_heartbeat_ledger_error_is_logged_and_does_not_fail_the_mutation(
    caplog,
) -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _heartbeat_ledger(org_id, agent_id, events)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    second_call = asyncio.Event()
    calls = 0

    async def _heartbeat(c: ClaimToken) -> bool:
        nonlocal calls
        assert c == _claim_token
        calls += 1
        if calls == 2:
            second_call.set()
        raise LedgerError("heartbeat down")

    ledger.heartbeat = AsyncMock(side_effect=_heartbeat)

    async def _mutate() -> AgentResponse:
        await asyncio.wait_for(second_call.wait(), timeout=1.0)
        return agent

    caplog.set_level("WARNING", logger="app.idempotency")
    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    assert calls >= 2
    assert "heartbeat failed" in caplog.text
    assert "unit-key" not in caplog.text


@pytest.mark.asyncio
async def test_raising_mutation_cancels_heartbeat_and_releases() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, claim, first_seen = _blocking_heartbeat_ledger(
        org_id, agent_id, events
    )
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    before = set(asyncio.all_tasks())
    release_saw_cleanup: list[bool] = []

    async def _release(c: ClaimToken) -> None:
        assert c == claim
        release_saw_cleanup.append("heartbeat-cleanup" in events)
        events.append("release")

    ledger.release = AsyncMock(side_effect=_release)

    async def _mutate() -> AgentResponse:
        await asyncio.wait_for(first_seen.wait(), timeout=1.0)
        raise ApiError(code="AGENT_HAS_SESSIONS", message="busy")

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    with pytest.raises(ApiError):
        await _run_keyed(gate, _mutate, agent)

    # The heartbeat must be fully stopped before the claim is released.
    assert release_saw_cleanup == [True]
    assert events.index("heartbeat-cleanup") < events.index("release")
    assert "finalize" not in events
    ledger.release.assert_awaited_once()
    ledger.finalize_in_transaction.assert_not_awaited()
    await asyncio.sleep(0.05)
    assert ledger.heartbeat.await_count == 1
    assert _pending_difference(before) == []


@pytest.mark.asyncio
async def test_request_cancellation_during_heartbeat_shutdown_rolls_back() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, claim = _recording_ledger(org_id, agent_id, events)
    ledger.heartbeat_interval_seconds = 0.01
    started = asyncio.Event()
    stopping = asyncio.Event()
    allow_stop = asyncio.Event()

    async def _heartbeat(c: ClaimToken) -> bool:
        assert c == claim
        events.append("heartbeat")
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            events.append("heartbeat-cancelled")
            stopping.set()
            await allow_stop.wait()
            raise
        finally:
            events.append("heartbeat-cleanup")
        return True

    ledger.heartbeat = AsyncMock(side_effect=_heartbeat)
    agent = _agent_response(org_id=org_id, agent_id=agent_id)
    before = set(asyncio.all_tasks())

    async def _mutate() -> AgentResponse:
        await asyncio.wait_for(started.wait(), timeout=1.0)
        return agent

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    request = asyncio.create_task(_run_keyed(gate, _mutate, agent))
    await asyncio.wait_for(stopping.wait(), timeout=1.0)
    request.cancel()
    # Yield so the cancellation reaches _stop_heartbeat while the heartbeat
    # is still blocked in cleanup; nothing may unwind until it releases.
    await asyncio.sleep(0)
    assert not request.done()
    assert "heartbeat-cleanup" not in events
    assert "rollback" not in events
    assert "release" not in events
    allow_stop.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(request, timeout=1.0)

    assert "heartbeat-cancelled" in events
    assert "finalize" not in events
    assert "commit" not in events
    assert events.index("heartbeat-cleanup") < events.index("rollback")
    assert events.index("heartbeat-cleanup") < events.index("release")
    assert ledger.release.await_count == 1
    ledger.finalize_in_transaction.assert_not_awaited()
    await asyncio.sleep(0.05)
    assert _pending_difference(before) == []


@pytest.mark.asyncio
async def test_fast_mutation_with_long_interval_never_heartbeats() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    ledger, _claim_token = _heartbeat_ledger(org_id, agent_id, events)
    ledger.heartbeat_interval_seconds = 120.0
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _mutate() -> AgentResponse:
        events.append("mutate")
        return agent

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    ledger.heartbeat.assert_not_awaited()


@pytest.mark.asyncio
async def test_ledger_without_heartbeat_support_still_runs_mutation() -> None:
    """Backward-compatible doubles without heartbeat are not forced to add it."""
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    session = _EventSession(events)
    claim = _claim(org_id, agent_id)
    ledger = SimpleNamespace(
        claim=AsyncMock(return_value=_owned(claim)),
        finalize_in_transaction=AsyncMock(),
        release=AsyncMock(),
    )
    agent = _agent_response(org_id=org_id, agent_id=agent_id)

    async def _mutate() -> AgentResponse:
        events.append("mutate")
        return agent

    gate = _gate((org_id, agent_id), session, key="unit-key", ledger=ledger)
    result = await _run_keyed(gate, _mutate, agent)

    assert result is agent
    assert events == ["mutate", "commit"]
    ledger.finalize_in_transaction.assert_awaited_once()
