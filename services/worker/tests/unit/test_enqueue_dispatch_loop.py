"""Dispatch loop orchestration, pruning, and counter tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from _enqueue_dispatch_support import (
    _install_sessions,
    _Result,
    _row,
    _Session,
    _unexpected_publish,
)

from app import enqueue_dispatch as mod


@pytest.mark.asyncio
async def test_dispatch_claims_at_most_one_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [_row() for _ in range(mod.DISPATCH_BATCH_SIZE + 1)]
    limits: list[int] = []

    async def _claim(_factory: object, *, limit: int = 1) -> list[dict[str, Any]]:
        limits.append(limit)
        return [rows.pop(0)] if rows else []

    async def _deliver_one(_ctx: object, _row: dict[str, Any]) -> str:
        return "dispatched"

    async def _prune(_factory: object, *, now: object = None) -> int:
        del _factory, now
        return 0

    monkeypatch.setattr(mod, "_claim_rows", _claim)
    monkeypatch.setattr(mod, "_deliver_one", _deliver_one)
    monkeypatch.setattr(mod, "prune_poison_worker_enqueues", _prune)
    out = await mod.deliver_pending_worker_enqueues(
        object(),  # type: ignore[arg-type]
        config=mod.DispatchConfig(publisher=_unexpected_publish),
    )
    assert out["claimed"] == mod.DISPATCH_BATCH_SIZE
    assert out["dispatched"] == mod.DISPATCH_BATCH_SIZE
    assert limits == [1] * mod.DISPATCH_BATCH_SIZE
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_deliver_passes_now_to_prune_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    calls: list[tuple[object, object]] = []

    async def _claim(_factory: object, *, limit: int = 1) -> list[dict[str, Any]]:
        del limit
        return []

    async def _prune(factory: object, *, now: object = None) -> int:
        calls.append((factory, now))
        return 0

    monkeypatch.setattr(mod, "_claim_rows", _claim)
    monkeypatch.setattr(mod, "prune_poison_worker_enqueues", _prune)
    factory = object()
    await mod.deliver_pending_worker_enqueues(
        factory,  # type: ignore[arg-type]
        config=mod.DispatchConfig(publisher=_unexpected_publish, now=now),
    )
    assert calls == [(factory, now)]


@pytest.mark.asyncio
async def test_prune_poison_floor_and_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    session = _Session(_Result(scalar=3))
    _install_sessions(monkeypatch, [session])
    before = mod.ENQUEUE_DISPATCH_OUTCOME_COUNTER.labels(
        outcome="pruned_poison"
    )._value.get()  # type: ignore[attr-defined]
    deleted = await mod.prune_poison_worker_enqueues(
        object(), now=now  # type: ignore[arg-type]
    )
    after = mod.ENQUEUE_DISPATCH_OUTCOME_COUNTER.labels(
        outcome="pruned_poison"
    )._value.get()  # type: ignore[attr-defined]
    assert deleted == 3
    assert after - before == 3
    sql, params = session.calls[0]
    assert "worker_enqueue_outbox_prune_poison" in sql
    assert params["before"] == now - timedelta(days=30)


@pytest.mark.asyncio
async def test_deliver_records_claimed_and_outcome_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outcomes = iter(["dispatched", "failed", "poisoned", "skipped"])
    rows = [_row() for _ in range(4)]

    async def _claim(_factory: object, *, limit: int = 1) -> list[dict[str, Any]]:
        assert limit == 1
        return [rows.pop(0)] if rows else []

    async def _deliver_one(_ctx: object, _row: dict[str, Any]) -> str:
        return next(outcomes)

    async def _prune(_factory: object, *, now: object = None) -> int:
        del _factory, now
        return 0

    labels = ("claimed", "dispatched", "failed", "poisoned", "skipped")
    before = {
        label: mod.ENQUEUE_DISPATCH_OUTCOME_COUNTER.labels(
            outcome=label
        )._value.get()  # type: ignore[attr-defined]
        for label in labels
    }
    monkeypatch.setattr(mod, "_claim_rows", _claim)
    monkeypatch.setattr(mod, "_deliver_one", _deliver_one)
    monkeypatch.setattr(mod, "prune_poison_worker_enqueues", _prune)
    out = await mod.deliver_pending_worker_enqueues(
        object(),  # type: ignore[arg-type]
        config=mod.DispatchConfig(publisher=_unexpected_publish),
    )
    assert out == {
        "claimed": 4,
        "dispatched": 1,
        "failed": 1,
        "poisoned": 1,
        "skipped": 1,
        "pruned_poison": 0,
    }
    expected_delta = {
        "claimed": 4,
        "dispatched": 1,
        "failed": 1,
        "poisoned": 1,
        "skipped": 1,
    }
    for label, delta in expected_delta.items():
        after = mod.ENQUEUE_DISPATCH_OUTCOME_COUNTER.labels(
            outcome=label
        )._value.get()  # type: ignore[attr-defined]
        assert after - before[label] == delta
