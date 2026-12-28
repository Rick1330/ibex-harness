"""Agent management routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.client import ValidateResult
from app.authz import RequireMetadataRead, RequireOrgSettings
from app.deps import org_session, require_token
from app.idempotency import Idempotency, IdempotencyGate
from app.pagination import CursorPage
from app.revocation_publish import TokenRevocationPublisher
from app.schemas.agents import (
    AgentCreate,
    AgentListQuery,
    AgentPatch,
    AgentResponse,
)
from app.services import agents as agent_service
from app.services.agents import AgentListFilters, ListAgentsArgs

router = APIRouter(prefix="/v1/agents", tags=["agents"])


def _optional_user_uuid(raw: str | None) -> UUID | None:
    if not raw:
        return None
    try:
        return UUID(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class _AgentListCtx:
    org_id: UUID
    session: AsyncSession
    query: AgentListQuery


def _agent_list_ctx(
    token: Annotated[ValidateResult, Depends(require_token)],
    session: Annotated[AsyncSession, Depends(org_session)],
    query: Annotated[AgentListQuery, Query()],
) -> _AgentListCtx:
    return _AgentListCtx(org_id=token.org_id, session=session, query=query)


@router.get("")
async def list_agents(
    ctx: Annotated[_AgentListCtx, Depends(_agent_list_ctx)],
    _metadata: RequireMetadataRead,
) -> CursorPage[AgentResponse]:
    return await agent_service.list_agents(
        ctx.session,
        ListAgentsArgs(
            org_id=ctx.org_id,
            cursor=ctx.query.cursor,
            limit=ctx.query.limit,
            filters=AgentListFilters(
                status=ctx.query.status,
                tags=ctx.query.tags,
                search=ctx.query.search,
            ),
        ),
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_agent(
    body: AgentCreate,
    token: RequireOrgSettings,
    session: Annotated[AsyncSession, Depends(org_session)],
) -> AgentResponse:
    created_by = _optional_user_uuid(token.user_id)
    return await agent_service.create_agent(
        session,
        agent_service.CreateAgentArgs(
            org_id=token.org_id, body=body, created_by=created_by
        ),
    )


@router.get("/{agent_id}")
async def get_agent(
    agent_id: UUID,
    token: RequireMetadataRead,
    session: Annotated[AsyncSession, Depends(org_session)],
) -> AgentResponse:
    return await agent_service.get_agent(session, token.org_id, agent_id)


@router.patch("/{agent_id}")
async def patch_agent(
    agent_id: UUID, body: AgentPatch, idempotency: Idempotency
) -> AgentResponse:
    return await idempotency.execute(
        payload=body.model_dump(mode="json", exclude_unset=True),
        mutate=lambda: agent_service.patch_agent(
            idempotency.session, idempotency.token.org_id, agent_id, body
        ),
    )


async def _soft_delete(
    session: AsyncSession,
    org_id: UUID,
    agent_id: UUID,
    token_publisher: TokenRevocationPublisher | None,
) -> Response:
    await agent_service.soft_delete_agent(session, org_id, agent_id, token_publisher)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _token_publisher(request: Request) -> TokenRevocationPublisher | None:
    return request.app.state.api.token_revocation_publisher


@router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_agent(agent_id: UUID, request: Request, idempotency: Idempotency) -> Response:
    return await idempotency.execute(
        payload={},
        mutate=lambda: _soft_delete(
            idempotency.session,
            idempotency.token.org_id,
            agent_id,
            _token_publisher(request),
        ),
    )


async def _lifecycle(
    idempotency: IdempotencyGate,
    action: Literal["activate", "pause", "archive"],
    agent_id: UUID,
) -> AgentResponse:
    return await idempotency.execute(
        payload={},
        mutate=lambda: agent_service.set_agent_status(
            idempotency.session,
            agent_service.AgentRef(idempotency.token.org_id, agent_id),
            action,
            _token_publisher(idempotency.request),
        ),
    )


@router.post("/{agent_id}/activate")
async def activate_agent(agent_id: UUID, idempotency: Idempotency) -> AgentResponse:
    return await _lifecycle(idempotency, "activate", agent_id)


@router.post("/{agent_id}/pause")
async def pause_agent(agent_id: UUID, idempotency: Idempotency) -> AgentResponse:
    return await _lifecycle(idempotency, "pause", agent_id)


@router.post("/{agent_id}/archive")
async def archive_agent(agent_id: UUID, idempotency: Idempotency) -> AgentResponse:
    return await _lifecycle(idempotency, "archive", agent_id)
