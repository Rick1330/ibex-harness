"""Memory write orchestrator — pipeline stages 1–6 + transactional persist."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import resolve_embedding_identity
from app.conflict.persist import apply_supersession_session
from app.conflict.types import SupersedeApply
from app.dedup.persist import (
    ExactHashLookup,
    RetrievalBump,
    find_active_by_content_hash,
    increment_retrieval_count_session,
)
from app.exceptions import (
    DuplicateMemoryError,
    EmbeddingServiceError,
    StaleMemoryRevisionError,
    ValidationError,
)
from app.lifecycle import (
    LIFECYCLE_EVENT_CREATED,
    LIFECYCLE_EVENT_QUARANTINED,
    ExtractionSessionFence,
    MemoryLifecycleEvent,
    enqueue_memory_lifecycle_event,
    lock_organization_for_memory_write,
    require_extraction_session,
)
from app.pipeline.context import WriteContext
from app.pipeline.write import WritePipeline
from app.write.embed_context import reset_write_org_id, set_write_org_id
from app.write.errors import WriteCommitError, is_active_content_hash_violation
from app.write.labels import labels_from_command
from app.write.metrics import ESCALATIONS_INSERTED
from app.write.models import CreateMemoryCommand, WriteOutcome, WriteOutcomeKind
from app.write.persist import (
    escalations_from_decisions,
    insert_escalations_session,
    insert_labels_session,
    insert_memory_session,
    reload_memory_session,
)

logger = logging.getLogger(__name__)

BeforeCommit = Callable[[AsyncSession, WriteOutcome], Awaitable[None]]


def _pipeline_validation_error(error: str) -> ValidationError:
    if error == "content_empty":
        return ValidationError(
            "Content must not be empty", field="content", field_code=error
        )
    if error == "content_too_long":
        return ValidationError(
            "Content exceeds maximum length", field="content", field_code=error
        )
    if error == "agent_id_required":
        return ValidationError("agent_id is required", field="agent_id", field_code=error)
    if error == "embedding_required":
        return ValidationError("Embedding is required", field=None, field_code=error)
    return ValidationError("Invalid request", field=None, field_code=error)


class MemoryWriteOrchestrator:
    """Runs WritePipeline then persists (steps 7–9 DB portion)."""

    def __init__(
        self,
        pipeline: WritePipeline,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        after_commit: Callable[[WriteOutcome], Awaitable[None]] | None = None,
        embedding_model: str | None = None,
    ) -> None:
        self._pipeline = pipeline
        self._factory = session_factory
        self._after_commit = after_commit
        # Named, not assumed: a deployment on another embedding profile must record the
        # generation it actually used. None falls back to the process configuration.
        self._embedding_identity = resolve_embedding_identity(embedding_model)

    async def create(
        self,
        command: CreateMemoryCommand,
        *,
        before_commit: BeforeCommit | None = None,
    ) -> WriteOutcome:
        ctx = await self._run_pipeline(command)
        self._raise_for_pipeline_ctx(ctx)

        if ctx.is_exact_duplicate:
            if ctx.existing_memory_id is None:
                msg = "exact duplicate without existing_memory_id"
                raise RuntimeError(msg)
            raise DuplicateMemoryError(ctx.existing_memory_id)

        if ctx.status == "quarantined":
            outcome = await self._persist_quarantine(command, ctx, before_commit)
            await self._run_after_commit(outcome)
            return outcome

        outcome = await self._persist_active(command, ctx, before_commit)
        await self._run_after_commit(outcome)
        return outcome

    async def _run_pipeline(self, command: CreateMemoryCommand) -> WriteContext:
        # Default valid_from to now when HTTP/extraction omit it (conflict eval = persist).
        valid_from = command.valid_from
        if valid_from is None:
            valid_from = datetime.now(tz=UTC)
        ctx = WriteContext(
            org_id=command.org_id,
            agent_id=command.agent_id,
            content=command.content,
            valid_from=valid_from,
            valid_until=command.valid_until,
        )
        token = set_write_org_id(command.org_id)
        try:
            return await self._pipeline.run(ctx)
        except Exception as exc:
            if _is_embedding_failure(exc):
                raise EmbeddingServiceError("Embedding service unavailable") from exc
            raise
        finally:
            reset_write_org_id(token)

    def _raise_for_pipeline_ctx(self, ctx: WriteContext) -> None:
        if ctx.error is None:
            return
        raise _pipeline_validation_error(ctx.error)

    async def _run_after_commit(self, outcome: WriteOutcome) -> None:
        if self._after_commit is None:
            return
        try:
            await self._after_commit(outcome)
        except Exception:
            logger.warning(
                "after_commit failed org_id=%s memory_id=%s",
                outcome.memory.org_id,
                outcome.memory.id,
                exc_info=True,
            )

    async def _persist_quarantine(
        self,
        command: CreateMemoryCommand,
        ctx: WriteContext,
        before_commit: BeforeCommit | None = None,
    ) -> WriteOutcome:
        callback_ran = False
        try:
            async with self._factory() as session, session.begin():
                await lock_organization_for_memory_write(session, command.org_id)
                await require_extraction_session(session, _session_fence(command))
                memory = await insert_memory_session(session, command=command, ctx=ctx)
                await insert_labels_session(
                    session,
                    labels_from_command(command.org_id, memory.id, command.labels),
                )
                memory = await reload_memory_session(
                    session, org_id=command.org_id, memory_id=memory.id
                )
                await enqueue_memory_lifecycle_event(
                    session,
                    MemoryLifecycleEvent(
                        org_id=command.org_id,
                        memory_id=memory.id,
                        revision=memory.lifecycle_revision,
                        event_type=LIFECYCLE_EVENT_QUARANTINED,
                    ),
                )
                outcome = WriteOutcome(
                    kind=WriteOutcomeKind.QUARANTINED,
                    memory=memory,
                )
                if before_commit is not None:
                    await before_commit(session, outcome)
                    callback_ran = True
        except (SQLAlchemyError, OSError) as exc:
            if before_commit is not None and callback_ran:
                raise WriteCommitError() from exc
            raise
        return outcome

    async def _persist_active(
        self,
        command: CreateMemoryCommand,
        ctx: WriteContext,
        before_commit: BeforeCommit | None = None,
    ) -> WriteOutcome:
        return await self._insert_active_memory(command, ctx, before_commit)

    async def _insert_active_memory(
        self,
        command: CreateMemoryCommand,
        ctx: WriteContext,
        before_commit: BeforeCommit | None = None,
    ) -> WriteOutcome:
        if ctx.content_hash is None:
            msg = "content_hash required for active persist"
            raise RuntimeError(msg)
        try:
            return await self._insert_active_memory_tx(command, ctx, before_commit)
        except IntegrityError as exc:
            await self._raise_duplicate_on_hash_violation(command, ctx, exc)

    async def _insert_active_memory_tx(
        self,
        command: CreateMemoryCommand,
        ctx: WriteContext,
        before_commit: BeforeCommit | None = None,
    ) -> WriteOutcome:
        escalation_count = 0
        callback_ran = False
        try:
            async with self._factory() as session, session.begin():
                await lock_organization_for_memory_write(session, command.org_id)
                await require_extraction_session(session, _session_fence(command))
                memory = await insert_memory_session(session, command=command, ctx=ctx)
                try:
                    await insert_labels_session(
                        session,
                        labels_from_command(command.org_id, memory.id, command.labels),
                    )
                except IntegrityError as exc:
                    self._raise_duplicate_label_error(exc)
                escalation_count = await self._apply_supersession_and_escalations(
                    session, command, memory.id, ctx
                )
                memory = await reload_memory_session(
                    session, org_id=command.org_id, memory_id=memory.id
                )
                await enqueue_memory_lifecycle_event(
                    session,
                    MemoryLifecycleEvent(
                        org_id=command.org_id,
                        memory_id=memory.id,
                        revision=memory.lifecycle_revision,
                        event_type=LIFECYCLE_EVENT_CREATED,
                    ),
                )
                outcome = self._created_outcome(memory, ctx)
                if before_commit is not None:
                    await before_commit(session, outcome)
                    callback_ran = True
        except (SQLAlchemyError, OSError) as exc:
            if before_commit is not None and callback_ran:
                raise WriteCommitError() from exc
            raise
        if escalation_count:
            ESCALATIONS_INSERTED.inc(escalation_count)
        return outcome

    def _raise_duplicate_label_error(self, exc: IntegrityError) -> None:
        orig = getattr(exc, "orig", None)
        constraint = getattr(orig, "constraint_name", None) or ""
        if constraint == "memory_labels_pkey" or "memory_labels_pkey" in str(exc):
            raise ValidationError(
                "Duplicate label in request",
                field="labels",
                field_code="duplicate_label",
            ) from exc
        raise exc

    async def _raise_duplicate_on_hash_violation(
        self,
        command: CreateMemoryCommand,
        ctx: WriteContext,
        exc: IntegrityError,
    ) -> None:
        if not is_active_content_hash_violation(exc):
            raise exc
        existing_id = await self._handle_hash_race(command, ctx.content_hash)
        raise DuplicateMemoryError(existing_id) from exc

    async def _apply_supersession_and_escalations(
        self,
        session,
        command: CreateMemoryCommand,
        memory_id: UUID,
        ctx: WriteContext,
    ) -> int:
        for target_id in ctx.pending_supersede_targets:
            expected_revision = ctx.pending_supersede_revisions.get(target_id)
            if expected_revision is None:
                raise StaleMemoryRevisionError(
                    "Missing observed lifecycle revision for a supersession target"
                )
            await apply_supersession_session(
                session,
                SupersedeApply(
                    org_id=command.org_id,
                    agent_id=command.agent_id,
                    new_memory_id=memory_id,
                    target_memory_id=target_id,
                    expected_revision=expected_revision,
                ),
            )
        escalations = escalations_from_decisions(command.org_id, memory_id, ctx.conflict_decisions)
        return await insert_escalations_session(session, escalations)

    def _created_outcome(self, memory, ctx: WriteContext) -> WriteOutcome:
        embedding_model: str | None = None
        embedding_tuple: tuple[float, ...] | None = None
        if ctx.embedding is not None:
            embedding_tuple = tuple(ctx.embedding)
            embedding_model = self._embedding_identity
        return WriteOutcome(
            kind=WriteOutcomeKind.CREATED,
            memory=memory,
            near_duplicate_candidates=tuple(ctx.near_duplicate_candidates),
            conflict_decisions=tuple(ctx.conflict_decisions),
            embedding=embedding_tuple,
            embedding_model=embedding_model,
        )

    async def _handle_hash_race(self, command: CreateMemoryCommand, content_hash: str) -> UUID:
        existing = await find_active_by_content_hash(
            self._factory,
            ExactHashLookup(
                org_id=command.org_id,
                agent_id=command.agent_id,
                content_hash=content_hash,
            ),
        )
        if existing is None:
            msg = "unique violation without existing active memory"
            raise RuntimeError(msg)
        async with self._factory() as session, session.begin():
            await lock_organization_for_memory_write(session, command.org_id)
            await require_extraction_session(session, _session_fence(command))
            await increment_retrieval_count_session(
                session, RetrievalBump(org_id=command.org_id, memory_id=existing)
            )
        logger.info(
            "content_hash race resolved org_id=%s agent_id=%s winner=%s",
            command.org_id,
            command.agent_id,
            existing,
        )
        return existing


def _session_fence(command: CreateMemoryCommand) -> ExtractionSessionFence:
    return ExtractionSessionFence(
        org_id=command.org_id,
        agent_id=command.agent_id,
        session_id=command.session_id,
        expected_revision=command.expected_session_revision,
    )


def _is_embedding_failure(exc: BaseException) -> bool:
    name = type(exc).__name__
    return name in {
        "EmbeddingClientError",
        "EmbeddingTimeoutError",
        "EmbeddingUnavailableError",
        "EmbeddingRejectedError",
    }
