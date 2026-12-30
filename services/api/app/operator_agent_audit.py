"""Same-transaction audit append for operator agent lifecycle mutations.

Each applied operator-session activate/pause/archive mutation appends exactly
one row to ``ibex_core.privacy_audit_ledger`` through the narrow SECURITY
DEFINER wrapper ``ibex_core.operator_agent_audit_append``. The append runs on
the request session, so it commits or rolls back with the status transition and
the idempotency finalize; an append failure raises ``503 SERVICE_DEGRADED`` so
the gate rolls the mutation back and releases its claim.

Only identifiers and result metadata are audited: organization, operator
subject, action, agent id, status after, step-up proof id, whether the request
was idempotency-keyed, and the request id. No request body, token, TOTP, PAT,
agent config, or memory content is sent or logged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from apierror_py import SERVICE_DEGRADED
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError
from app.reqid import require_current

logger = logging.getLogger(__name__)

_AUDIT_UNAVAILABLE_MESSAGE = "audit unavailable"

_AUDIT_APPEND_SQL = """
    SELECT id, org_id, seq, prev_hash, row_hash, created_at
    FROM ibex_core.operator_agent_audit_append(
        CAST(:org_id AS uuid),
        CAST(:actor_user_id AS uuid),
        CAST(:action AS text),
        CAST(:agent_id AS uuid),
        CAST(:status_after AS text),
        CAST(:step_up_jti AS text),
        CAST(:idempotency_keyed AS boolean),
        CAST(:request_id AS text)
    )
"""


@dataclass(frozen=True, slots=True)
class OperatorAgentAuditContext:
    """Server-derived audit fields for one operator lifecycle request."""

    org_id: UUID
    agent_id: UUID | str
    actor_user_id: UUID | str
    action: str
    step_up_jti: str
    request_id: str


@dataclass(frozen=True, slots=True)
class OperatorAgentAuditOutcome:
    """Applied transition result recorded alongside the audit row."""

    status_after: str
    idempotency_keyed: bool


def operator_agent_audit_context(
    request: Request,
    *,
    org_id: UUID,
    agent_id: UUID,
    actor_user_id: str,
) -> OperatorAgentAuditContext:
    """Derive the audit context from the verified step-up result and request id.

    ``enforce_step_up`` sets the action and proof id on ``request.state`` only
    after the proof is accepted, so a denied request never reaches this builder
    with a bound action.
    """
    return OperatorAgentAuditContext(
        org_id=org_id,
        agent_id=agent_id,
        actor_user_id=actor_user_id,
        action=str(getattr(request.state, "ibex_step_up_action", "") or ""),
        step_up_jti=str(getattr(request.state, "ibex_step_up_jti", "") or ""),
        request_id=require_current(),
    )


def _audit_unavailable() -> ApiError:
    return ApiError(code=SERVICE_DEGRADED, message=_AUDIT_UNAVAILABLE_MESSAGE)


def _as_uuid(value: object) -> UUID | None:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _log_audit_failure(org_id: object, error_class: str) -> None:
    # Never log the actor, agent, proof, request id, or database error text, and
    # do not echo a malformed org identifier.
    org_label = str(org_id) if isinstance(org_id, UUID) else "invalid"
    logger.warning(
        "operator agent audit append failed error_class=%s org_id=%s",
        error_class,
        org_label,
    )


def _invalid_identifier_error(org_id: object) -> ApiError:
    _log_audit_failure(org_id, "ValueError")
    return _audit_unavailable()


def _require_audit_identifiers(
    context: OperatorAgentAuditContext,
) -> tuple[UUID, UUID, UUID]:
    actor = _as_uuid(context.actor_user_id)
    if actor is None:
        raise _invalid_identifier_error(context.org_id)
    agent = _as_uuid(context.agent_id)
    if agent is None:
        raise _invalid_identifier_error(context.org_id)
    if not isinstance(context.org_id, UUID):
        raise _invalid_identifier_error(context.org_id)
    return context.org_id, actor, agent


async def append_operator_agent_audit(
    session: AsyncSession,
    context: OperatorAgentAuditContext,
    outcome: OperatorAgentAuditOutcome,
) -> None:
    """Append one operator lifecycle audit row on the caller's transaction."""
    org_id, actor, agent = _require_audit_identifiers(context)
    try:
        await session.execute(
            text(_AUDIT_APPEND_SQL),  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
            {
                "org_id": str(org_id),
                "actor_user_id": str(actor),
                "action": context.action,
                "agent_id": str(agent),
                "status_after": outcome.status_after,
                "step_up_jti": context.step_up_jti,
                "idempotency_keyed": bool(outcome.idempotency_keyed),
                "request_id": context.request_id,
            },
        )
    except (SQLAlchemyError, OSError) as exc:
        _log_audit_failure(context.org_id, type(exc).__name__)
        raise _audit_unavailable() from exc


__all__ = [
    "OperatorAgentAuditContext",
    "OperatorAgentAuditOutcome",
    "append_operator_agent_audit",
    "operator_agent_audit_context",
]
