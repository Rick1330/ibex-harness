"""Unit tests for keyed memory finalize payloads and write error mapping."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from ibex_idempotency import LedgerError

from app.erased_response import ERASED_MARKER_BODY
from app.exceptions import DuplicateMemoryError
from app.routers.memory_write_idempotency import IdempotencyHandle
from app.routers.memory_write_support import (
    KeyedResponseHolder,
    create_memory_outcome,
    created_response_payload,
    keyed_before_commit,
    quarantine_response_payload,
)
from app.write.errors import WriteCommitError
from app.write.models import CreateMemoryCommand, WriteOutcome, WriteOutcomeKind
from tests.unit.memory_test_support import (
    active_idempotency_handle,
    sample_memory_row,
)
from tests.unit.test_memory_write_support import _FakePrepareSession


def test_created_response_payload_carries_data_and_meta() -> None:
    org_id = uuid4()
    memory = sample_memory_row(org_id=org_id)
    outcome = WriteOutcome(kind=WriteOutcomeKind.CREATED, memory=memory)
    payload = created_response_payload(outcome, org_id, 42)
    assert payload.data.id == memory.id
    assert payload.data.org_id == org_id
    assert payload.meta.processing_time_ms == 42
    assert payload.meta.deduplication.is_duplicate is False


@pytest.mark.parametrize(
    ("pii_detected", "reason", "message"),
    [
        (
            True,
            "pii_low_confidence",
            "Memory quarantined for review due to PII detection",
        ),
        (
            False,
            "prompt_injection_heuristic",
            "Memory quarantined for review due to suspected prompt injection",
        ),
    ],
    ids=["pii", "injection"],
)
def test_quarantine_response_payload_derives_reason(
    pii_detected: bool, reason: str, message: str
) -> None:
    memory = sample_memory_row(status="quarantined", pii_detected=pii_detected)
    outcome = WriteOutcome(kind=WriteOutcomeKind.QUARANTINED, memory=memory)
    payload = quarantine_response_payload(outcome)
    assert payload.data.quarantine_reason == reason
    assert payload.meta == {"message": message}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "status"),
    [
        (WriteOutcomeKind.CREATED, 201),
        (WriteOutcomeKind.QUARANTINED, 202),
    ],
    ids=["created", "quarantined"],
)
async def test_keyed_before_commit_finalizes_same_payload(
    kind: WriteOutcomeKind, status: int
) -> None:
    org_id = uuid4()
    ledger = AsyncMock()
    handle = active_idempotency_handle(ledger=ledger)
    memory = sample_memory_row(
        org_id=org_id,
        status="quarantined" if kind == WriteOutcomeKind.QUARANTINED else "active",
        pii_detected=kind == WriteOutcomeKind.QUARANTINED,
    )
    outcome = WriteOutcome(kind=kind, memory=memory)
    holder = KeyedResponseHolder()
    session = MagicMock()
    callback = keyed_before_commit(
        idem=handle,
        org_id=org_id,
        start=time.perf_counter(),
        holder=holder,
    )
    await callback(session, outcome)

    ledger.finalize_in_transaction.assert_awaited_once()
    call = ledger.finalize_in_transaction.await_args
    assert call.args[:2] == (session, handle.claim)
    spec = call.args[2]
    assert spec.status == status
    assert holder.payload is not None
    body = holder.payload.model_dump_json().encode("utf-8")
    assert spec.response == body
    prepare = spec.prepare
    assert prepare is not None
    assert await prepare(_FakePrepareSession(False)) == body
    assert await prepare(_FakePrepareSession(True)) == ERASED_MARKER_BODY
    assert await prepare(_FakePrepareSession(None)) == ERASED_MARKER_BODY


@pytest.mark.asyncio
async def test_keyed_before_commit_inactive_is_noop() -> None:
    ledger = AsyncMock()
    handle = IdempotencyHandle(ledger=ledger, claim=None, request_hash="f" * 64)
    holder = KeyedResponseHolder()
    callback = keyed_before_commit(
        idem=handle,
        org_id=uuid4(),
        start=time.perf_counter(),
        holder=holder,
    )
    await callback(
        MagicMock(),
        WriteOutcome(
            kind=WriteOutcomeKind.CREATED,
            memory=sample_memory_row(),
        ),
    )
    ledger.finalize_in_transaction.assert_not_awaited()
    assert holder.payload is None


class _CreateOrchestrator:
    """Orchestrator double that records the before_commit callback."""

    def __init__(
        self,
        *,
        outcome: WriteOutcome | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.outcome = outcome
        self.error = error
        self.calls: list[tuple[object, object]] = []

    async def create(self, command, *, before_commit=None):
        self.calls.append((command, before_commit))
        if self.error is not None:
            raise self.error
        return self.outcome


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [LedgerError("ledger down"), WriteCommitError("commit failed")],
    ids=["ledger", "write-commit"],
)
async def test_create_memory_outcome_keyed_idempotency_failure_is_503(
    error: BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    sentinel = "S14-SENTINEL-IDEMPOTENCY-CONTENT"
    ledger = AsyncMock()
    handle = active_idempotency_handle(ledger=ledger)
    command = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content=sentinel)
    with caplog.at_level("WARNING"), pytest.raises(HTTPException) as exc:
        await create_memory_outcome(
            _CreateOrchestrator(error=error), command, handle
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "IDEMPOTENCY_UNAVAILABLE"
    ledger.release.assert_awaited_once()
    assert sentinel not in caplog.text
    assert f"error_class={type(error).__name__}" in caplog.text


@pytest.mark.asyncio
async def test_create_memory_outcome_keyed_unexpected_error_is_500_and_releases() -> None:
    ledger = AsyncMock()
    handle = active_idempotency_handle(ledger=ledger)
    command = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content="x")
    with pytest.raises(HTTPException) as exc:
        await create_memory_outcome(
            _CreateOrchestrator(error=RuntimeError("boom")),
            command,
            handle,
        )
    assert exc.value.status_code == 500
    assert exc.value.detail == {"code": "INTERNAL_ERROR", "message": "Memory write failed"}
    ledger.release.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_memory_outcome_release_error_still_maps_503() -> None:
    ledger = AsyncMock()
    ledger.release = AsyncMock(side_effect=LedgerError("release down"))
    handle = active_idempotency_handle(ledger=ledger)
    command = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content="x")
    with pytest.raises(HTTPException) as exc:
        await create_memory_outcome(
            _CreateOrchestrator(error=LedgerError("finalize down")),
            command,
            handle,
        )
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "IDEMPOTENCY_UNAVAILABLE"


@pytest.mark.asyncio
async def test_create_memory_outcome_unkeyed_keeps_domain_and_500_mapping() -> None:
    handle = IdempotencyHandle(ledger=None, claim=None, request_hash="f" * 64)
    command = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content="x")
    with pytest.raises(HTTPException) as duplicate:
        await create_memory_outcome(
            _CreateOrchestrator(error=DuplicateMemoryError(uuid4())),
            command,
            handle,
        )
    assert duplicate.value.status_code == 409
    with pytest.raises(HTTPException) as unexpected:
        await create_memory_outcome(
            _CreateOrchestrator(error=WriteCommitError("unexpected unkeyed")),
            command,
            handle,
        )
    assert unexpected.value.status_code == 500
    assert unexpected.value.detail["code"] == "INTERNAL_ERROR"


@pytest.mark.asyncio
async def test_create_memory_outcome_passes_before_commit_through() -> None:
    outcome = WriteOutcome(kind=WriteOutcomeKind.CREATED, memory=sample_memory_row())
    orchestrator = _CreateOrchestrator(outcome=outcome)
    handle = IdempotencyHandle(ledger=None, claim=None, request_hash="f" * 64)
    command = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content="x")
    marker = object()
    result = await create_memory_outcome(
        orchestrator,
        command,
        handle,
        before_commit=marker,  # type: ignore[arg-type]
    )
    assert result is outcome
    assert orchestrator.calls == [(command, marker)]
