"""Ledger-backed agent lifecycle mutation shared by management and operator routes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from uuid import UUID

from fastapi import Request, Response

from app.idempotency import IdempotencyGate, MutationOutcome
from app.operator_agent_audit import (
    OperatorAgentAuditContext,
    OperatorAgentAuditOutcome,
    append_operator_agent_audit,
)
from app.revocation_publish import TokenRevocationPublisher
from app.schemas.agents import AgentResponse
from app.services import agents as agent_service
from app.services.agents import LifecycleAction


def token_publisher(request: Request) -> TokenRevocationPublisher | None:
    return request.app.state.api.token_revocation_publisher  # type: ignore[no-any-return]


def _identity(agent: AgentResponse) -> AgentResponse:
    return agent


@dataclass(frozen=True, slots=True)
class LifecycleRequest:
    """One lifecycle transition and its optional operator audit context."""

    action: LifecycleAction
    agent_id: UUID
    audit: OperatorAgentAuditContext | None = None


@dataclass(frozen=True, slots=True)
class _LifecycleCall:
    """One lifecycle request plus its response projection."""

    request: LifecycleRequest
    project: Callable[[AgentResponse], object]


async def _lifecycle_mutation(
    idempotency: IdempotencyGate,
    call: _LifecycleCall,
) -> MutationOutcome:
    request = call.request
    updated, pending = await agent_service.set_agent_status_in_session(
        idempotency.session,
        agent_service.AgentRef(idempotency.token.org_id, request.agent_id),
        request.action,
    )
    if request.audit is not None:
        await append_operator_agent_audit(
            idempotency.session,
            request.audit,
            OperatorAgentAuditOutcome(
                status_after=str(updated.status),
                idempotency_keyed=idempotency.key is not None,
            ),
        )
    callback = partial(
        agent_service.publish_revocations,
        token_publisher(idempotency.request),
        pending,
    )
    return MutationOutcome(result=call.project(updated), after_commit=(callback,))


async def run_agent_lifecycle[ResultT](
    idempotency: IdempotencyGate,
    request: LifecycleRequest,
    project: Callable[[AgentResponse], ResultT] = _identity,
) -> ResultT | Response:
    """Apply one lifecycle transition, projecting before the response is stored.

    The projection runs inside the mutation so an idempotent replay stores and
    returns the caller's response shape (management ``AgentResponse`` or the
    operator ``OperatorAgent``), never a wider projection. Operator-session
    mutations carry ``audit`` on the request so the append runs in the same
    transaction.
    """
    call = _LifecycleCall(request=request, project=project)
    result: ResultT | Response = await idempotency.execute(
        payload={},
        mutate=partial(_lifecycle_mutation, idempotency, call),
    )
    return result
