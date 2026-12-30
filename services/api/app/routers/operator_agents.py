"""Authenticated operator agent read and lifecycle mutation routes."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent_lifecycle import LifecycleRequest, run_agent_lifecycle
from app.authz import require_operator_metadata_session
from app.deps import operator_org_session
from app.idempotency import IdempotencyGate, OperatorIdempotency
from app.operator_agent_audit import operator_agent_audit_context
from app.operator_session_auth import OperatorSessionAuthorization
from app.pagination import CursorPage
from app.schemas.agents import AgentListQuery
from app.schemas.errors import OPERATOR_ERROR_RESPONSES
from app.schemas.operator_agents import OperatorAgent
from app.services import agents as agent_service
from app.services.agents import AgentListFilters, LifecycleAction, ListAgentsArgs

router = APIRouter(
    prefix="/v1/operator/agents", tags=["operator-agents"], responses=OPERATOR_ERROR_RESPONSES
)

OperatorSession = Annotated[
    OperatorSessionAuthorization,
    Depends(require_operator_metadata_session),
]
OperatorSessionDatabase = Annotated[AsyncSession, Depends(operator_org_session)]


@router.get("")
async def operator_agent_list(
    operator: OperatorSession,
    session: OperatorSessionDatabase,
    query: Annotated[AgentListQuery, Query()],
) -> CursorPage[OperatorAgent]:
    page = await agent_service.list_agents(
        session,
        ListAgentsArgs(
            org_id=operator.org_id,
            cursor=query.cursor,
            limit=query.limit,
            filters=AgentListFilters(
                status=query.status,
                tags=query.tags,
                search=query.search,
            ),
        ),
    )
    return CursorPage[OperatorAgent](
        data=[OperatorAgent.from_agent(agent) for agent in page.data],
        pagination=page.pagination,
    )


@router.get("/{agent_id}")
async def operator_agent_detail(
    agent_id: UUID,
    operator: OperatorSession,
    session: OperatorSessionDatabase,
) -> OperatorAgent:
    agent = await agent_service.get_agent(session, operator.org_id, agent_id)
    return OperatorAgent.from_agent(agent)


async def _operator_lifecycle(
    idempotency: IdempotencyGate,
    action: LifecycleAction,
    agent_id: UUID,
) -> OperatorAgent | Response:
    audit = operator_agent_audit_context(
        idempotency.request,
        org_id=idempotency.token.org_id,
        agent_id=agent_id,
        actor_user_id=idempotency.token.user_id or "",
    )
    return await run_agent_lifecycle(
        idempotency,
        LifecycleRequest(action=action, agent_id=agent_id, audit=audit),
        OperatorAgent.from_agent,
    )


@router.post("/{agent_id}/activate")
async def operator_agent_activate(
    agent_id: UUID,
    idempotency: OperatorIdempotency,
) -> OperatorAgent:
    return await _operator_lifecycle(idempotency, "activate", agent_id)  # type: ignore[return-value]


@router.post("/{agent_id}/pause")
async def operator_agent_pause(
    agent_id: UUID,
    idempotency: OperatorIdempotency,
) -> OperatorAgent:
    return await _operator_lifecycle(idempotency, "pause", agent_id)  # type: ignore[return-value]


@router.post("/{agent_id}/archive")
async def operator_agent_archive(
    agent_id: UUID,
    idempotency: OperatorIdempotency,
) -> OperatorAgent:
    return await _operator_lifecycle(idempotency, "archive", agent_id)  # type: ignore[return-value]
