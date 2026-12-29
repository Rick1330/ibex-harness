"""Unit tests for the claim-lease heartbeat on keyed memory creates."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse
from ibex_idempotency import (
    KIND_CONFLICT,
    KIND_OWNED,
    KIND_REPLAY,
    ClaimOutcome,
    ClaimToken,
    LedgerError,
)

from app.auth.client import ValidateResult
from app.deps import CreateMemoryContext
from app.exceptions import ValidationError
from app.routers.memories import create_memory
from app.routers.memory_write_idempotency import (
    IdempotencyHandle,
    Principal,
    _start_idempotency_heartbeat,
    begin_idempotency,
    release_idempotency,
)
from app.routers.memory_write_support import (
    KeyedResponseHolder,
    create_memory_outcome,
    keyed_before_commit,
)
from app.schemas.memories import CreateMemoryRequest, MemoryLabelSchema
from app.write.models import CreateMemoryCommand, WriteOutcome, WriteOutcomeKind
from tests.unit.memory_test_support import sample_memory_row


@dataclass
class _LedgerConfig:
    """Behaviour switches for the recording ledger double."""

    interval: float = 0.01
    blocking: bool = False
    heartbeat_results: list[object] | None = None
    finalize_error: BaseException | None = None


class _RecordingLedger:
    """Ledger double that records claim/heartbeat/release/finalize ordering."""

    def __init__(
        self,
        outcome: ClaimOutcome,
        events: list[str] | None = None,
        config: _LedgerConfig | None = None,
    ) -> None:
        resolved = config or _LedgerConfig()
        self.outcome = outcome
        self.events = events if events is not None else []
        self.heartbeat_interval_seconds = resolved.interval
        self.blocking = resolved.blocking
        self.heartbeat_results = resolved.heartbeat_results
        self.finalize_error = resolved.finalize_error
        self.heartbeat_calls = 0
        self.release_calls = 0
        self.started = asyncio.Event()

    async def claim(self, *, org_id, agent_id, key, request_hash):
        del org_id, agent_id, key, request_hash
        self.events.append("claim")
        return self.outcome

    async def heartbeat(self, claim: ClaimToken) -> bool:
        del claim
        self.heartbeat_calls += 1
        self.events.append("heartbeat")
        if self.blocking:
            await self._block_until_cancelled()
        return self._next_result()

    async def _block_until_cancelled(self) -> None:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.events.append("heartbeat-cleanup")
            raise

    def _next_result(self) -> bool:
        if self.heartbeat_results is None:
            return True
        index = min(self.heartbeat_calls - 1, len(self.heartbeat_results) - 1)
        result = self.heartbeat_results[index]
        if isinstance(result, BaseException):
            raise result
        return bool(result)

    async def finalize_in_transaction(self, session, claim, spec):
        del session, claim, spec
        self.events.append("finalize")
        if self.finalize_error is not None:
            raise self.finalize_error

    async def release(self, claim):
        del claim
        self.release_calls += 1
        self.events.append("release")


def _owned_outcome(org_id, agent_id, *, key="secret-mem-key") -> ClaimOutcome:
    claim = ClaimToken(
        claim_id=uuid4(),
        org_id=org_id,
        agent_id=agent_id,
        key=key,
        request_hash="f" * 64,
        version=1,
    )
    return ClaimOutcome(kind=KIND_OWNED, claim=claim)


async def _begin(ledger, *, org_id=None, agent_id=None):
    return await begin_idempotency(
        ledger=ledger,
        principal=Principal(org_id=org_id or uuid4(), agent_id=agent_id or uuid4()),
        idempotency_key="unit-memory-key",
        request_hash="f" * 64,
    )


async def _wait_for_beats(ledger: _RecordingLedger, count: int) -> None:
    for _ in range(200):
        if ledger.heartbeat_calls >= count:
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"expected {count} heartbeat calls, saw {ledger.heartbeat_calls}")


class _RaisingOrchestrator:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def create(self, command, *, before_commit=None):
        del command, before_commit
        raise self.error


class _CallbackThenErrorOrchestrator:
    def __init__(self, outcome: WriteOutcome, error: BaseException) -> None:
        self.outcome = outcome
        self.error = error

    async def create(self, command, *, before_commit=None):
        del command
        if before_commit is not None:
            await before_commit(MagicMock(), self.outcome)
        raise self.error


def _pending_heartbeat_tasks() -> list[asyncio.Task]:
    return [
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task()
        and not task.done()
        and task.get_name() == "ibex-idempotency-lease-heartbeat"
    ]


@pytest.mark.asyncio
async def test_owned_claim_starts_heartbeat_and_stops_before_finalize() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        events,
        _LedgerConfig(interval=0.01, blocking=True),
    )
    handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
    assert handle.heartbeat is not None
    await asyncio.wait_for(ledger.started.wait(), timeout=1.0)

    outcome = WriteOutcome(
        kind=WriteOutcomeKind.CREATED,
        memory=sample_memory_row(org_id=org_id, agent_id=agent_id),
    )
    callback = keyed_before_commit(
        idem=handle,
        org_id=org_id,
        start=time.perf_counter(),
        holder=KeyedResponseHolder(),
    )
    await callback(MagicMock(), outcome)

    assert events.index("claim") < events.index("heartbeat")
    assert events.index("heartbeat-cleanup") < events.index("finalize")
    assert handle.heartbeat is None
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_release_stops_heartbeat_before_release() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        events,
        _LedgerConfig(interval=0.01, blocking=True),
    )
    handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
    await asyncio.wait_for(ledger.started.wait(), timeout=1.0)

    await release_idempotency(handle)

    assert events.index("heartbeat-cleanup") < events.index("release")
    assert ledger.release_calls == 1
    assert handle.heartbeat is None
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_validation_error_releases_and_stops_heartbeat_first() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        events,
        _LedgerConfig(interval=0.01, blocking=True),
    )
    handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
    await asyncio.wait_for(ledger.started.wait(), timeout=1.0)
    command = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content="x")
    orchestrator = _RaisingOrchestrator(ValidationError("bad", field="content"))

    with pytest.raises(HTTPException) as exc:
        await create_memory_outcome(orchestrator, command, handle)

    assert exc.value.status_code == 400
    assert events.index("heartbeat-cleanup") < events.index("release")
    assert ledger.release_calls == 1
    assert handle.heartbeat is None
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_finalize_failure_after_stop_still_releases() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        events,
        _LedgerConfig(
            interval=0.01,
            blocking=True,
            finalize_error=LedgerError("finalize down"),
        ),
    )
    handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
    await asyncio.wait_for(ledger.started.wait(), timeout=1.0)
    outcome = WriteOutcome(
        kind=WriteOutcomeKind.CREATED,
        memory=sample_memory_row(org_id=org_id, agent_id=agent_id),
    )
    command = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content="x")
    orchestrator = _CallbackThenErrorOrchestrator(outcome, RuntimeError("unreachable"))

    with pytest.raises(HTTPException) as exc:
        await create_memory_outcome(
            orchestrator,
            command,
            handle,
            before_commit=keyed_before_commit(
                idem=handle,
                org_id=org_id,
                start=time.perf_counter(),
                holder=KeyedResponseHolder(),
            ),
        )

    assert exc.value.status_code == 503
    assert events.index("heartbeat-cleanup") < events.index("finalize")
    assert events.index("finalize") < events.index("release")
    assert ledger.release_calls == 1
    assert handle.heartbeat is None
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_replay_and_conflict_never_start_a_heartbeat() -> None:
    replay_ledger = _RecordingLedger(
        ClaimOutcome(kind=KIND_REPLAY, status=201, response=b'{"ok":true}'),
        config=_LedgerConfig(interval=0.01),
    )
    replay = await _begin(replay_ledger)
    assert isinstance(replay, JSONResponse)
    assert replay_ledger.heartbeat_calls == 0

    conflict_ledger = _RecordingLedger(
        ClaimOutcome(kind=KIND_CONFLICT), config=_LedgerConfig(interval=0.01)
    )
    with pytest.raises(HTTPException) as exc:
        await _begin(conflict_ledger)
    assert exc.value.status_code == 409
    assert conflict_ledger.heartbeat_calls == 0
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_fast_path_never_heartbeats_before_interval() -> None:
    org_id, agent_id = uuid4(), uuid4()

    release_events: list[str] = []
    release_ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        release_events,
        _LedgerConfig(interval=60.0),
    )
    handle = await _begin(release_ledger, org_id=org_id, agent_id=agent_id)
    await release_idempotency(handle)
    assert release_ledger.heartbeat_calls == 0
    assert release_events == ["claim", "release"]

    finalize_events: list[str] = []
    finalize_ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        finalize_events,
        _LedgerConfig(interval=60.0),
    )
    finalize_handle = await _begin(finalize_ledger, org_id=org_id, agent_id=agent_id)
    outcome = WriteOutcome(
        kind=WriteOutcomeKind.CREATED,
        memory=sample_memory_row(org_id=org_id, agent_id=agent_id),
    )
    callback = keyed_before_commit(
        idem=finalize_handle,
        org_id=org_id,
        start=time.perf_counter(),
        holder=KeyedResponseHolder(),
    )
    await callback(MagicMock(), outcome)
    assert finalize_ledger.heartbeat_calls == 0
    assert finalize_events == ["claim", "finalize"]
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_lost_claim_stops_heartbeat_loop() -> None:
    org_id, agent_id = uuid4(), uuid4()
    events: list[str] = []
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        events,
        _LedgerConfig(interval=0.01, heartbeat_results=[False]),
    )
    handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
    await _wait_for_beats(ledger, 1)
    await asyncio.sleep(0.05)
    assert ledger.heartbeat_calls == 1
    await release_idempotency(handle)
    assert events == ["claim", "heartbeat", "release"]
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_heartbeat_error_is_logged_and_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org_id, agent_id = uuid4(), uuid4()
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        config=_LedgerConfig(
            interval=0.01,
            heartbeat_results=[LedgerError("down"), True],
        ),
    )
    with caplog.at_level("WARNING"):
        handle = await _begin(ledger, org_id=org_id, agent_id=agent_id)
        await _wait_for_beats(ledger, 2)
        await release_idempotency(handle)

    assert ledger.heartbeat_calls >= 2
    assert "heartbeat failed" in caplog.text
    assert "secret-mem-key" not in caplog.text
    assert "f" * 64 not in caplog.text
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_start_heartbeat_skips_when_claim_or_ledger_missing() -> None:
    org_id, agent_id = uuid4(), uuid4()
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        config=_LedgerConfig(interval=0.01),
    )
    no_claim = IdempotencyHandle(ledger=ledger, claim=None, request_hash="f" * 64)
    await _start_idempotency_heartbeat(no_claim)
    assert no_claim.heartbeat is None

    claim = _owned_outcome(org_id, agent_id).claim
    no_ledger = IdempotencyHandle(ledger=None, claim=claim, request_hash="f" * 64)
    await _start_idempotency_heartbeat(no_ledger)
    assert no_ledger.heartbeat is None

    assert ledger.heartbeat_calls == 0
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "labels",
    [
        [],
        [
            {"label": "factual", "confidence": 0.5},
            {"label": "factual", "confidence": 0.5},
        ],
    ],
    ids=["empty-labels", "duplicate-labels"],
)
async def test_create_memory_invalid_labels_rejected_before_claim(
    labels: list[dict[str, object]],
) -> None:
    org_id, agent_id = uuid4(), uuid4()
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        config=_LedgerConfig(interval=0.01),
    )
    token = ValidateResult(org_id=org_id, permissions=0, agent_id=None)
    ctx = CreateMemoryContext(
        token=token,
        orchestrator=MagicMock(),
        idempotency_ledger=ledger,
        idempotency_key="unit-memory-key",
    )
    request = CreateMemoryRequest(
        agent_id=agent_id,
        content="hello",
        labels=labels,
    )

    with pytest.raises(ValidationError):
        await create_memory(request, Response(), ctx)

    assert ledger.events == []
    assert _pending_heartbeat_tasks() == []


@pytest.mark.asyncio
async def test_create_memory_invalid_label_taxonomy_rejected_before_claim() -> None:
    org_id, agent_id = uuid4(), uuid4()
    ledger = _RecordingLedger(
        _owned_outcome(org_id, agent_id),
        config=_LedgerConfig(interval=0.01),
    )
    token = ValidateResult(org_id=org_id, permissions=0, agent_id=None)
    ctx = CreateMemoryContext(
        token=token,
        orchestrator=MagicMock(),
        idempotency_ledger=ledger,
        idempotency_key="unit-memory-key",
    )
    request = CreateMemoryRequest.model_construct(
        agent_id=agent_id,
        content="hello",
        labels=[MemoryLabelSchema.model_construct(label="bogus", confidence=0.5)],
    )

    with pytest.raises(ValidationError) as exc:
        await create_memory(request, Response(), ctx)

    assert exc.value.field_code == "invalid_label"
    assert ledger.events == []
    assert _pending_heartbeat_tasks() == []
