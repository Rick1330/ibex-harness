"""Unit tests for the orchestrator ``before_commit`` transaction callback."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.pipeline.context import WriteContext
from app.write.errors import WriteCommitError
from app.write.models import CreateMemoryCommand, WriteOutcome, WriteOutcomeKind
from app.write.orchestrator import MemoryWriteOrchestrator
from tests.unit.memory_test_support import (
    recording_session_factory,
    sample_memory_row,
)
from tests.unit.test_write_orchestrator_extra import _counter_value, _Pipe


def _persist_patches(
    events: list[str],
    fake_row: object,
    *,
    escalation_count: int = 0,
) -> dict[str, object]:
    async def _record_insert(*_args: object, **_kwargs: object) -> object:
        events.append("insert")
        return fake_row

    async def _record_lifecycle(*_args: object, **_kwargs: object) -> None:
        events.append("lifecycle_event")

    return {
        "lock_organization_for_memory_write": AsyncMock(),
        "require_extraction_session": AsyncMock(),
        "insert_memory_session": _record_insert,
        "insert_labels_session": AsyncMock(return_value=1),
        "reload_memory_session": AsyncMock(return_value=fake_row),
        "enqueue_memory_lifecycle_event": _record_lifecycle,
        "apply_supersession_session": AsyncMock(),
        "insert_escalations_session": AsyncMock(return_value=escalation_count),
    }


def _real_persist_orchestrator(
    events: list[str],
    *,
    status: str,
    commit_error: BaseException | None = None,
    after_commit: object | None = None,
) -> tuple[MemoryWriteOrchestrator, CreateMemoryCommand, object, MagicMock]:
    org_id, agent_id = uuid4(), uuid4()
    content = f"{status} callback content"
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content=content,
        content_hash=f"hash-{status}-{uuid4()}",
        status=status,
    )
    fake_row = sample_memory_row(org_id=org_id, agent_id=agent_id, content=content)
    factory = recording_session_factory(events, commit_error=commit_error)
    orch = MemoryWriteOrchestrator(_Pipe(), factory, after_commit=after_commit)  # type: ignore[arg-type]

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    orch._pipeline.run = _run  # type: ignore[method-assign]
    cmd = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content=content)
    return orch, cmd, fake_row, factory


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "quarantined"])
async def test_orchestrator_before_commit_runs_inside_tx_before_commit(status: str) -> None:
    events: list[str] = []

    async def _after_commit(_outcome: WriteOutcome) -> None:
        events.append("after_commit")

    orch, cmd, fake_row, factory = _real_persist_orchestrator(
        events, status=status, after_commit=_after_commit
    )
    seen: list[tuple[object, WriteOutcome]] = []

    async def _before_commit(session, outcome) -> None:
        events.append("callback")
        seen.append((session, outcome))

    with patch.multiple("app.write.orchestrator", **_persist_patches(events, fake_row)):
        outcome = await orch.create(cmd, before_commit=_before_commit)

    expected_kind = (
        WriteOutcomeKind.QUARANTINED if status == "quarantined" else WriteOutcomeKind.CREATED
    )
    assert outcome.kind == expected_kind
    assert events == ["insert", "lifecycle_event", "callback", "commit", "after_commit"]
    mock_session = factory.return_value.__aenter__.return_value
    assert seen == [(mock_session, outcome)]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "quarantined"])
async def test_orchestrator_before_commit_failure_rolls_back(status: str) -> None:
    events: list[str] = []
    after_commit = AsyncMock()
    orch, cmd, fake_row, _factory = _real_persist_orchestrator(
        events, status=status, after_commit=after_commit
    )

    async def _fail(_session, _outcome) -> None:
        events.append("callback")
        raise RuntimeError("finalize failed")

    before_metric = _counter_value("ibex_memory_conflict_escalations_inserted_total")
    with (
        patch.multiple(
            "app.write.orchestrator",
            **_persist_patches(events, fake_row, escalation_count=2),
        ),
        pytest.raises(RuntimeError, match="finalize failed"),
    ):
        await orch.create(cmd, before_commit=_fail)

    assert events == ["insert", "lifecycle_event", "callback", "rollback"]
    after_commit.assert_not_awaited()
    assert _counter_value("ibex_memory_conflict_escalations_inserted_total") == before_metric


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "quarantined"])
@pytest.mark.parametrize(
    "commit_error",
    [SQLAlchemyError("commit failed"), OSError("connection lost")],
    ids=["sqlalchemy", "oserror"],
)
async def test_orchestrator_commit_failure_after_callback_raises_write_commit_error(
    status: str, commit_error: BaseException
) -> None:
    events: list[str] = []
    after_commit = AsyncMock()
    orch, cmd, fake_row, _factory = _real_persist_orchestrator(
        events,
        status=status,
        commit_error=commit_error,
        after_commit=after_commit,
    )

    async def _before_commit(_session, _outcome) -> None:
        events.append("callback")

    before_metric = _counter_value("ibex_memory_conflict_escalations_inserted_total")
    with (
        patch.multiple(
            "app.write.orchestrator",
            **_persist_patches(events, fake_row, escalation_count=2),
        ),
        pytest.raises(WriteCommitError) as err,
    ):
        await orch.create(cmd, before_commit=_before_commit)

    assert err.value.__cause__ is commit_error
    assert events == ["insert", "lifecycle_event", "callback"]
    after_commit.assert_not_awaited()
    assert _counter_value("ibex_memory_conflict_escalations_inserted_total") == before_metric


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["active", "quarantined"])
@pytest.mark.parametrize(
    ("commit_error", "with_callback"),
    [
        pytest.param(RuntimeError("unexpected commit failure"), True, id="runtime-callback"),
        pytest.param(OSError("connection lost"), False, id="oserror-no-callback"),
        pytest.param(
            SQLAlchemyError("commit failed"), False, id="sqlalchemy-no-callback"
        ),
    ],
)
async def test_orchestrator_raw_commit_exception_propagates(
    status: str, commit_error: BaseException, with_callback: bool
) -> None:
    events: list[str] = []
    after_commit = AsyncMock()
    orch, cmd, fake_row, _factory = _real_persist_orchestrator(
        events,
        status=status,
        commit_error=commit_error,
        after_commit=after_commit,
    )

    async def _before_commit(_session, _outcome) -> None:
        events.append("callback")

    callback = _before_commit if with_callback else None
    with (
        patch.multiple("app.write.orchestrator", **_persist_patches(events, fake_row)),
        pytest.raises(type(commit_error)) as err,
    ):
        await orch.create(cmd, before_commit=callback)

    assert err.value is commit_error
    after_commit.assert_not_awaited()
