"""Unit tests for ADR-0101 usage-export outbox delivery orchestration."""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app import usage_export as mod


class _Result:
    def __init__(
        self, *, rows: list[dict[str, Any]] | None = None, scalar: object = False
    ) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _Result:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows

    def scalar_one(self) -> object:
        return self._scalar


class _Session:
    def __init__(self, *results: _Result) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, object]] = []

    async def execute(self, statement: object, params: object = None) -> _Result:
        self.calls.append((str(statement), params))
        if self.results:
            return self.results.pop(0)
        return _Result()


def _row(**overrides: object) -> dict[str, Any]:
    row: dict[str, Any] = {
        "event_id": str(uuid4()),
        "org_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "request_id": str(uuid4()),
        "provider": "openai",
        "model": "gpt-4o-mini",
        "original_model": None,
        "fallback_model": None,
        "fallback_reason": "",
        "input_tokens": 10,
        "output_tokens": 20,
        "total_tokens": 30,
        "estimated_cost_cents": 5,
        "rate_card_version": "1",
        "completeness": "complete",
        "occurred_at": datetime(2026, 12, 20, tzinfo=UTC),
        "attempts": 1,
    }
    row.update(overrides)
    return row


def _install_sessions(monkeypatch: pytest.MonkeyPatch, sessions: list[_Session]) -> None:
    @asynccontextmanager
    async def _scope(_factory: object):
        yield sessions.pop(0)

    monkeypatch.setattr(mod, "session_as_usage_export", _scope)


async def _deliver(
    monkeypatch: pytest.MonkeyPatch,
    rows: list[dict[str, Any]],
    delivery_sessions: list[_Session],
    insert: object,
) -> dict[str, int]:
    sessions: list[_Session] = []
    for row, delivery_session in zip(rows, delivery_sessions, strict=True):
        sessions.append(_Session(_Result(rows=[row])))
        sessions.append(delivery_session)
    sessions.append(_Session(_Result(rows=[])))
    sessions.append(_Session(_Result(scalar=0)))
    _install_sessions(monkeypatch, sessions)
    monkeypatch.setattr(mod, "insert_usage_fact_event", insert)
    return await mod.deliver_pending_usage_events(
        object(),  # type: ignore[arg-type]
        clickhouse_dsn="clickhouse://localhost:8123/ibex",
        client=object(),  # type: ignore[arg-type]
    )


def _insert_ok(calls: list[object]) -> object:
    def _insert(*, dsn: str, event: object, client: object) -> None:
        del dsn, client
        calls.append(event)

    return _insert


def _insert_raises(exc: Exception) -> object:
    def _insert(*, dsn: str, event: object, client: object) -> None:
        del dsn, event, client
        raise exc

    return _insert


def _unexpected_insert(*, dsn: str, event: object, client: object) -> None:
    del dsn, event, client
    raise AssertionError("insert must not be called")


