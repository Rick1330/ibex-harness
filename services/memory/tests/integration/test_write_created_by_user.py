"""Integration tests for GAP-007 memory provenance (created_by_user) persistence."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.write.models import CreateMemoryCommand, WriteOutcomeKind
from tests.integration.conftest import seed_org_agent_memory, with_service_org
from tests.integration.write_orchestrator_support import (
    OrchestratorTestDeps,
    build_orchestrator,
    ensure_pii_ready,
)

pytestmark = pytest.mark.integration


async def _seed_user(
    factory: async_sessionmaker[AsyncSession], *, org_id: UUID
) -> UUID:
    """Insert a user row in ``org_id`` on the owner login."""
    user_id = uuid4()
    async with factory() as session, session.begin():
        await session.execute(
            text(
                """
                INSERT INTO ibex_core.users (id, org_id, email, name)
                VALUES (:id, :org_id, :email, :name)
                """
            ),
            {
                "id": str(user_id),
                "org_id": str(org_id),
                "email": f"user-{user_id.hex[:8]}@example.com",
                "name": "Provenance User",
            },
        )
    return user_id


async def _created_by_user(
    factory: async_sessionmaker[AsyncSession], *, org_id: UUID, memory_id: UUID
) -> UUID | None:
    async with factory() as session:
        await with_service_org(session, org_id)
        value = await session.scalar(
            text(
                """
                SELECT created_by_user FROM ibex_core.memories
                WHERE id = :id AND org_id = :org
                """
            ),
            {"id": str(memory_id), "org": str(org_id)},
        )
    return value


@pytest.mark.asyncio
async def test_orchestrator_persists_created_by_user_only_within_org(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    store,
) -> None:
    org_a, agent_a, _ = await seed_org_agent_memory(session_factory, content="seed a")
    org_b, _agent_b, _ = await seed_org_agent_memory(session_factory, content="seed b")
    same_org_user = await _seed_user(session_factory, org_id=org_a)
    other_org_user = await _seed_user(session_factory, org_id=org_b)

    orch = build_orchestrator(OrchestratorTestDeps(session_factory, settings, store))
    await ensure_pii_ready(orch)

    async def create(content: str, created_by_user: UUID | None) -> UUID:
        outcome = await orch.create(
            CreateMemoryCommand(
                org_id=org_a,
                agent_id=agent_a,
                content=content,
                created_by_user=created_by_user,
            )
        )
        assert outcome.kind == WriteOutcomeKind.CREATED
        return outcome.memory.id

    same_memory_id = await create(
        "User prefers dark mode for provenance same org", same_org_user
    )
    cross_memory_id = await create(
        "User prefers light mode for provenance cross org", other_org_user
    )
    absent_memory_id = await create(
        "User prefers system theme for provenance absent user", None
    )

    assert (
        await _created_by_user(
            session_factory, org_id=org_a, memory_id=same_memory_id
        )
        == same_org_user
    )
    assert (
        await _created_by_user(
            session_factory, org_id=org_a, memory_id=cross_memory_id
        )
        is None
    )
    assert (
        await _created_by_user(
            session_factory, org_id=org_a, memory_id=absent_memory_id
        )
        is None
    )
