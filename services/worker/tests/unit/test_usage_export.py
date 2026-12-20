"""Unit tests for ADR-0101 usage-export ClickHouse delivery and task wiring."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.tasks import usage_export as task_module
from app.usage_export import (
    MAX_DELIVERY_ATTEMPTS,
    POISON_RETENTION_DAYS,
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


@pytest.mark.parametrize("status", [301, 308, 401, 403, 404, 408, 429, 500, 503])
def test_insert_usage_fact_event_transient_http_statuses(status: int) -> None:
    client = _Client(status_code=status)
    event = _event()
    with pytest.raises(UsageExportTransientError, match=f"clickhouse_status_{status}"):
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
    with pytest.raises(UsageExportTransientError, match="clickhouse_dsn_invalid"):
        insert_usage_fact_event(
            dsn="ftp://localhost:8123/ibex",
            event=event,
            client=client,  # type: ignore[arg-type]
        )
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
    assert _retry_delay(1) == 2.0
    assert _retry_delay(8) == 256.0
    assert _retry_delay(99) == 256.0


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