@pytest.mark.asyncio
async def test_deliver_claims_projects_and_prunes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []
    session = _Session(_Result(scalar=True), _Result(scalar=True))
    out = await _deliver(monkeypatch, [_row()], [session], _insert_ok(calls))
    assert out["delivered"] == 1
    assert out["failed"] == 0
    assert out["poisoned"] == 0
    assert out["skipped"] == 0
    assert out["pruned_poison"] == 0
    assert len(calls) == 1
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_deliver_skips_when_begin_fence_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session(_Result(scalar=False))
    out = await _deliver(monkeypatch, [_row()], [session], _unexpected_insert)
    assert out["skipped"] == 1
    assert out["delivered"] == 0
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_deliver_skips_when_ack_fence_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []
    session = _Session(_Result(scalar=True), _Result(scalar=False))
    out = await _deliver(monkeypatch, [_row()], [session], _insert_ok(calls))
    assert out["skipped"] == 1
    assert out["delivered"] == 0
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_deliver_validation_error_poisons_row(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session(_Result(scalar=True), _Result())
    out = await _deliver(monkeypatch, [_row(provider=" ")], [session], _unexpected_insert)
    assert out["poisoned"] == 1
    assert out["delivered"] == 0
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_deliver_permanent_error_poisons_row(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session(_Result(scalar=True), _Result())
    insert = _insert_raises(mod.UsageExportPermanentError("clickhouse_status_400"))
    out = await _deliver(monkeypatch, [_row()], [session], insert)
    assert out["poisoned"] == 1
    assert out["failed"] == 0
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_deliver_transient_error_retries_until_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retry_session = _Session(_Result(scalar=True), _Result())
    exhausted_session = _Session(_Result(scalar=True), _Result())
    insert = _insert_raises(mod.UsageExportTransientError("clickhouse_status_503"))
    rows = [_row(attempts=1), _row(attempts=8)]
    out = await _deliver(monkeypatch, rows, [retry_session, exhausted_session], insert)
    assert out["failed"] == 1
    assert out["poisoned"] == 1
    assert out["delivered"] == 0
    assert len(retry_session.calls) == 2
    assert len(exhausted_session.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("dsn", ["", "   "])
async def test_deliver_rejects_blank_dsn(dsn: str) -> None:
    with pytest.raises(ValueError, match="clickhouse_dsn is required"):
        await mod.deliver_pending_usage_events(
            object(),  # type: ignore[arg-type]
            clickhouse_dsn=dsn,
        )


@pytest.mark.asyncio
async def test_deliver_rejects_invalid_dsn_before_claiming(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claimed = False

    async def _claim(*_args: object, **_kwargs: object) -> list[dict[str, Any]]:
        nonlocal claimed
        claimed = True
        return []

    monkeypatch.setattr(mod, "_claim_rows", _claim)
    with pytest.raises(mod.UsageExportTransientError, match="clickhouse_dsn_invalid"):
        await mod.deliver_pending_usage_events(
            object(),  # type: ignore[arg-type]
            clickhouse_dsn="localhost:8123",
        )
    assert not claimed, "a malformed DSN must not claim and poison outbox rows"


@pytest.mark.asyncio
async def test_deliver_auth_error_prunes_without_marking_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    claim_session = _Session(_Result(rows=[_row()]))
    delivery_session = _Session(_Result(scalar=True), _Result())
    prune_session = _Session(_Result(scalar=2))
    _install_sessions(monkeypatch, [claim_session, delivery_session, prune_session])
    monkeypatch.setattr(
        mod,
        "insert_usage_fact_event",
        _insert_raises(mod.UsageExportAuthError("clickhouse_status_401")),
    )
    with pytest.raises(mod.UsageExportAuthError, match="clickhouse_status_401"):
        await mod.deliver_pending_usage_events(
            object(),  # type: ignore[arg-type]
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
            client=object(),  # type: ignore[arg-type]
        )
    assert len(claim_session.calls) == 1
    assert len(delivery_session.calls) == 1  # begin_delivery only; no mark/ack
    assert len(prune_session.calls) == 1


@pytest.mark.asyncio
async def test_deliver_claims_one_row_at_a_time_up_to_batch_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [_row() for _ in range(mod.DELIVERY_BATCH_SIZE + 1)]
    claim_limits: list[int] = []

    async def _claim(_factory: object, *, limit: int = 1) -> list[dict[str, Any]]:
        claim_limits.append(limit)
        return [rows.pop(0)] if rows else []

    async def _deliver_one(_ctx: object, _row: dict[str, Any]) -> str:
        return "delivered"

    async def _prune(_factory: object) -> int:
        return 0

    monkeypatch.setattr(mod, "_claim_rows", _claim)
    monkeypatch.setattr(mod, "_deliver_one", _deliver_one)
    monkeypatch.setattr(mod, "prune_poison_usage_events", _prune)
    out = await mod.deliver_pending_usage_events(
        object(),  # type: ignore[arg-type]
        clickhouse_dsn="clickhouse://localhost:8123/ibex",
        client=object(),  # type: ignore[arg-type]
    )
    assert out["delivered"] == mod.DELIVERY_BATCH_SIZE
    assert out["pruned_poison"] == 0
    assert claim_limits == [1] * mod.DELIVERY_BATCH_SIZE
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_deliver_records_outcome_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = iter(["delivered", "failed", "poisoned", "skipped"])
    rows = [_row(), _row(), _row(), _row()]

    async def _claim(_factory: object, *, limit: int = 1) -> list[dict[str, Any]]:
        assert limit == 1
        return [rows.pop(0)] if rows else []

    async def _deliver_one(_ctx: object, _row: dict[str, Any]) -> str:
        return next(outcomes)

    async def _prune(_factory: object) -> int:
        return 0

    labels = ("delivered", "failed", "poisoned", "skipped")
    before = {
        outcome: mod.USAGE_EXPORT_OUTCOME_COUNTER.labels(outcome=outcome)._value.get()  # type: ignore[attr-defined]
        for outcome in labels
    }
    monkeypatch.setattr(mod, "_claim_rows", _claim)
    monkeypatch.setattr(mod, "_deliver_one", _deliver_one)
    monkeypatch.setattr(mod, "prune_poison_usage_events", _prune)
    out = await mod.deliver_pending_usage_events(
        object(),  # type: ignore[arg-type]
        clickhouse_dsn="clickhouse://localhost:8123/ibex",
        client=object(),  # type: ignore[arg-type]
    )
    assert out == {
        "delivered": 1,
        "failed": 1,
        "poisoned": 1,
        "skipped": 1,
        "pruned_poison": 0,
    }
    for outcome, before_value in before.items():
        after = mod.USAGE_EXPORT_OUTCOME_COUNTER.labels(outcome=outcome)._value.get()  # type: ignore[attr-defined]
        assert after - before_value == 1


@pytest.mark.asyncio
async def test_insert_with_fence_waits_for_thread_on_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def _blocking_insert(
        *, dsn: str, event: object, client: object
    ) -> None:
        del dsn, event, client
        started.set()
        release.wait(5)
        finished.set()

    monkeypatch.setattr(mod, "insert_usage_fact_event", _blocking_insert)
    event = mod.usage_fact_from_outbox_row(_row())
    ctx = mod._DeliveryContext(
        session_factory=object(),  # type: ignore[arg-type]
        clickhouse_dsn="clickhouse://localhost:8123/ibex",
        client=object(),  # type: ignore[arg-type]
        max_attempts=1,
    )
    task = asyncio.create_task(mod._insert_with_fence(ctx, event))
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


@pytest.mark.asyncio
async def test_wait_for_insert_task_re_raises_cancellation_after_finish() -> None:
    insert_future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    waiter = asyncio.create_task(
        mod._wait_for_insert_task(insert_future)  # type: ignore[arg-type]
    )
    await asyncio.sleep(0)
    waiter.cancel()
    await asyncio.sleep(0)
    assert not waiter.done()
    insert_future.set_result(None)
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(waiter, timeout=3)


@pytest.mark.asyncio
async def test_wait_for_insert_task_stops_when_insert_raises() -> None:
    insert_future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    waiter = asyncio.create_task(
        mod._wait_for_insert_task(insert_future)  # type: ignore[arg-type]
    )
    await asyncio.sleep(0)
    insert_future.set_exception(RuntimeError("insert failed"))
    await asyncio.wait_for(waiter, timeout=3)
    assert isinstance(insert_future.exception(), RuntimeError)
