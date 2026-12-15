"""Write-error classification and stable HTTP envelopes for memory writes.

The helpers here answer two questions about a failed write: *what* failed
(foreign-key constraint inspection, unknown-agent detection) and *how the
failure is reported* (the status/code/message envelope). Keeping the two
together leaves the write orchestration in ``memory_write_support`` free of
driver-specific error sniffing.
"""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.error_metadata import uuid_metadata_label
from app.exceptions import (
    DuplicateMemoryError,
    EmbeddingServiceError,
    MemoryOrganizationUnavailableError,
    StaleLifecycleError,
    StaleMemoryRevisionError,
    ValidationError,
)
from app.schemas.limits import MAX_LABELS

_UNKNOWN_AGENT_CONSTRAINT = "memories_agent_org_fk"
_FOREIGN_KEY_VIOLATION = "23503"
# The ledger's claim INSERT references ibex_core.agents(id) on its own, so a
# globally unknown agent id is the only thing that violates this constraint. An
# agent that exists in another organization passes it and is rejected later by
# the memories (agent_id, org_id) composite FK instead.
_LEDGER_AGENT_CONSTRAINT = "idempotency_ledger_agent_id_fkey"


def _validation_content_message(field_code: str | None) -> str | None:
    if field_code == "content_empty":
        return "Content must not be empty"
    if field_code == "content_too_long":
        return "Content exceeds maximum length"
    if field_code == "agent_id_required":
        return "agent_id is required"
    if field_code == "embedding_required":
        return "Embedding is required"
    return None


def _validation_schema_message(field_code: str | None) -> str | None:
    if field_code == "invalid_label":
        return "Invalid label"
    if field_code == "confidence_out_of_range":
        return "Confidence must be between 0.0 and 1.0"
    if field_code == "labels_required":
        return "At least one label is required"
    return None


def _validation_labels_message(field_code: str | None) -> str:
    if field_code == "too_many_labels":
        return f"At most {MAX_LABELS} labels allowed"
    if field_code == "duplicate_label":
        return "Duplicate label in request"
    return "Invalid memory request"


def _validation_message(field_code: str | None) -> str:
    content_message = _validation_content_message(field_code)
    if content_message is not None:
        return content_message
    schema_message = _validation_schema_message(field_code)
    if schema_message is not None:
        return schema_message
    return _validation_labels_message(field_code)


def _is_foreign_key_violation(orig: object) -> bool:
    """True when the driver error carries the 23503 foreign-key sqlstate."""
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate == _FOREIGN_KEY_VIOLATION


def _named_constraint(orig: object, exc: BaseException) -> str | None:
    """Name the constraint from the driver, falling back to the error text.

    asyncpg populates ``constraint_name``; the message fallback covers a driver
    that only puts it in the error text.
    """
    diag = getattr(orig, "diag", None)
    constraint = getattr(orig, "constraint_name", None) or (
        getattr(diag, "constraint_name", None) if diag is not None else None
    )
    if constraint:
        return str(constraint)
    message = f"{orig!s} {exc!s}"
    for name in (_UNKNOWN_AGENT_CONSTRAINT, _LEDGER_AGENT_CONSTRAINT):
        if name in message:
            return name
    return None


def foreign_key_constraint(exc: BaseException) -> str | None:
    """Name the constraint an ``IntegrityError`` violated, or ``None``.

    Returns ``None`` when the error is not a 23503 foreign-key violation, and
    when the driver reported neither a constraint name nor a message naming a
    known one.
    """
    if not isinstance(exc, IntegrityError):
        return None
    orig = getattr(exc, "orig", None)
    if orig is None or not _is_foreign_key_violation(orig):
        return None
    return _named_constraint(orig, exc)


def is_unknown_agent_violation(exc: BaseException) -> bool:
    """True when a memories insert failed the composite (agent_id, org_id) FK.

    ``memories_agent_org_fk`` is the only constraint that rejects an agent id
    absent from the caller's organization. Mapping it to a 404 keeps "unknown
    agent" from becoming a 500, and the same 404 covers an agent owned by
    another tenant, so the response does not leak existence across orgs.
    """
    return foreign_key_constraint(exc) == _UNKNOWN_AGENT_CONSTRAINT


def is_unknown_agent_ledger_rejection(exc: BaseException) -> bool:
    """True when the ledger refused a claim because the agent row is missing.

    ``PostgresIdempotencyLedger.claim`` raises ``LedgerValidationError`` for any
    foreign-key rejection of its INSERT, which references both
    ``ibex_core.organizations(id)`` and ``ibex_core.agents(id)``. Only the agent
    case has an unkeyed counterpart — an unknown agent is a 404 there — so a
    keyed request must answer 404 as well rather than turning the same condition
    into a 400. The organization case keeps its existing 400. The constraint the
    database named is the only thing that distinguishes them, and the ledger
    keeps the ``IntegrityError`` as the validation error's cause.
    """
    cause = exc.__cause__
    return cause is not None and foreign_key_constraint(cause) == _LEDGER_AGENT_CONSTRAINT


def http_error_for_unknown_agent() -> HTTPException:
    """404 for an agent id the caller's organization cannot resolve."""
    return HTTPException(
        status_code=404,
        detail={"code": "NOT_FOUND", "message": "Agent not found"},
    )


def http_error_for_write(exc: BaseException) -> HTTPException:
    """Map a domain write failure to its stable HTTP envelope."""
    if isinstance(exc, MemoryOrganizationUnavailableError):
        return HTTPException(
            status_code=409,
            detail={
                "code": "ORG_UNAVAILABLE",
                "message": "Organization no longer accepts memory writes",
            },
        )
    if isinstance(exc, StaleMemoryRevisionError):
        return HTTPException(
            status_code=409,
            detail={
                "code": "STALE_MEMORY_REVISION",
                "message": "Lifecycle revision is stale",
            },
        )
    if isinstance(exc, StaleLifecycleError):
        return HTTPException(
            status_code=409,
            detail={
                "code": "STALE_LIFECYCLE_REVISION",
                "message": "Lifecycle revision is stale",
            },
        )
    if isinstance(exc, DuplicateMemoryError):
        return HTTPException(
            status_code=409,
            detail={
                "code": "DUPLICATE_CONTENT",
                "message": "A memory with identical content already exists",
                "existing_memory_id": uuid_metadata_label(exc.existing_id),
            },
        )
    if isinstance(exc, ValidationError):
        return HTTPException(
            status_code=400,
            detail={
                "code": "VALIDATION_ERROR",
                "message": _validation_message(exc.field_code),
            },
        )
    if isinstance(exc, EmbeddingServiceError):
        return HTTPException(
            status_code=503,
            detail={"code": "EMBEDDING_FAILED", "message": "Embedding service unavailable"},
        )
    raise exc


def http_internal_error_for_write() -> HTTPException:
    return HTTPException(
        status_code=500,
        detail={"code": "INTERNAL_ERROR", "message": "Memory write failed"},
    )


def idempotency_unavailable_error() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail={
            "code": "IDEMPOTENCY_UNAVAILABLE",
            "message": "Idempotency ledger unavailable",
        },
    )
