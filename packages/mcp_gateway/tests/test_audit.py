"""Non-blocking audit emitter tests."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from uuid import uuid4

from support import SampleArgs  # noqa: F401  (keeps support importable in test path)

from mcp_gateway import audit as audit_module
from mcp_gateway.audit import (
    AUDIT_OUTCOME_DROPPED,
    AUDIT_OUTCOME_EMITTED,
    AUDIT_OUTCOME_SINK_ERROR,
    AsyncAuditEmitter,
    InMemoryAuditEmitter,
    NullAuditEmitter,
    ToolAuditEvent,
)


def _event(**overrides) -> ToolAuditEvent:
    base = {
        "request_id": "req-1",
        "org_id": uuid4(),
        "tool_name": "sample.get",
        "decision": "allow",
        "success": True,
        "latency_ms": 5,
    }
    base.update(overrides)
    return ToolAuditEvent(**base)


def test_null_emitter_is_inert() -> None:
    NullAuditEmitter().emit(_event())


def test_in_memory_emitter_normalizes() -> None:
    emitter = InMemoryAuditEmitter()
    emitter.emit(_event(latency_ms=-3, requested_at=datetime(2026, 1, 1)))
    assert emitter.events[0].latency_ms == 0
    assert emitter.events[0].requested_at is not None


def test_log_fields_and_clickhouse_row() -> None:
    event = _event(
        decision="deny",
        error_code="permission_denied",
        descriptor_hash="sha256:x",
        tool_version="1.0.0",
        scope="operator.read",
        scope_ok=True,
        principal_id="user-1",
        token_id="token-1",
        policy_source="policy_snapshot",
        policy_snapshot_id="snap-1",
        policy_snapshot_digest="a" * 64,
        policy_epoch=3,
    )
    fields = event.as_log_fields()
    assert fields["decision"] == "deny"
    assert fields["descriptor_hash"] == "sha256:x"
    assert fields["policy_source"] == "policy_snapshot"
    assert fields["policy_snapshot_id"] == "snap-1"
    assert fields["policy_snapshot_digest"] == "a" * 64
    assert fields["policy_epoch"] == "3"
    row = event.as_clickhouse_row()
    assert row["tool_name"] == "sample.get"
    assert row["error_code"] == "permission_denied"
    assert row["descriptor_hash"] == "sha256:x"
    assert row["tool_version"] == "1.0.0"
    assert row["scope"] == "operator.read"
    assert row["scope_ok"] is True
    assert row["decision"] == "deny"
    assert row["principal_id"] == "user-1"
    assert row["token_id"] == "token-1"
    assert row["policy_source"] == "policy_snapshot"
    assert row["policy_snapshot_id"] == "snap-1"
    assert row["policy_snapshot_digest"] == "a" * 64
    assert row["policy_epoch"] == 3
    for forbidden in (
        "content",
        "query",
        "arguments",
        "argument",
        "payload",
        "prompt",
        "result",
        "memory_content",
    ):
        assert forbidden not in row
    assert isinstance(row["requested_at"], str)


def test_clickhouse_row_defaults_deny_error_code() -> None:
    row = _event(decision="deny", error_code="").as_clickhouse_row()
    assert row["error_code"] == "permission_denied"


async def test_async_emitter_drains_to_sink_and_closes() -> None:
    class _Sink:
        name = "test"

        def __init__(self) -> None:
            self.events: list[ToolAuditEvent] = []
            self.closed = False

        async def write(self, event: ToolAuditEvent) -> None:
            self.events.append(event)

        async def aclose(self) -> None:
            self.closed = True

    sink = _Sink()
    emitter = AsyncAuditEmitter(sink, maxsize=8)
    emitter.start()
    for _ in range(5):
        emitter.emit(_event())
    await asyncio.sleep(0.05)
    await emitter.aclose()
    assert len(sink.events) == 5
    assert sink.closed is True
    assert emitter.dropped == 0


async def test_async_emitter_drops_when_full_and_closed() -> None:
    class _SlowSink:
        name = "slow"

        async def write(self, event: ToolAuditEvent) -> None:
            await asyncio.sleep(10)

        async def aclose(self) -> None:
            return None

    emitter = AsyncAuditEmitter(_SlowSink(), maxsize=1)
    emitter.start()
    for _ in range(5):
        emitter.emit(_event())
    assert emitter.dropped > 0
    emitter.emit(_event())
    await emitter.aclose()


class _RecordingSink:
    name = "recording"

    def __init__(self, *, fail_first: bool = False) -> None:
        self.events: list[ToolAuditEvent] = []
        self.written = asyncio.Event()
        self._fail_next = fail_first

    async def write(self, event: ToolAuditEvent) -> None:
        if self._fail_next:
            self._fail_next = False
            raise RuntimeError("sink write failed")
        self.events.append(event)
        self.written.set()

    async def aclose(self) -> None:
        return None


async def test_async_emitter_observes_emitted_event() -> None:
    sink = _RecordingSink()
    observed: list[tuple[str, str]] = []
    emitter = AsyncAuditEmitter(
        sink, maxsize=8, observer=lambda outcome, name: observed.append((outcome, name))
    )
    emitter.start()
    emitter.emit(_event())
    await asyncio.wait_for(sink.written.wait(), timeout=1.0)
    await emitter.aclose()
    assert observed == [(AUDIT_OUTCOME_EMITTED, "recording")]


async def test_async_emitter_observes_drops_for_queue_full_and_closed() -> None:
    observed: list[tuple[str, str]] = []
    emitter = AsyncAuditEmitter(
        _RecordingSink(),
        maxsize=1,
        observer=lambda outcome, name: observed.append((outcome, name)),
    )
    emitter.emit(_event())
    emitter.emit(_event())
    await emitter.aclose()
    emitter.emit(_event())
    assert observed == [
        (AUDIT_OUTCOME_DROPPED, "recording"),
        (AUDIT_OUTCOME_DROPPED, "recording"),
        (AUDIT_OUTCOME_DROPPED, "recording"),
    ]


async def test_async_emitter_observes_sink_error_and_continues() -> None:
    sink = _RecordingSink(fail_first=True)
    observed: list[tuple[str, str]] = []
    emitter = AsyncAuditEmitter(
        sink, maxsize=8, observer=lambda outcome, name: observed.append((outcome, name))
    )
    emitter.start()
    emitter.emit(_event())
    await asyncio.sleep(0.02)
    emitter.emit(_event())
    await asyncio.wait_for(sink.written.wait(), timeout=1.0)
    await emitter.aclose()
    assert observed == [
        (AUDIT_OUTCOME_SINK_ERROR, "recording"),
        (AUDIT_OUTCOME_EMITTED, "recording"),
    ]


async def test_async_emitter_observer_failure_does_not_stop_emission() -> None:
    sink = _RecordingSink()

    def _broken_observer(outcome: str, name: str) -> None:
        raise RuntimeError(f"observer failed: {outcome} {name}")

    emitter = AsyncAuditEmitter(sink, maxsize=8, observer=_broken_observer)
    emitter.start()
    emitter.emit(_event())
    emitter.emit(_event())
    await asyncio.sleep(0.05)
    await emitter.aclose()
    assert len(sink.events) == 2
    assert emitter.dropped == 0


async def test_async_emitter_observer_failure_logs_error_once(caplog) -> None:
    sink = _RecordingSink()

    def _broken_observer(outcome: str, name: str) -> None:
        raise RuntimeError(f"observer failed: {outcome} {name}")

    emitter = AsyncAuditEmitter(sink, maxsize=8, observer=_broken_observer)
    with caplog.at_level(logging.DEBUG, logger="mcp_gateway.audit"):
        emitter.start()
        emitter.emit(_event())
        emitter.emit(_event())
        await asyncio.sleep(0.05)
        await emitter.aclose()
    observer_records = [r for r in caplog.records if "observer failed" in r.getMessage()]
    errors = [r for r in observer_records if r.levelno == logging.ERROR]
    debugs = [r for r in observer_records if r.levelno == logging.DEBUG]
    assert len(errors) == 1
    assert len(debugs) == 1
    assert len(sink.events) == 2


async def test_async_emitter_aclose_before_start_drops_queued_events() -> None:
    observed: list[tuple[str, str]] = []
    emitter = AsyncAuditEmitter(
        _RecordingSink(),
        maxsize=8,
        observer=lambda outcome, name: observed.append((outcome, name)),
    )
    emitter.emit(_event())
    assert emitter.dropped == 0
    await emitter.aclose()
    assert emitter.dropped == 1
    assert observed == [(AUDIT_OUTCOME_DROPPED, "recording")]


class _HangingSink:
    name = "hanging"

    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def write(self, event: ToolAuditEvent) -> None:
        self.started.set()
        await asyncio.sleep(3600)

    async def aclose(self) -> None:
        return None


async def test_async_emitter_shutdown_timeout_observes_in_flight_and_queued_drops(
    monkeypatch,
) -> None:
    monkeypatch.setattr(audit_module, "_CLOSE_TIMEOUT_SECONDS", 0.05)
    sink = _HangingSink()
    observed: list[tuple[str, str]] = []
    emitter = AsyncAuditEmitter(
        sink,
        maxsize=8,
        observer=lambda outcome, name: observed.append((outcome, name)),
    )
    emitter.start()
    emitter.emit(_event())
    await asyncio.wait_for(sink.started.wait(), timeout=1.0)
    emitter.emit(_event())
    emitter.emit(_event())
    await emitter.aclose()
    assert emitter.dropped == 3
    assert observed == [(AUDIT_OUTCOME_DROPPED, "hanging")] * 3
