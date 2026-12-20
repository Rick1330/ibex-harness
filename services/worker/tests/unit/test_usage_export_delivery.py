"""Unit tests for ADR-0101 usage-export outbox delivery orchestration."""

from __future__ import annotations

from contextlib import asynccontextmanager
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
    sessions = [
        _Session(_Result(rows=rows)),
        *delivery_sessions,
        _Session(_Result(scalar=0)),
    ]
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
