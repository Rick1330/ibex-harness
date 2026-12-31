"""HTTP support for POST /v1/memories: write orchestration + response assembly.

The route sequences authorization, idempotency and the write orchestrator; this
module holds the parts that turn a request into a ``CreateMemoryCommand`` and a
``WriteOutcome`` into the 201/202 response. For a keyed write the response is
assembled and finalized on the write's own transaction through
``before_commit``; unkeyed writes build the same payload without touching the
ledger. Error classification lives in ``memory_write_errors`` and the ledger
claim lifecycle in ``memory_write_idempotency``.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, NoReturn
from uuid import UUID

from fastapi import HTTPException
from ibex_idempotency import FinalizeSpec, LedgerError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.client import ValidateResult
from app.exceptions import (
    DuplicateMemoryError,
    EmbeddingServiceError,
    MemoryOrganizationUnavailableError,
    StaleLifecycleError,
    ValidationError,
)
from app.routers.memory_write_errors import (
    http_error_for_unknown_agent,
    http_error_for_write,
    http_internal_error_for_write,
    idempotency_unavailable_error,
    is_unknown_agent_violation,
)
from app.routers.memory_write_idempotency import (
    IdempotencyHandle,
    erased_create_prepare,
    release_idempotency,
    stop_idempotency_heartbeat,
)
from app.schemas.memories import (
    CreateMemoryMeta,
    CreateMemoryRequest,
    CreateMemoryResponse,
    DeduplicationMeta,
    MemoryData,
    QuarantineMemoryData,
    QuarantineMemoryResponse,
)
from app.write.errors import WriteCommitError
from app.write.labels import MemoryLabelInput, resolve_write_labels
from app.write.models import (
    CreateMemoryCommand,
    MemoryRow,
    WriteOutcome,
    WriteOutcomeKind,
)
from app.write.orchestrator import BeforeCommit

logger = logging.getLogger(__name__)

#: Stable quarantine messages. ``meta.message`` is caller-visible contract: a
#: reason keeps its exact wording once shipped.
QUARANTINE_MESSAGES: dict[str, str] = {
    "pii_low_confidence": "Memory quarantined for review due to PII detection",
    "prompt_injection_heuristic": (
        "Memory quarantined for review due to suspected prompt injection"
    ),
}


@dataclass(slots=True)
class KeyedResponseHolder:
    """Carries the payload finalized inside the keyed write transaction."""

    payload: CreateMemoryResponse | QuarantineMemoryResponse | None = None


async def create_memory_outcome(
    orchestrator: Any,
    command: CreateMemoryCommand,
    idem: IdempotencyHandle,
    *,
    before_commit: BeforeCommit | None = None,
) -> WriteOutcome:
    """Run the write and map every failure to its stable HTTP envelope.

    The domain errors keep their specific status; an unknown agent is the
    composite-FK 404; anything else is a logged 500. The idempotency slot is
    released on every failure path so a retry can re-claim it. A keyed finalize
    or commit failure maps to 503 ``IDEMPOTENCY_UNAVAILABLE`` because the write
    was rolled back rather than committed without its replay record.
    """
    try:
        return await orchestrator.create(command, before_commit=before_commit)
    except Exception as exc:  # noqa: BLE001 - helper re-raises the mapped error
        await _handle_write_exception(
            exc, idem=idem, command=command, before_commit=before_commit
        )


_DOMAIN_WRITE_ERRORS = (
    DuplicateMemoryError,
    ValidationError,
    EmbeddingServiceError,
    StaleLifecycleError,
    MemoryOrganizationUnavailableError,
)


async def _handle_write_exception(
    exc: Exception,
    *,
    idem: IdempotencyHandle,
    command: CreateMemoryCommand,
    before_commit: BeforeCommit | None,
) -> NoReturn:
    if isinstance(exc, _DOMAIN_WRITE_ERRORS):
        await release_idempotency(idem)
        raise http_error_for_write(exc) from exc
    if _is_keyed_write_failure(exc, idem, before_commit):
        await _fail_keyed_idempotency(
            idem,
            org_id=command.org_id,
            exc=exc,
            event="memory write idempotency failed",
        )
    await release_idempotency(idem)
    raise _unexpected_write_error(command, command.org_id, exc) from exc


def _is_keyed_write_failure(
    exc: BaseException,
    idem: IdempotencyHandle,
    before_commit: BeforeCommit | None,
) -> bool:
    if not isinstance(exc, (LedgerError, WriteCommitError)):
        return False
    return _is_keyed_write(idem, before_commit)


def _is_keyed_write(
    idem: IdempotencyHandle,
    before_commit: BeforeCommit | None,
) -> bool:
    if idem.active:
        return True
    return before_commit is not None


async def _fail_keyed_idempotency(
    idem: IdempotencyHandle,
    *,
    org_id: UUID,
    exc: BaseException,
    event: str,
) -> NoReturn:
    await release_idempotency(idem)
    logger.warning(
        "%s org_id=%s error_class=%s",
        event,
        org_id,
        type(exc).__name__,
    )
    raise idempotency_unavailable_error() from exc


def _unexpected_write_error(
    command: CreateMemoryCommand,
    org_id: UUID,
    exc: Exception,
) -> HTTPException:
    if is_unknown_agent_violation(exc):
        return http_error_for_unknown_agent()
    logger.exception(
        "memory write failed org_id=%s agent_id=%s error_class=%s",
        org_id,
        command.agent_id,
        type(exc).__name__,
    )
    return http_internal_error_for_write()


def created_by_user_from_token(token: ValidateResult) -> UUID | None:
    """Return the token's user id when it is a valid UUID, else ``None``.

    ``user_id`` is an optional string claim. A legacy or non-UUID claim must
    never fail a write that is otherwise valid, and the raw value is never
    logged.
    """
    raw = (token.user_id or "").strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except (ValueError, AttributeError):
        return None


def memory_command_from_request(
    request: CreateMemoryRequest,
    org_id: UUID,
    *,
    created_by_user: UUID | None = None,
) -> CreateMemoryCommand:
    label_inputs: tuple[MemoryLabelInput, ...] | None = None
    if request.labels is not None:
        label_inputs = tuple(
            MemoryLabelInput(label=item.label, confidence=item.confidence)
            for item in request.labels
        )
    resolved = resolve_write_labels(
        category=request.category,
        confidence=request.confidence,
        labels=label_inputs,
    )
    return CreateMemoryCommand(
        org_id=org_id,
        agent_id=request.agent_id,
        content=request.content,
        category=resolved[0].label,
        confidence=request.confidence,
        session_id=request.session_id,
        visibility=request.visibility,
        tags=tuple(request.tags),
        pinned=request.pinned,
        metadata=request.metadata,
        valid_from=request.valid_from,
        valid_until=request.valid_until,
        expires_at=request.expires_at,
        expected_session_revision=request.expected_session_revision,
        labels=resolved,
        created_by_user=created_by_user,
    )


def memory_data_from_outcome(outcome: WriteOutcome, org_id: UUID) -> MemoryData:
    memory = outcome.memory
    return MemoryData(
        id=memory.id,
        agent_id=memory.agent_id,
        org_id=org_id,
        content=memory.content,
        content_tokens=memory.content_tokens,
        category=memory.category,
        confidence=memory.confidence,
        source=memory.source,
        status=memory.status,
        visibility=memory.visibility,
        pinned=memory.pinned,
        tags=list(memory.tags),
        retrieval_count=memory.retrieval_count,
        usefulness_score=memory.usefulness_score,
        pii_detected=memory.pii_detected,
        session_id=memory.session_id,
        metadata=memory.metadata,
        created_at=memory.created_at,
        updated_at=memory.updated_at,
        lifecycle_revision=memory.lifecycle_revision,
    )


def quarantine_reason_for(memory: MemoryRow) -> str:
    """Map a persisted quarantine row back to the reason that caused it.

    The pipeline keeps ``quarantine_reason`` in memory only — there is no column
    for it — so the response derives the reason from ``pii_detected``, which is
    persisted. ``InjectionStage`` runs before ``PiiStage`` and stops the pipeline
    on a match, so ``pii_detected`` is set only when PII caused the quarantine.
    A row that is neither is reported as the injection heuristic: unknown
    quarantine content is untrusted content.
    """
    if memory.pii_detected:
        return "pii_low_confidence"
    return "prompt_injection_heuristic"


def created_response_payload(
    outcome: WriteOutcome,
    org_id: UUID,
    elapsed_ms: int,
) -> CreateMemoryResponse:
    return CreateMemoryResponse(
        data=memory_data_from_outcome(outcome, org_id),
        meta=CreateMemoryMeta(
            deduplication=DeduplicationMeta(
                is_duplicate=False,
                similar_memories=list(outcome.near_duplicate_candidates),
            ),
            processing_time_ms=elapsed_ms,
        ),
    )


def quarantine_response_payload(outcome: WriteOutcome) -> QuarantineMemoryResponse:
    reason = quarantine_reason_for(outcome.memory)
    return QuarantineMemoryResponse(
        data=QuarantineMemoryData(
            id=outcome.memory.id,
            status="quarantined",
            lifecycle_revision=outcome.memory.lifecycle_revision,
            pii_detected=outcome.memory.pii_detected,
            quarantine_reason=reason,
        ),
        meta={"message": QUARANTINE_MESSAGES[reason]},
    )


def keyed_before_commit(
    *,
    idem: IdempotencyHandle,
    org_id: UUID,
    start: float,
    holder: KeyedResponseHolder,
) -> BeforeCommit:
    """Build the in-transaction callback that finalizes a keyed write.

    Runs on the write's own session before commit, so the memory row, lifecycle
    event and ledger finalization commit or roll back together. The callback is
    a no-op when the handle holds no active claim.
    """

    async def before_commit(session: AsyncSession, outcome: WriteOutcome) -> None:
        if not idem.active:
            return
        # Stop the lease heartbeat before the terminal ledger finalize so it
        # cannot race the finalization inside this transaction.
        await stop_idempotency_heartbeat(idem)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if outcome.kind == WriteOutcomeKind.QUARANTINED:
            payload: CreateMemoryResponse | QuarantineMemoryResponse = (
                quarantine_response_payload(outcome)
            )
            status = 202
        else:
            payload = created_response_payload(outcome, org_id, elapsed_ms)
            status = 201
        body = payload.model_dump_json().encode("utf-8")
        await idem.ledger.finalize_in_transaction(
            session,
            idem.claim,
            FinalizeSpec(
                status=status,
                response=body,
                prepare=erased_create_prepare(
                    memory_id=outcome.memory.id, org_id=org_id, body=body
                ),
            ),
        )
        holder.payload = payload

    return before_commit
