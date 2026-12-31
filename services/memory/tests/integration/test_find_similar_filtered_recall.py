"""Filtered HNSW recall gate: a seeded dense row must stay reachable under a forced index plan."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import pytest
from ibex_async_db import parse_async_database_url
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings
from app.db import create_session_factory
from app.vectorstore.base import SearchHit, SearchRequest
from app.vectorstore.pgvector_store import PgVectorStore
from tests.integration.conftest import seed_org_agent_memory
from tests.integration.find_similar_support import (
    InsertActiveMemoryParams,
    dense_embedding,
    insert_active_memory,
    upsert_embedding,
)

pytestmark = pytest.mark.integration

_PLAN_SETTINGS = {
    "enable_seqscan": "off",
    "enable_bitmapscan": "off",
    "enable_sort": "off",
}
_TARGET_ROWS = 40
_FOREIGN_ROWS = 40
_FOREIGN_SEED_OFFSET = 1_000
_LIMIT = 10


@dataclass(frozen=True, slots=True)
class DenseAgentSpec:
    content: str
    count: int
    seed_offset: int


@dataclass(frozen=True, slots=True)
class SeededDenseAgent:
    org_id: UUID
    agent_id: UUID
    memory_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class _DenseMemorySeed:
    org_id: UUID
    agent_id: UUID
    first_memory_id: UUID
    count: int
    seed_offset: int


async def _seed_dense_agent(
    session_factory: async_sessionmaker[AsyncSession],
    store: PgVectorStore,
    spec: DenseAgentSpec,
) -> SeededDenseAgent:
    org_id, agent_id, first_memory_id = await seed_org_agent_memory(
        session_factory, content=spec.content
    )
    memory_ids = await _seed_dense_memories(
        session_factory,
        store,
        _DenseMemorySeed(
            org_id=org_id,
            agent_id=agent_id,
            first_memory_id=first_memory_id,
            count=spec.count,
            seed_offset=spec.seed_offset,
        ),
    )
    return SeededDenseAgent(
        org_id=org_id,
        agent_id=agent_id,
        memory_ids=tuple(memory_ids),
    )


async def _seed_dense_memories(
    session_factory: async_sessionmaker[AsyncSession],
    store: PgVectorStore,
    seed: _DenseMemorySeed,
) -> list[UUID]:
    memory_ids = [seed.first_memory_id]
    for index in range(1, seed.count):
        memory_ids.append(
            await insert_active_memory(
                session_factory,
                InsertActiveMemoryParams(
                    org_id=seed.org_id,
                    agent_id=seed.agent_id,
                    content=f"dense recall memory {seed.seed_offset + index}",
                ),
            )
        )
    for index, memory_id in enumerate(memory_ids):
        await upsert_embedding(
            store,
            session_factory,
            org_id=seed.org_id,
            memory_id=memory_id,
            embedding=dense_embedding(seed=seed.seed_offset + index),
        )
    return memory_ids


async def _search_with_forced_hnsw(
    *,
    memory_database_url: str,
    settings: Settings,
    request: SearchRequest,
) -> list[SearchHit]:
    target = parse_async_database_url(memory_database_url)
    search_engine = create_async_engine(
        target.url,
        connect_args={**target.connect_args, "server_settings": dict(_PLAN_SETTINGS)},
    )
    try:
        search_store = PgVectorStore(create_session_factory(search_engine), settings)
        return await search_store.search(request)
    finally:
        await search_engine.dispose()


@pytest.mark.asyncio
async def test_filtered_hnsw_recall_returns_seeded_dense_memory_with_index_forced(
    session_factory: async_sessionmaker[AsyncSession],
    store: PgVectorStore,
    memory_database_url: str,
    settings: Settings,
) -> None:
    target = await _seed_dense_agent(
        session_factory,
        store,
        DenseAgentSpec(
            content="filtered hnsw recall target seed",
            count=_TARGET_ROWS,
            seed_offset=0,
        ),
    )
    await _seed_dense_agent(
        session_factory,
        store,
        DenseAgentSpec(
            content="filtered hnsw recall foreign seed",
            count=_FOREIGN_ROWS,
            seed_offset=_FOREIGN_SEED_OFFSET,
        ),
    )

    hits = await _search_with_forced_hnsw(
        memory_database_url=memory_database_url,
        settings=settings,
        request=SearchRequest(
            org_id=target.org_id,
            agent_id=target.agent_id,
            query_embedding=dense_embedding(seed=0),
            limit=_LIMIT,
            min_similarity=0.0,
        ),
    )

    hit_ids = [hit.memory_id for hit in hits]
    assert target.memory_ids[0] in hit_ids
    assert hit_ids[0] == target.memory_ids[0]
    assert set(hit_ids) <= set(target.memory_ids)
