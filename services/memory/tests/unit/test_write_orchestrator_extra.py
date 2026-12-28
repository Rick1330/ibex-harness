"""Additional orchestrator unit tests for coverage."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from prometheus_client import REGISTRY
from sqlalchemy.exc import IntegrityError

from app.clients.embedding import EmbeddingUnavailableError
from app.config import Settings
from app.conflict.intervals import ValidityInterval
from app.conflict.service import ConflictService
from app.conflict.types import CandidateMemory, ConflictDecision, ConflictOutcome
from app.exceptions import (
    DuplicateMemoryError,
    EmbeddingServiceError,
    StaleMemoryRevisionError,
    ValidationError,
)
from app.pipeline import ConflictStage, WritePipeline
from app.pipeline.context import WriteContext
from app.write.errors import is_active_content_hash_violation
from app.write.models import CreateMemoryCommand, WriteOutcomeKind
from app.write.orchestrator import MemoryWriteOrchestrator, _is_embedding_failure
from tests.unit.memory_test_support import (
    HashViolationOpts,
    LabelViolationOpts,
    hash_violation_integrity_error,
    label_violation_integrity_error,
    mock_async_session_factory,
    sample_memory_row,
)


class _Pipe:
    async def run(self, ctx: WriteContext) -> WriteContext:
        return ctx


class _InjectNearDup:
    """Injects near-dup candidate ids before conflict evaluation."""

    name = "inject_near_dup"

    def __init__(self, candidate_ids: list[UUID]) -> None:
        self._candidate_ids = candidate_ids

    async def process(self, ctx: WriteContext) -> WriteContext:
        ctx.near_duplicate_candidates = list(self._candidate_ids)
        return ctx


def _conflict_dt(month: int) -> datetime:
    return datetime(2026, month, 1, tzinfo=UTC)


@pytest.mark.asyncio
async def test_orchestrator_none_valid_from_supersedes_via_interval_evaluation() -> None:
    """HTTP-style command (valid_from=None) uses interval supersede, not missing_validity."""
    old_id = uuid4()

    async def load(_org: UUID, _agent: UUID, ids: object) -> list[CandidateMemory]:
        assert list(ids) == [old_id]
        return [
            CandidateMemory(
                memory_id=old_id,
                content="User prefers Python",
                interval=ValidityInterval(
                    valid_from=_conflict_dt(3),
                    valid_until=_conflict_dt(6),
                ),
                lifecycle_revision=1,
            )
        ]

    conflict_stage = ConflictStage(
        ConflictService(Settings(), subject_extractor=lambda _: "pref"),
        load_candidates=load,
    )
    pipe = WritePipeline([_InjectNearDup([old_id]), conflict_stage])
    orch = MemoryWriteOrchestrator(pipe, MagicMock())
    org_id = uuid4()
    agent_id = uuid4()
    cmd = CreateMemoryCommand(
        org_id=org_id,
        agent_id=agent_id,
        content="User is switching to Go",
        valid_from=None,
    )

    with patch.object(
        conflict_stage,
        "_escalate_missing_validity",
        new_callable=AsyncMock,
    ) as escalate_mock:
        ctx = await orch._run_pipeline(cmd)

    escalate_mock.assert_not_awaited()
    assert ctx.valid_from is not None
    assert ctx.pending_supersede_targets == [old_id]
    assert ctx.conflict_llm_calls == 0
    assert ctx.conflict_decisions[0].outcome == ConflictOutcome.SUPERSEDES
    assert ctx.conflict_decisions[0].notes != "missing_validity"


def _counter_value(name: str) -> float:
    value = REGISTRY.get_sample_value(name)
    return float(value) if value is not None else 0.0


@pytest.mark.asyncio
async def test_orchestrator_embedding_failure_mapped() -> None:
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())

    async def _boom(_ctx: WriteContext) -> WriteContext:
        raise EmbeddingUnavailableError("down")

    orch._pipeline.run = _boom  # type: ignore[method-assign]
    cmd = CreateMemoryCommand(org_id=uuid4(), agent_id=uuid4(), content="x")
    with pytest.raises(EmbeddingServiceError):
        await orch.create(cmd)


@pytest.mark.asyncio
async def test_orchestrator_active_persist_integrity_race() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    existing = uuid4()
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content="race content here",
        content_hash="hash123",
        status="active",
    )

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    orch._pipeline.run = _run  # type: ignore[method-assign]
    exc = hash_violation_integrity_error(
        HashViolationOpts(constraint_name="idx_memories_org_agent_content_hash_active")
    )

    mock_factory = mock_async_session_factory()
    orch._factory = mock_factory

    before_commit = AsyncMock()
    with (
        patch("app.write.orchestrator.lock_organization_for_memory_write", AsyncMock()),
        patch(
            "app.write.orchestrator.insert_memory_session",
            AsyncMock(side_effect=exc),
        ),
        patch(
            "app.write.orchestrator.find_active_by_content_hash",
            AsyncMock(return_value=existing),
        ),
        patch("app.write.orchestrator.require_extraction_session", AsyncMock()),
        patch(
            "app.write.orchestrator.increment_retrieval_count_session",
            AsyncMock(return_value=1),
        ),
    ):
        cmd = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content=ctx.content)
        with pytest.raises(DuplicateMemoryError) as err:
            await orch.create(cmd, before_commit=before_commit)
        assert err.value.existing_id == existing
        before_commit.assert_not_awaited()


def test_is_embedding_failure_names() -> None:
    assert _is_embedding_failure(EmbeddingUnavailableError("x")) is True
    assert _is_embedding_failure(RuntimeError("x")) is False


@pytest.mark.parametrize(
    "opts",
    [
        HashViolationOpts(
            sqlstate=None,
            pgcode="23505",
            message=(
                "duplicate key value violates unique constraint "
                '"idx_memories_org_agent_content_hash_active"'
            ),
        ),
        HashViolationOpts(message="Key (org_id, agent_id, content_hash)=(...) already exists."),
        HashViolationOpts(detail="idx_memories_org_agent_content_hash_active violated"),
    ],
)
def test_is_active_content_hash_violation_variants(opts: HashViolationOpts) -> None:
    exc = hash_violation_integrity_error(opts)
    assert is_active_content_hash_violation(exc) is True


@pytest.mark.asyncio
async def test_orchestrator_active_persist_with_supersession_and_after_commit() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    target_id = uuid4()
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content="new fact about project",
        content_hash="hash456",
        status="active",
        embedding=[0.1] * 8,
        pending_supersede_targets=[target_id],
        pending_supersede_revisions={target_id: 1},
        conflict_decisions=[],
    )

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    mock_factory = mock_async_session_factory()
    after_commit = AsyncMock()
    orch = MemoryWriteOrchestrator(_Pipe(), mock_factory, after_commit=after_commit)
    orch._pipeline.run = _run  # type: ignore[method-assign]

    fake_row = sample_memory_row(
        org_id=org_id,
        agent_id=agent_id,
        content=ctx.content,
        content_tokens=4,
    )

    with (
        patch("app.write.orchestrator.lock_organization_for_memory_write", AsyncMock()),
        patch("app.write.orchestrator.insert_memory_session", AsyncMock(return_value=fake_row)),
        patch("app.write.orchestrator.insert_labels_session", AsyncMock(return_value=1)),
        patch("app.write.orchestrator.reload_memory_session", AsyncMock(return_value=fake_row)),
        patch("app.write.orchestrator.enqueue_memory_lifecycle_event", AsyncMock()),
        patch("app.write.orchestrator.apply_supersession_session", AsyncMock()) as supersede,
        patch("app.write.orchestrator.insert_escalations_session", AsyncMock(return_value=0)),
    ):
        outcome = await orch.create(
            CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content=ctx.content)
        )
        assert outcome.kind == WriteOutcomeKind.CREATED
        assert outcome.embedding_model == "bge-m3"
        supersede.assert_awaited_once()
        after_commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_orchestrator_escalations_metric_increments_after_commit() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    candidate_id = uuid4()
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content="escalation metric probe",
        content_hash="hash-esc",
        status="active",
        embedding=[0.1] * 8,
        conflict_decisions=[
            ConflictDecision(
                candidate_id=candidate_id,
                outcome=ConflictOutcome.ESCALATE_PENDING,
                llm_call_made=False,
                subject_key="k",
                notes="n",
            ),
        ],
    )

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    mock_factory = mock_async_session_factory()
    orch = MemoryWriteOrchestrator(_Pipe(), mock_factory)
    orch._pipeline.run = _run  # type: ignore[method-assign]

    fake_row = sample_memory_row(
        org_id=org_id,
        agent_id=agent_id,
        content=ctx.content,
        content_tokens=4,
    )
    escalation_count = 2
    before = _counter_value("ibex_memory_conflict_escalations_inserted_total")

    with (
        patch("app.write.orchestrator.lock_organization_for_memory_write", AsyncMock()),
        patch("app.write.orchestrator.insert_memory_session", AsyncMock(return_value=fake_row)),
        patch("app.write.orchestrator.insert_labels_session", AsyncMock(return_value=1)),
        patch("app.write.orchestrator.reload_memory_session", AsyncMock(return_value=fake_row)),
        patch("app.write.orchestrator.enqueue_memory_lifecycle_event", AsyncMock()),
        patch(
            "app.write.orchestrator.insert_escalations_session",
            AsyncMock(return_value=escalation_count),
        ),
    ):
        outcome = await orch.create(
            CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content=ctx.content)
        )

    assert outcome.kind == WriteOutcomeKind.CREATED
    after = _counter_value("ibex_memory_conflict_escalations_inserted_total")
    assert after == before + escalation_count


@pytest.mark.asyncio
async def test_orchestrator_exact_duplicate_missing_id_raises() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content="dup",
        is_exact_duplicate=True,
        existing_memory_id=None,
    )

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    orch._pipeline.run = _run  # type: ignore[method-assign]
    cmd = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content="dup")
    before_commit = AsyncMock()
    with pytest.raises(RuntimeError, match="existing_memory_id"):
        await orch.create(cmd, before_commit=before_commit)
    before_commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_orchestrator_race_without_existing_raises() -> None:
    org_id = uuid4()
    agent_id = uuid4()
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    cmd = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content="x")
    with (
        patch(
            "app.write.orchestrator.find_active_by_content_hash",
            AsyncMock(return_value=None),
        ),
        pytest.raises(RuntimeError, match="unique violation"),
    ):
        await orch._handle_hash_race(cmd, "hash")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("patch_target", "side_effect", "expected_exc", "field_code"),
    [
        (
            "insert_memory_session",
            IntegrityError("insert", {}, Exception("other")),
            IntegrityError,
            None,
        ),
        (
            "insert_labels_session",
            label_violation_integrity_error(),
            ValidationError,
            "duplicate_label",
        ),
        (
            "insert_labels_session",
            label_violation_integrity_error(LabelViolationOpts(constraint_name="other_fk")),
            IntegrityError,
            None,
        ),
    ],
)
async def test_orchestrator_active_integrity_errors(
    patch_target: str,
    side_effect: BaseException,
    expected_exc: type[BaseException],
    field_code: str | None,
) -> None:
    org_id = uuid4()
    agent_id = uuid4()
    content = f"integrity probe {patch_target}"
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content=content,
        content_hash="hash-active-integrity",
        status="active",
    )

    async def _run(_c: WriteContext) -> WriteContext:
        return ctx

    fake_row = sample_memory_row(org_id=org_id, agent_id=agent_id, content=content)
    orch = MemoryWriteOrchestrator(_Pipe(), mock_async_session_factory())
    orch._pipeline.run = _run  # type: ignore[method-assign]

    if patch_target == "insert_memory_session":
        if isinstance(side_effect, IntegrityError):
            orig = MagicMock()
            orig.sqlstate = "23503"
            side_effect.orig = orig
        patches = {patch_target: AsyncMock(side_effect=side_effect)}
    else:
        patches = {
            "insert_memory_session": AsyncMock(return_value=fake_row),
            patch_target: AsyncMock(side_effect=side_effect),
        }
    patches["lock_organization_for_memory_write"] = AsyncMock()

    cmd = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content=content)
    with (
        patch.multiple("app.write.orchestrator", **patches),
        pytest.raises(expected_exc) as err,
    ):
        await orch.create(cmd)
    if field_code is not None:
        assert err.value.field_code == field_code


@pytest.mark.parametrize(
    ("error", "expected_message", "expected_field"),
    [
        ("content_empty", "Content must not be empty", "content"),
        ("content_too_long", "Content exceeds maximum length", "content"),
        ("agent_id_required", "agent_id is required", "agent_id"),
        ("embedding_required", "Embedding is required", None),
        ("unexpected_pipeline_error", "Invalid request", None),
    ],
)
def test_orchestrator_maps_pipeline_validation_codes(
    error: str, expected_message: str, expected_field: str | None
) -> None:
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    ctx = WriteContext(org_id=uuid4(), agent_id=uuid4(), content="x", error=error)
    with pytest.raises(ValidationError) as err:
        orch._raise_for_pipeline_ctx(ctx)
    assert str(err.value) == expected_message
    assert err.value.field == expected_field
    assert err.value.field_code == error


@pytest.mark.asyncio
async def test_orchestrator_ignores_empty_pipeline_error() -> None:
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    orch._raise_for_pipeline_ctx(
        WriteContext(org_id=uuid4(), agent_id=uuid4(), content="x")
    )


def test_raise_duplicate_label_error_maps_pkey() -> None:
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    exc = label_violation_integrity_error()
    with pytest.raises(ValidationError) as err:
        orch._raise_duplicate_label_error(exc)
    assert err.value.field_code == "duplicate_label"
    assert err.value.field == "labels"


def test_raise_duplicate_label_error_reraises_other() -> None:
    orch = MemoryWriteOrchestrator(_Pipe(), MagicMock())
    exc = IntegrityError("insert", {}, Exception("other"))
    orig = MagicMock()
    orig.constraint_name = "other_constraint"
    exc.orig = orig
    with pytest.raises(IntegrityError):
        orch._raise_duplicate_label_error(exc)


@pytest.mark.asyncio
async def test_stale_extraction_session_fails_before_memory_insert() -> None:
    from app.exceptions import StaleLifecycleError

    org_id, agent_id, session_id = uuid4(), uuid4(), uuid4()
    ctx = WriteContext(
        org_id=org_id,
        agent_id=agent_id,
        content="stale extraction write",
        content_hash="stale-hash",
        status="active",
    )

    async def _run(_command: WriteContext) -> WriteContext:
        return ctx

    orch = MemoryWriteOrchestrator(_Pipe(), mock_async_session_factory())
    orch._pipeline.run = _run  # type: ignore[method-assign]
    insert = AsyncMock()
    command = CreateMemoryCommand(
        org_id=org_id,
        agent_id=agent_id,
        content=ctx.content,
        session_id=session_id,
        expected_session_revision=7,
    )
    with (
        patch(
            "app.write.orchestrator.require_extraction_session",
            AsyncMock(side_effect=StaleLifecycleError()),
        ),
        patch(
            "app.write.orchestrator.lock_organization_for_memory_write",
            AsyncMock(),
        ),
        patch("app.write.orchestrator.insert_memory_session", insert),
        pytest.raises(StaleLifecycleError),
    ):
        await orch.create(command)
    insert.assert_not_awaited()


@pytest.mark.asyncio
async def test_apply_supersession_missing_observed_revision_raises() -> None:
    orch = MemoryWriteOrchestrator(WritePipeline([]), MagicMock())
    org_id, agent_id = uuid4(), uuid4()
    target_id = uuid4()
    ctx = WriteContext(org_id=org_id, agent_id=agent_id, content="x")
    ctx.pending_supersede_targets = [target_id]
    ctx.pending_supersede_revisions = {}
    command = CreateMemoryCommand(org_id=org_id, agent_id=agent_id, content="x")

    with pytest.raises(StaleMemoryRevisionError, match="Missing observed lifecycle revision"):
        await orch._apply_supersession_and_escalations(
            MagicMock(), command, uuid4(), ctx
        )
