"""Ledger-backed agent lifecycle mutation shared by management and operator routes."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from uuid import UUID

from fastapi import Request, Response

from app.idempotency import IdempotencyGate, MutationOutcome
from app.revocation_publish import TokenRevocationPublisher
from app.schemas.agents import AgentResponse
from app.services import agents as agent_service
from app.services.agents import LifecycleAction


def token_publisher(request: Request) -> TokenRevocationPublisher | None:
    return request.app.state.api.token_revocation_publisher  # type: ignore[no-any-return]


def _identity(agent: AgentResponse) -> AgentResponse:
    return agent


async def _lifecycle_mutation(
    idempotency: IdempotencyGate,
    action: LifecycleAction,
    agent_id: UUID,
    project: Callable[[AgentResponse], object],
) -> MutationOutcome:
    updated, pending = await agent_service.set_agent_status_in_session(
        idempotency.session,
        agent_service.AgentRef(idempotency.token.org_id, agent_id),
        action,
    )
    callback = partial(
        agent_service.publish_revocations,
        token_publisher(idempotency.request),
        pending,
    )
    return MutationOutcome(result=project(updated), after_commit=(callback,))


async def run_agent_lifecycle[ResultT](
    idempotency: IdempotencyGate,
    action: LifecycleAction,
    agent_id: UUID,
    project: Callable[[AgentResponse], ResultT] = _identity,
) -> ResultT | Response:
    """Apply one lifecycle transition, projecting before the response is stored.

    The projection runs inside the mutation so an idempotent replay stores and
    returns the caller's response shape (management ``AgentResponse`` or the
    operator ``OperatorAgent``), never a wider projection.
    """
    result: ResultT | Response = await idempotency.execute(
        payload={},
        mutate=partial(_lifecycle_mutation, idempotency, action, agent_id, project),
    )
    return result
