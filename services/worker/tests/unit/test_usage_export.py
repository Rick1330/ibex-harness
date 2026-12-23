"""Unit tests for ADR-0101 usage-export ClickHouse delivery and task wiring."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.tasks import usage_export as task_module
from app.usage_export import (
    DELIVERY_BATCH_SIZE,
    DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS,
    MAX_DELIVERY_ATTEMPTS,
    POISON_RETENTION_DAYS,
    UsageExportAuthError,
    UsageExportPermanentError,
    UsageExportTransientError,
    _retry_delay,
    insert_usage_fact_event,
)
from app.usage_fact_contract import UsageFactEvent, usage_export_event_id


class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


class _Client:
    def __init__(self, *, status_code: int = 200, exc: Exception | None = None) -> None:
        self.status_code = status_code
        self.exc = exc
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> _Response:
        if self.exc is not None:
            raise self.exc
        self.calls.append({"url": url, **kwargs})
        return _Response(self.status_code)


def _event() -> UsageFactEvent:
    org_id = uuid4()
    return UsageFactEvent(
        event_id=usage_export_event_id(
            org_id=org_id, reservation_id=uuid4(), finalized_version=1
        ),
        org_id=org_id,
        agent_id=uuid4(),
        request_id=str(uuid4()),
        provider="openai",
        model="gpt-4o-mini",
        original_model=None,
        fallback_model=None,
        fallback_reason="",
        input_tokens=10,
        output_tokens=20,
        total_tokens=30,
        estimated_cost_cents=5,
        rate_card_version="2",
        completeness="complete",
        occurred_at=datetime(2026, 12, 20, tzinfo=UTC),
    )


def test_insert_usage_fact_event_posts_explicit_org_row() -> None:
    event = _event()
    client = _Client()
    insert_usage_fact_event(
        dsn="clickhouse://user:pass@localhost:8123/ibex",
        event=event,
        client=client,  # type: ignore[arg-type]
    )
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["url"] == "http://localhost:8123/"
    assert "INSERT INTO ibex.usage_fact_events" in call["params"]["query"]
    row = json.loads(call["content"])
    assert row["org_id"] == str(event.org_id)
    assert row["event_id"] == str(event.event_id)
    assert row["actual_cost_cents"] is None
    assert "content" not in row
    assert "prompt" not in row


@pytest.mark.parametrize("status", [200, 201, 204])
def test_insert_usage_fact_event_accepts_2xx_statuses(status: int) -> None:
    client = _Client(status_code=status)
    insert_usage_fact_event(
        dsn="clickhouse://localhost:8123/ibex",
        event=_event(),
        client=client,  # type: ignore[arg-type]
    )
    assert len(client.calls) == 1


@pytest.mark.parametrize("status", [301, 308, 404, 408, 429, 500, 503])
def test_insert_usage_fact_event_transient_http_statuses(status: int) -> None:
    client = _Client(status_code=status)
    event = _event()
    with pytest.raises(UsageExportTransientError, match=f"clickhouse_status_{status}"):
        insert_usage_fact_event(
            dsn="clickhouse://localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("status", [401, 403])
def test_insert_usage_fact_event_auth_rejected_statuses(status: int) -> None:
    client = _Client(status_code=status)
    event = _event()
    with pytest.raises(UsageExportAuthError, match=f"clickhouse_status_{status}"):
        insert_usage_fact_event(
            dsn="clickhouse://localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("status", [400, 422])
def test_insert_usage_fact_event_permanent_http_statuses(status: int) -> None:
    client = _Client(status_code=status)
    event = _event()
    with pytest.raises(UsageExportPermanentError, match=f"clickhouse_status_{status}"):
        insert_usage_fact_event(
            dsn="clickhouse://localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )


def test_insert_usage_fact_event_transport_and_missing_dsn() -> None:
    client = _Client(exc=httpx.ConnectError("down"))
    event = _event()
    with pytest.raises(UsageExportTransientError, match="clickhouse_transport"):
        insert_usage_fact_event(
            dsn="clickhouse://localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )
    with pytest.raises(UsageExportTransientError, match="clickhouse_dsn_missing"):
        insert_usage_fact_event(dsn="", event=event, client=client)  # type: ignore[arg-type]


def test_insert_usage_fact_event_invalid_dsn_and_url_are_transient() -> None:
    event = _event()
    client = _Client()
    with pytest.raises(UsageExportTransientError, match="clickhouse_dsn_invalid") as err:
        insert_usage_fact_event(
            dsn="ftp://user:sup3r-secret@localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )
    assert "sup3r-secret" not in str(err.value)
    bad_url = _Client(exc=httpx.InvalidURL("bad url"))
    with pytest.raises(UsageExportTransientError, match="clickhouse_transport"):
        insert_usage_fact_event(
            dsn="clickhouse://localhost:8123/ibex",
            event=event,
            client=bad_url,  # type: ignore[arg-type]
        )


def test_delivery_constants_and_backoff_are_bounded() -> None:
    assert MAX_DELIVERY_ATTEMPTS == 8
    assert POISON_RETENTION_DAYS == 30
    assert DELIVERY_BATCH_SIZE == 8
    assert DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS == 120
    assert DELIVERY_BATCH_SIZE * 10.0 <= DELIVERY_TASK_SOFT_TIME_LIMIT_SECONDS - 30.0
    assert _retry_delay(1, lambda: 0.5) == 2.0
    assert _retry_delay(8, lambda: 0.5) == 256.0
    assert _retry_delay(99, lambda: 0.5) == 256.0


def test_retry_delay_has_bounded_injected_jitter() -> None:
    assert _retry_delay(1, lambda: 0.0) == 1.5
    assert _retry_delay(8, lambda: 0.0) == 192.0
    assert _retry_delay(8, lambda: 1.0) == 300.0
    assert _retry_delay(99, lambda: 1.0) == 300.0
    draws = [_retry_delay(8, rng) for rng in (lambda: 0.1, lambda: 0.9)]
    assert draws[0] != draws[1]


def test_task_skips_without_dsns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(database_url=None, clickhouse_dsn=None),
    )
    result = task_module.deliver_usage_export.run()
    assert result == {"status": "skipped", "reason": "missing_dsn"}


def test_task_runs_delivery_and_dispose_in_one_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []

    class _Engine:
        async def dispose(self) -> None:
            events.append(("dispose", asyncio.get_running_loop()))

    factory = object()

    async def _deliver(*, session_factory: object, clickhouse_dsn: str) -> dict[str, int]:
        assert session_factory is factory
        assert clickhouse_dsn == "clickhouse://localhost:8123/ibex"
        events.append(("deliver", asyncio.get_running_loop()))
        return {"delivered": 1}

    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://localhost/ibex",
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
        ),
    )
    monkeypatch.setattr(task_module, "create_engine", lambda _settings: _Engine())
    monkeypatch.setattr(task_module, "create_session_factory", lambda _engine: factory)
    monkeypatch.setattr(task_module, "deliver_pending_usage_events", _deliver)

    result = task_module.deliver_usage_export.run()
    assert result == {"status": "ok", "delivered": 1}
    assert [name for name, _loop in events] == ["deliver", "dispose"]
    assert events[0][1] is events[1][1]


def _install_prune_task(
    monkeypatch: pytest.MonkeyPatch,
    events: list[tuple[str, asyncio.AbstractEventLoop]],
    factory: object,
    pruned: int,
) -> None:
    class _Engine:
        async def dispose(self) -> None:
            events.append(("dispose", asyncio.get_running_loop()))

    async def _prune(session_factory: object) -> int:
        assert session_factory is factory
        events.append(("prune", asyncio.get_running_loop()))
        return pruned

    monkeypatch.setattr(task_module, "create_engine", lambda _settings: _Engine())
    monkeypatch.setattr(task_module, "create_session_factory", lambda _engine: factory)
    monkeypatch.setattr(task_module, "prune_poison_usage_events", _prune)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            (
                None,
                "missing_clickhouse_dsn",
                "usage_export_delivery_skipped_missing_clickhouse",
                "INFO",
                2,
            ),
            id="missing",
        ),
        pytest.param(
            (
                "localhost:8123",
                "invalid_clickhouse_dsn",
                "usage_export_delivery_skipped_invalid_clickhouse",
                "WARNING",
                1,
            ),
            id="invalid",
        ),
    ],
)
def test_task_prunes_poison_when_clickhouse_dsn_is_unusable(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    case: tuple[str | None, str, str, str, int],
) -> None:
    clickhouse_dsn, reason, skipped_log, level_name, pruned = case
    events: list[tuple[str, asyncio.AbstractEventLoop]] = []
    factory = object()
    _install_prune_task(monkeypatch, events, factory, pruned)
    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://localhost/ibex",
            clickhouse_dsn=clickhouse_dsn,
        ),
    )

    async def _unexpected_delivery(**_kwargs: object) -> dict[str, int]:
        raise AssertionError("delivery must not run without a usable ClickHouse DSN")

    monkeypatch.setattr(
        task_module, "deliver_pending_usage_events", _unexpected_delivery
    )
    level = getattr(logging, level_name)
    with caplog.at_level(level, logger=task_module.logger.name):
        result = task_module.deliver_usage_export.run()
    assert result == {
        "status": "skipped",
        "reason": reason,
        "delivered": 0,
        "failed": 0,
        "poisoned": 0,
        "skipped": 0,
        "pruned_poison": pruned,
    }
    assert [name for name, _loop in events] == ["prune", "dispose"]
    assert events[0][1] is events[1][1]
    assert any(
        record.message == skipped_log and record.levelno == level
        for record in caplog.records
    )
    assert any(
        record.message == "usage_export_poison_pruned"
        and getattr(record, "pruned_poison", None) == pruned
        for record in caplog.records
    )


def test_task_reports_auth_rejection_without_poisoning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class _Engine:
        async def dispose(self) -> None:
            return None

    async def _deliver(**_kwargs: object) -> dict[str, int]:
        raise UsageExportAuthError("clickhouse_status_401")

    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://localhost/ibex",
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
        ),
    )
    monkeypatch.setattr(task_module, "create_engine", lambda _settings: _Engine())
    monkeypatch.setattr(
        task_module, "create_session_factory", lambda _engine: object()
    )
    monkeypatch.setattr(task_module, "deliver_pending_usage_events", _deliver)

    with caplog.at_level(logging.WARNING, logger=task_module.logger.name):
        result = task_module.deliver_usage_export.run()
    assert result == {
        "status": "degraded",
        "reason": "clickhouse_status_401",
        "delivered": 0,
        "failed": 0,
        "poisoned": 0,
        "skipped": 0,
        "pruned_poison": 0,
    }
    assert any(
        record.message == "usage_export_delivery_auth_rejected"
        and getattr(record, "reason", None) == "clickhouse_status_401"
        for record in caplog.records
    )


def test_task_reports_degraded_failures_with_sanitized_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class _Engine:
        async def dispose(self) -> None:
            return None

    async def _deliver(**kwargs: object) -> dict[str, int]:
        del kwargs
        return {"delivered": 1, "failed": 2, "poisoned": 3, "skipped": 4, "pruned_poison": 0}

    monkeypatch.setattr(
        task_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgres://localhost/ibex",
            clickhouse_dsn="clickhouse://localhost:8123/ibex",
        ),
    )
    monkeypatch.setattr(task_module, "create_engine", lambda _settings: _Engine())
    monkeypatch.setattr(
        task_module, "create_session_factory", lambda _engine: object()
    )
    monkeypatch.setattr(task_module, "deliver_pending_usage_events", _deliver)

    with caplog.at_level(logging.WARNING, logger=task_module.logger.name):
        result = task_module.deliver_usage_export.run()
    assert result == {
        "status": "degraded",
        "delivered": 1,
        "failed": 2,
        "poisoned": 3,
        "skipped": 4,
        "pruned_poison": 0,
    }
    record = next(
        r for r in caplog.records if r.message == "usage_export_delivery_incomplete"
    )
    assert record.delivered == 1
    assert record.failed == 2
    assert record.poisoned == 3
    assert record.skipped == 4
    assert record.pruned_poison == 0
    assert not hasattr(record, "org_id")
    assert not hasattr(record, "event_id")
