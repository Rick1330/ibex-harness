"""Integration: metadata-only operator memory reads honor tenant scope and 404."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from apierror_py import NOT_FOUND
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_with_org
from app.errors import ApiError
from app.schemas.operator_memories import OperatorMemoryDetail
from app.services.operator_memories import (
    ListMemoriesArgs,
    MemoryListFilters,
    get_operator_memory,
    list_operator_memories,
)

pytestmark = pytest.mark.integration

START = datetime(2026, 11, 2, 8, tzinfo=UTC)
# Poison rows carry the memory_id of an org A memory but belong to org B. A read
# that filters only on memory_id (forgetting org_id) would surface them in org A.
# A1's is one extra transition on a short history; A2's is its newest revision, so
# a leak would also take a slot on A2's truncated page.
POISON_A1_REVISION = 99
POISON_A1_EVENT_TYPE = "purged"
POISON_A1_OCCURRED_AT = START + timedelta(days=1)
POISON_A2_REVISION = 100
POISON_A2_EVENT_TYPE = "purged"
POISON_A2_OCCURRED_AT = START + timedelta(days=2)

_LIFECYCLE_EVENT_TYPES = (
    "created",
    "quarantined",
    "content_updated",
    "superseded",
    "forgotten",
    "expired",
    "purged",
)


async def _seed_org(session: AsyncSession, org_id: UUID, name: str) -> None:
    await session.execute(
        text(
            "INSERT INTO ibex_core.organizations (id, name, slug) "
            "VALUES (CAST(:id AS uuid), :name, :slug)"
        ),
        {"id": str(org_id), "name": name, "slug": f"mem-rls-{org_id.hex}"},
    )


async def _seed_agent(session: AsyncSession, org_id: UUID, agent_id: UUID, name: str) -> None:
    await session.execute(
        text(
            "INSERT INTO ibex_core.agents (id, org_id, name, slug, status) "
            "VALUES (CAST(:id AS uuid), CAST(:org_id AS uuid), :name, :slug, 'active')"
        ),
        {
            "id": str(agent_id),
            "org_id": str(org_id),
            "name": name,
            "slug": f"mem-rls-{agent_id.hex}",
        },
    )


@dataclass(frozen=True)
class SeedMemory:
    org_id: UUID
    agent_id: UUID
    memory_id: UUID
    content: str
    category: str = "factual"
    status: str = "active"
    created_at: datetime = START
    metadata: str = '{"visibility":"agent","pinned":false,"tags":["support"]}'


async def _seed_memory(session: AsyncSession, seed: SeedMemory) -> None:
    await session.execute(
        text(
            """
            INSERT INTO ibex_core.memories (
              id, org_id, agent_id, content, content_hash, content_tokens,
              category, status, confidence, usefulness_score, source,
              retrieval_count, pii_detected, pii_redacted, metadata,
              valid_from, observed_at, created_at, updated_at
            ) VALUES (
              CAST(:id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid),
              :content, :content_hash, 7, :category, :status, 0.80, 0.50,
              'extracted', 2, FALSE, FALSE,
              CAST(:metadata AS jsonb),
              :created_at, :created_at, :created_at, :created_at
            )
            """
        ),
        {
            "id": str(seed.memory_id),
            "org_id": str(seed.org_id),
            "agent_id": str(seed.agent_id),
            "content": seed.content,
            "content_hash": f"hash-{seed.memory_id.hex}",
            "category": seed.category,
            "status": seed.status,
            "created_at": seed.created_at,
            "metadata": seed.metadata,
        },
    )


@dataclass(frozen=True)
class LifecycleEvent:
    """One recorded transition of a memory, as the lifecycle history stores it."""

    revision: int
    event_type: str
    occurred_at: datetime


def _lifecycle_event_type(revision: int) -> str:
    """Pin one event type per revision so a retention assertion proves *which* rows survive."""
    return _LIFECYCLE_EVENT_TYPES[(revision - 1) % len(_LIFECYCLE_EVENT_TYPES)]


async def _seed_lifecycle_event(
    session: AsyncSession, org_id: UUID, memory_id: UUID, event: LifecycleEvent
) -> None:
    params = {
        "org_id": str(org_id),
        "memory_id": str(memory_id),
        "revision": event.revision,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
    }
    await session.execute(
        text(
            "INSERT INTO ibex_core.memory_lifecycle_outbox "
            "(org_id, memory_id, revision, event_type, occurred_at) "
            "VALUES (CAST(:org_id AS uuid), CAST(:memory_id AS uuid), "
            ":revision, :event_type, :occurred_at)"
        ),
        params,
    )
    await session.execute(
        text(
            "INSERT INTO ibex_core.memory_revision_ledger "
            "(org_id, memory_id, revision, event_type, occurred_at) "
            "VALUES (CAST(:org_id AS uuid), CAST(:memory_id AS uuid), "
            ":revision, :event_type, :occurred_at)"
        ),
        params,
    )


async def _cleanup(
    session_factory: async_sessionmaker[AsyncSession], org_a: UUID, org_b: UUID
) -> None:
    async with session_factory() as cleanup, cleanup.begin():
        # Lifecycle history rows are deliberately not FK-cascaded, so they outlive the
        # organization row and must be removed explicitly before the memories they name.
        # The cleanup connection is the migration owner (ibex), which the append-only
        # trigger permits; application roles cannot delete ledger rows.
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.memory_revision_ledger "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            {"a": str(org_a), "b": str(org_b)},
        )
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.memory_lifecycle_outbox "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            {"a": str(org_a), "b": str(org_b)},
        )
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.memories "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            {"a": str(org_a), "b": str(org_b)},
        )
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.agents "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            {"a": str(org_a), "b": str(org_b)},
        )
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.organizations "
                "WHERE id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            {"a": str(org_a), "b": str(org_b)},
        )


@dataclass(frozen=True)
class SeedIds:
    org_a: UUID
    org_b: UUID
    agent_a: UUID
    agent_b: UUID
    memory_a1: UUID
    memory_a2: UUID
    memory_b: UUID
    memory_malformed: UUID


async def _seed_fixture(
    session_factory: async_sessionmaker[AsyncSession], ids: SeedIds
) -> None:
    async with session_factory() as admin, admin.begin():
        await _seed_org(admin, ids.org_a, "Memory RLS A")
        await _seed_org(admin, ids.org_b, "Memory RLS B")
        await _seed_agent(admin, ids.org_a, ids.agent_a, "Agent A")
        await _seed_agent(admin, ids.org_b, ids.agent_b, "Agent B")
        await _seed_memory(
            admin,
            SeedMemory(ids.org_a, ids.agent_a, ids.memory_a1, "A one", created_at=START),
        )
        await _seed_memory(
            admin,
            SeedMemory(
                ids.org_a,
                ids.agent_a,
                ids.memory_a2,
                "A two",
                status="archived",
                created_at=START + timedelta(minutes=1),
            ),
        )
        await _seed_memory(
            admin,
            SeedMemory(
                ids.org_a,
                ids.agent_a,
                ids.memory_malformed,
                "A malformed metadata",
                created_at=START - timedelta(minutes=1),
                metadata='{"visibility":"public","pinned":"yes","tags":"not-an-array"}',
            ),
        )
        await _seed_memory(
            admin, SeedMemory(ids.org_b, ids.agent_b, ids.memory_b, "B one")
        )


async def _seed_lifecycle_rows(
    session_factory: async_sessionmaker[AsyncSession], ids: SeedIds
) -> None:
    """Seed the lifecycle outbox and revision-ledger rows the history assertions read."""
    async with session_factory() as admin, admin.begin():
        # Org A's memory A1 has three named transitions; org B's memory has a single,
        # distinct event so a cross-tenant leak is visible by event type as well as id.
        for revision, event_type in enumerate(
            ("created", "quarantined", "content_updated"), start=1
        ):
            await _seed_lifecycle_event(
                admin,
                ids.org_a,
                ids.memory_a1,
                LifecycleEvent(revision, event_type, START + timedelta(minutes=revision)),
            )
        await _seed_lifecycle_event(
            admin, ids.org_b, ids.memory_b, LifecycleEvent(1, "forgotten", START)
        )
        # Same memory_id as org A's A1, owned by org B. The lifecycle read must
        # filter on org_id, not memory_id alone, or this row leaks into A1.
        await _seed_lifecycle_event(
            admin,
            ids.org_b,
            ids.memory_a1,
            LifecycleEvent(
                POISON_A1_REVISION, POISON_A1_EVENT_TYPE, POISON_A1_OCCURRED_AT
            ),
        )
        # Memory A2 carries more events than the read's page so truncation is exercised.
        for revision in range(1, 52):
            await _seed_lifecycle_event(
                admin,
                ids.org_a,
                ids.memory_a2,
                LifecycleEvent(
                    revision,
                    _lifecycle_event_type(revision),
                    START + timedelta(minutes=revision),
                ),
            )
        # Same memory_id as org A's A2, owned by org B, and newer than every org A
        # revision: a read that dropped org_id would return it first and push
        # revision 2 off the 50-row page.
        await _seed_lifecycle_event(
            admin,
            ids.org_b,
            ids.memory_a2,
            LifecycleEvent(
                POISON_A2_REVISION, POISON_A2_EVENT_TYPE, POISON_A2_OCCURRED_AT
            ),
        )


async def _assert_projection(session: AsyncSession, ids: SeedIds) -> None:
    listed = await list_operator_memories(
        session,
        ListMemoriesArgs(
            org_id=ids.org_a,
            cursor=None,
            limit=50,
            filters=MemoryListFilters(),
        ),
    )
    assert [item.id for item in listed.data] == [
        ids.memory_a2,
        ids.memory_a1,
        ids.memory_malformed,
    ]
    dumped = listed.data[0].model_dump()
    assert "content" not in dumped
    assert "content_hash" not in dumped
    assert "embedding" not in dumped
    assert "metadata" not in dumped
    assert dumped["tags"] == ["support"]

    malformed = next(item for item in listed.data if item.id == ids.memory_malformed)
    assert malformed.visibility == "agent"
    assert malformed.pinned is False
    assert malformed.tags == []

    detail = await get_operator_memory(session, ids.org_a, ids.memory_a1)
    assert detail.id == ids.memory_a1
    with pytest.raises(ApiError) as err:
        await get_operator_memory(session, ids.org_a, ids.memory_b)
    assert err.value.code == NOT_FOUND


async def _assert_status_filter(session: AsyncSession, ids: SeedIds) -> None:
    archived = await list_operator_memories(
        session,
        ListMemoriesArgs(
            org_id=ids.org_a,
            cursor=None,
            limit=50,
            filters=MemoryListFilters(status="archived"),
        ),
    )
    assert [item.id for item in archived.data] == [ids.memory_a2]


async def _assert_cursor(session: AsyncSession, ids: SeedIds) -> None:
    first = await list_operator_memories(
        session,
        ListMemoriesArgs(
            org_id=ids.org_a,
            cursor=None,
            limit=1,
            filters=MemoryListFilters(),
        ),
    )
    assert first.pagination.has_more is True
    assert first.pagination.next_cursor is not None
    second = await list_operator_memories(
        session,
        ListMemoriesArgs(
            org_id=ids.org_a,
            cursor=first.pagination.next_cursor,
            limit=1,
            filters=MemoryListFilters(),
        ),
    )
    assert [item.id for item in second.data] == [ids.memory_a1]


async def _assert_poison_rows_are_seeded(
    session_factory: async_sessionmaker[AsyncSession], ids: SeedIds
) -> None:
    # Both poison rows exist and are visible to the owner connection, so their
    # absence from org A's reads below is a filter result, not a missing seed.
    async with session_factory() as owner:
        poison_rows = (
            await owner.execute(
                text(
                    "SELECT memory_id, revision, event_type, occurred_at "
                    "FROM ibex_core.memory_revision_ledger "
                    "WHERE org_id = CAST(:org_id AS uuid) "
                    "AND memory_id IN (CAST(:a1 AS uuid), CAST(:a2 AS uuid)) "
                    "ORDER BY revision"
                ),
                {
                    "org_id": str(ids.org_b),
                    "a1": str(ids.memory_a1),
                    "a2": str(ids.memory_a2),
                },
            )
        ).all()
    assert [tuple(row) for row in poison_rows] == [
        (
            ids.memory_a1,
            POISON_A1_REVISION,
            POISON_A1_EVENT_TYPE,
            POISON_A1_OCCURRED_AT,
        ),
        (
            ids.memory_a2,
            POISON_A2_REVISION,
            POISON_A2_EVENT_TYPE,
            POISON_A2_OCCURRED_AT,
        ),
    ]


async def _assert_rls_active(session: AsyncSession, ids: SeedIds) -> None:
    # Prove the session really is the unprivileged role under RLS: if
    # `SET LOCAL ROLE ibex_app` were dropped, or the policy became
    # permissive, every scoped assertion below would still pass.
    current_role = (await session.execute(text("SELECT current_user"))).scalar_one()
    assert current_role == "ibex_app"
    # Deliberately no org predicate: three rows means RLS — not the
    # service's own org_id filter — is hiding org B's revision-99 row.
    rls_visible = (
        await session.execute(
            text(
                "SELECT count(*) FROM ibex_core.memory_revision_ledger "
                "WHERE memory_id = CAST(:memory_id AS uuid)"
            ),
            {"memory_id": str(ids.memory_a1)},
        )
    ).scalar_one()
    assert rls_visible == 3


async def _assert_foreign_memory_is_not_found(session: AsyncSession, ids: SeedIds) -> None:
    with pytest.raises(ApiError) as err:
        await get_operator_memory(session, ids.org_a, ids.memory_b)
    assert err.value.code == NOT_FOUND


def _assert_lifecycle_chronology(detail: OperatorMemoryDetail) -> None:
    # Three transitions, returned oldest-first even though the read pages newest-first.
    # Org B's revision-99 row shares A1's memory_id, so this exact list is the
    # absence assertion: a dropped org_id predicate would add a fourth event.
    assert detail.lifecycle.truncated is False
    assert [
        (event.revision, event.event_type) for event in detail.lifecycle.events
    ] == [
        (1, "created"),
        (2, "quarantined"),
        (3, "content_updated"),
    ]
    assert [event.occurred_at for event in detail.lifecycle.events] == [
        START + timedelta(minutes=revision) for revision in (1, 2, 3)
    ]


def _assert_truncated_page(bounded: OperatorMemoryDetail) -> None:
    # 51 recorded transitions: the page keeps the newest 50 and drops revision 1.
    # Org B's revision-100 row for A2 outranks every org A revision, so it must
    # not consume a slot: the page stays exactly revisions 2..51.
    events = bounded.lifecycle.events
    assert bounded.lifecycle.truncated is True
    assert len(events) == 50
    assert [
        (event.revision, event.event_type, event.occurred_at) for event in events
    ] == [
        (revision, _lifecycle_event_type(revision), START + timedelta(minutes=revision))
        for revision in range(2, 52)
    ]
    # A leaked revision-100 row would sort first and take one of the 50 slots.
    assert POISON_A2_REVISION not in [event.revision for event in events]


async def _assert_lifecycle_ignores_rls(
    session_factory: async_sessionmaker[AsyncSession], ids: SeedIds
) -> None:
    # RLS is defense-in-depth, not the only guard: `_memory_lifecycle` must
    # filter org_id itself. Run the same read on a connection that bypasses
    # RLS (owner/superuser, no `SET ROLE ibex_app`) so the explicit predicate
    # is the only thing that can keep the org B poison row out.
    async with session_factory() as rls_bypassed:
        bypassed = await get_operator_memory(rls_bypassed, ids.org_a, ids.memory_a1)
    _assert_lifecycle_chronology(bypassed)


async def _assert_own_lifecycle_is_isolated(
    session_factory: async_sessionmaker[AsyncSession], ids: SeedIds
) -> None:
    # Org B's own detail shows only its own event; org A's history never appears.
    async with session_with_org(session_factory, str(ids.org_b)) as session:
        own = await get_operator_memory(session, ids.org_b, ids.memory_b)
    assert own.id == ids.memory_b
    assert own.lifecycle.truncated is False
    assert [
        (event.revision, event.event_type) for event in own.lifecycle.events
    ] == [(1, "forgotten")]


async def _supersede(
    session: AsyncSession,
    org_id: UUID,
    older: UUID,
    newer: UUID,
) -> None:
    """Record "`newer` supersedes `older`": the newer memory is the edge source."""
    await session.execute(
        text(
            "INSERT INTO ibex_core.memory_relationships ("
            "org_id, source_memory_id, target_memory_id, relationship_type, confidence"
            ") VALUES (CAST(:org_id AS uuid), CAST(:newer AS uuid), CAST(:older AS uuid), "
            "'supersedes', 0.9)"
        ),
        {"org_id": str(org_id), "older": str(older), "newer": str(newer)},
    )
    await session.execute(
        text(
            "UPDATE ibex_core.memories SET superseded_by = CAST(:newer AS uuid), "
            "status = 'superseded' WHERE id = CAST(:older AS uuid) "
            "AND org_id = CAST(:org_id AS uuid)"
        ),
        {"older": str(older), "newer": str(newer), "org_id": str(org_id)},
    )


@pytest.mark.asyncio
async def test_memory_lineage_is_tenant_scoped_and_resolves_the_tip(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = SeedIds(
        org_a=uuid4(),
        org_b=uuid4(),
        agent_a=uuid4(),
        agent_b=uuid4(),
        memory_a1=uuid4(),
        memory_a2=uuid4(),
        memory_b=uuid4(),
        memory_malformed=uuid4(),
    )
    try:
        await _seed_fixture(session_factory, ids)
        async with session_factory() as admin, admin.begin():
            # A supersedes A1 -> A2, and B supersedes nothing in org A.
            # The newer memory is the `source` of `supersedes`; the older one is the target.
            await _supersede(admin, ids.org_a, ids.memory_a1, ids.memory_a2)

        async with session_with_org(session_factory, str(ids.org_a)) as session:
            detail = await get_operator_memory(session, ids.org_a, ids.memory_a1)

        assert detail.lineage.superseded_by is not None
        assert detail.lineage.superseded_by.id == ids.memory_a2
        assert detail.lineage.superseded_by.tombstoned is False
        assert detail.lineage.tip is not None
        assert detail.lineage.tip.id == ids.memory_a2
        assert [edge.memory_id for edge in detail.lineage.replaced_by] == [ids.memory_a2]
        assert detail.lineage.replaced_by[0].relationship_type == "supersedes"
        # The replacement is the fixture's archived memory; the edge reports its state.
        assert detail.lineage.replaced_by[0].status == "archived"
        assert detail.lineage.replaces == []

        async with session_with_org(session_factory, str(ids.org_b)) as session:
            other = await get_operator_memory(session, ids.org_b, ids.memory_b)
            with pytest.raises(ApiError) as err:
                await get_operator_memory(session, ids.org_b, ids.memory_a1)

        assert other.lineage.replaced_by == []
        # No successor: the memory is its own chain head.
        assert other.lineage.tip is not None
        assert other.lineage.tip.id == ids.memory_b
        assert err.value.code == NOT_FOUND
    finally:
        await _cleanup(session_factory, ids.org_a, ids.org_b)


@pytest.mark.asyncio
async def test_operator_memories_are_tenant_scoped_and_exclude_content(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = SeedIds(
        org_a=uuid4(),
        org_b=uuid4(),
        agent_a=uuid4(),
        agent_b=uuid4(),
        memory_a1=uuid4(),
        memory_a2=uuid4(),
        memory_b=uuid4(),
        memory_malformed=uuid4(),
    )
    try:
        await _seed_fixture(session_factory, ids)
        async with session_with_org(session_factory, str(ids.org_a)) as session:
            await _assert_projection(session, ids)
            await _assert_status_filter(session, ids)
            await _assert_cursor(session, ids)
    finally:
        await _cleanup(session_factory, ids.org_a, ids.org_b)


@pytest.mark.asyncio
async def test_operator_memory_lifecycle_is_tenant_scoped_and_bounded(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    ids = SeedIds(
        org_a=uuid4(),
        org_b=uuid4(),
        agent_a=uuid4(),
        agent_b=uuid4(),
        memory_a1=uuid4(),
        memory_a2=uuid4(),
        memory_b=uuid4(),
        memory_malformed=uuid4(),
    )
    try:
        await _seed_fixture(session_factory, ids)
        await _seed_lifecycle_rows(session_factory, ids)
        await _assert_poison_rows_are_seeded(session_factory, ids)
        async with session_with_org(session_factory, str(ids.org_a)) as session:
            await _assert_rls_active(session, ids)
            detail = await get_operator_memory(session, ids.org_a, ids.memory_a1)
            await _assert_foreign_memory_is_not_found(session, ids)
            bounded = await get_operator_memory(session, ids.org_a, ids.memory_a2)
        _assert_lifecycle_chronology(detail)
        _assert_truncated_page(bounded)
        await _assert_lifecycle_ignores_rls(session_factory, ids)
        await _assert_own_lifecycle_is_isolated(session_factory, ids)
    finally:
        await _cleanup(session_factory, ids.org_a, ids.org_b)
