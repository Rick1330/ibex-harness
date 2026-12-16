from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.vectorstore import (
    InMemoryVectorStore,
    SearchHit,
    SearchMode,
    SearchRequest,
    UpsertRequest,
    VectorStore,
)
from app.vectorstore.memory import LifecycleState, _cosine_similarity

_ZERO = [0.0] * 1024
_UNIT = [1.0] + [0.0] * 1023


@pytest.mark.asyncio
async def test_inmemory_round_trip_and_ranking() -> None:
    store: VectorStore = InMemoryVectorStore()
    assert isinstance(store, InMemoryVectorStore)

    org = uuid4()
    agent = uuid4()
    mem_a = uuid4()
    mem_b = uuid4()
    store.bind_agent(mem_a, agent, lifecycle_revision=1)
    store.bind_agent(mem_b, agent, lifecycle_revision=1)

    query = _UNIT
    near = [0.9] + [0.0] * 1023
    far = [0.0] * 1023 + [1.0]

    await store.upsert(
        UpsertRequest(
            memory_id=mem_a,
            org_id=org,
            embedding=near,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    await store.upsert(
        UpsertRequest(
            memory_id=mem_b,
            org_id=org,
            embedding=far,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )

    hits = await store.search(
        SearchRequest(
            org_id=org, agent_id=agent, query_embedding=query, limit=10, min_similarity=0.0
        )
    )
    assert len(hits) == 2
    assert hits[0].memory_id == mem_a
    assert hits[0].similarity > hits[1].similarity
    assert isinstance(hits[0], SearchHit)

    await store.delete(memory_id=mem_a, org_id=org, expected_revision=1)
    hits_after = await store.search(
        SearchRequest(
            org_id=org, agent_id=agent, query_embedding=query, limit=10, min_similarity=0.0
        )
    )
    assert [h.memory_id for h in hits_after] == [mem_b]


@pytest.mark.asyncio
async def test_inmemory_respects_org_and_agent_scope() -> None:
    store = InMemoryVectorStore()
    org_a, org_b = uuid4(), uuid4()
    agent_a, agent_b = uuid4(), uuid4()
    mem = uuid4()
    store.bind_agent(mem, agent_a, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org_a,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )

    assert (
        await store.search(
            SearchRequest(
                org_id=org_b, agent_id=agent_a, query_embedding=_UNIT, limit=5, min_similarity=0.0
            )
        )
        == []
    )
    assert (
        await store.search(
            SearchRequest(
                org_id=org_a, agent_id=agent_b, query_embedding=_UNIT, limit=5, min_similarity=0.0
            )
        )
        == []
    )


@pytest.mark.asyncio
async def test_inmemory_rejects_agent_rebind_after_upsert() -> None:
    store = InMemoryVectorStore()
    mem, org = uuid4(), uuid4()
    agent_a, agent_b = uuid4(), uuid4()
    store.bind_agent(mem, agent_a, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    with pytest.raises(ValueError, match="cannot rebind"):
        store.bind_agent(mem, agent_b, lifecycle_revision=1)


@pytest.mark.asyncio
async def test_inmemory_rejects_cross_org_upsert() -> None:
    store = InMemoryVectorStore()
    org_a, org_b = uuid4(), uuid4()
    agent_a = uuid4()
    mem = uuid4()
    store.bind_agent(mem, agent_a, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org_a,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    request = UpsertRequest(
        memory_id=mem, org_id=org_b, embedding=_UNIT, embedding_model="bge-m3", expected_revision=1
    )
    with pytest.raises(LookupError, match="not found for org"):
        await store.upsert(request)
    foreign = await store.search(
        SearchRequest(
            org_id=org_b, agent_id=agent_a, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    owned = await store.search(
        SearchRequest(
            org_id=org_a, agent_id=agent_a, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    assert foreign == []
    assert len(owned) == 1


@pytest.mark.parametrize(
    ("bind_first", "build", "exc_type", "match"),
    [
        (
            False,
            lambda mem, org: UpsertRequest(
                memory_id=mem,
                org_id=org,
                embedding=_ZERO,
                embedding_model="bge-m3",
                expected_revision=1,
            ),
            KeyError,
            None,
        ),
        (
            True,
            lambda mem, org: UpsertRequest(
                memory_id=mem,
                org_id=org,
                embedding=[0.0] * 8,
                embedding_model="bge-m3",
                expected_revision=1,
            ),
            ValueError,
            "embedding length",
        ),
        (
            True,
            lambda mem, org: UpsertRequest(
                memory_id=mem,
                org_id=org,
                embedding=[0.0] * 512,
                embedding_model="bge-m3",
                embedding_dim=512,
                expected_revision=1,
            ),
            ValueError,
            "1024",
        ),
        (
            True,
            lambda mem, org: UpsertRequest(
                memory_id=mem,
                org_id=org,
                embedding=_ZERO,
                embedding_model="  ",
                expected_revision=1,
            ),
            ValueError,
            "non-empty",
        ),
    ],
    ids=["needs-bind", "short-embedding", "wrong-dim", "blank-model"],
)
@pytest.mark.asyncio
async def test_inmemory_upsert_validation(
    bind_first: bool,
    build: Callable[[UUID, UUID], UpsertRequest],
    exc_type: type[BaseException],
    match: str | None,
) -> None:
    store = InMemoryVectorStore()
    mem, org = uuid4(), uuid4()
    if bind_first:
        store.bind_agent(mem, uuid4(), lifecycle_revision=1)
    request = build(mem, org)
    with pytest.raises(exc_type, match=match):
        await store.upsert(request)


@pytest.mark.asyncio
async def test_search_rejects_invalid_limit_parity() -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    request = SearchRequest(org_id=org, agent_id=agent, query_embedding=_UNIT, limit=0)
    with pytest.raises(ValueError, match="limit must be >= 1"):
        await store.search(request)


@pytest.mark.parametrize(
    ("overrides", "exc_type", "match"),
    [
        pytest.param({"ef_search": 0}, ValueError, None, id="ef-search-too-small"),
        pytest.param({"min_similarity": -0.1}, ValueError, None, id="similarity-below-zero"),
        pytest.param({"min_similarity": 1.1}, ValueError, None, id="similarity-above-one"),
        pytest.param(
            {"iterative_scan": "bogus"}, ValueError, "iterative_scan", id="bad-iterative-scan"
        ),
        pytest.param(
            {"mode": "historical_conflict_candidates"},
            TypeError,
            "mode must be a SearchMode",
            id="non-enum-mode",
        ),
    ],
)
def test_search_request_rejects_invalid_bounds_and_options(
    overrides: dict[str, object], exc_type: type[Exception], match: str | None
) -> None:
    request_args: dict[str, object] = {
        "org_id": uuid4(),
        "agent_id": uuid4(),
        "query_embedding": _UNIT,
        "limit": 5,
    }
    request_args.update(overrides)
    request = SearchRequest(**request_args)  # type: ignore[arg-type]
    with pytest.raises(exc_type, match=match):
        request.validate()


@pytest.mark.parametrize(
    ("overrides", "exc_type", "expected_diagnostic"),
    [
        pytest.param(
            {"mode": "S14-SENTINEL-MODE"},
            TypeError,
            "mode must be a SearchMode",
            id="mode-sentinel",
        ),
        pytest.param(
            {"iterative_scan": "S14-SENTINEL-ITERATIVE-SCAN"},
            ValueError,
            "iterative_scan must be one of",
            id="iterative-scan-sentinel",
        ),
    ],
)
def test_search_request_invalid_option_omits_raw_supplied_value(
    overrides: dict[str, object],
    exc_type: type[Exception],
    expected_diagnostic: str,
) -> None:
    sentinel = next(value for value in overrides.values() if isinstance(value, str))
    assert isinstance(sentinel, str)
    request_args: dict[str, object] = {
        "org_id": uuid4(),
        "agent_id": uuid4(),
        "query_embedding": _UNIT,
        "limit": 5,
    }
    request_args.update(overrides)
    request = SearchRequest(**request_args)  # type: ignore[arg-type]
    with pytest.raises(exc_type) as excinfo:
        request.validate()
    message = str(excinfo.value)
    assert expected_diagnostic in message
    assert sentinel not in message


@pytest.mark.asyncio
async def test_inmemory_upsert_requires_registered_lifecycle_snapshot() -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    store._lifecycle.pop(mem)
    request = UpsertRequest(
        memory_id=mem,
        org_id=org,
        embedding=_UNIT,
        embedding_model="bge-m3",
        expected_revision=1,
    )

    with pytest.raises(LookupError, match="no registered lifecycle snapshot"):
        await store.upsert(request)


@pytest.mark.asyncio
async def test_inmemory_delete_wrong_org_fails_closed() -> None:
    store = InMemoryVectorStore()
    org_a, org_b = uuid4(), uuid4()
    agent = uuid4()
    mem = uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org_a,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    with pytest.raises(LookupError):
        await store.delete(memory_id=mem, org_id=org_b, expected_revision=1)
    hits = await store.search(
        SearchRequest(
            org_id=org_a, agent_id=agent, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    assert len(hits) == 1


@pytest.mark.asyncio
async def test_inmemory_delete_rejects_stale_or_tombstoned_lifecycle() -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    store.set_lifecycle(
        mem,
        LifecycleState(
            status="deleted",
            deleted_at=datetime.now(tz=UTC),
            lifecycle_revision=2,
            tombstoned=True,
        ),
    )

    with pytest.raises(LookupError):
        await store.delete(memory_id=mem, org_id=org, expected_revision=1)
    with pytest.raises(LookupError):
        await store.delete(memory_id=mem, org_id=org, expected_revision=2)
    assert mem in store._rows
    assert (
        await store.search(
            SearchRequest(
                org_id=org,
                agent_id=agent,
                query_embedding=_UNIT,
                limit=5,
                min_similarity=0.0,
            )
        )
        == []
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("validity", ["future", "expired"])
async def test_inmemory_historical_mode_includes_out_of_window_active_rows(
    validity: str,
) -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    now = datetime.now(tz=UTC)
    if validity == "future":
        store.set_lifecycle(
            mem,
            LifecycleState(
                valid_from=now + timedelta(days=1), lifecycle_revision=1
            ),
        )
    else:
        store.set_lifecycle(
            mem,
            LifecycleState(
                valid_until=now - timedelta(days=1), lifecycle_revision=1
            ),
        )
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )

    user_hits = await store.search(
        SearchRequest(
            org_id=org, agent_id=agent, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    historical_hits = await store.search(
        SearchRequest(
            org_id=org,
            agent_id=agent,
            query_embedding=_UNIT,
            limit=5,
            min_similarity=0.0,
            mode=SearchMode.HISTORICAL_CONFLICT_CANDIDATES,
        )
    )
    assert user_hits == []
    assert [hit.memory_id for hit in historical_hits] == [mem]


def test_upsert_request_rejects_non_positive_revision() -> None:
    request = UpsertRequest(
        memory_id=uuid4(),
        org_id=uuid4(),
        embedding=_ZERO,
        embedding_model="bge-m3",
        expected_revision=0,
    )
    with pytest.raises(ValueError, match="expected_revision must be positive"):
        request.validate()


def test_bind_agent_rejects_non_positive_revision() -> None:
    store = InMemoryVectorStore()
    with pytest.raises(ValueError, match="lifecycle_revision must be positive"):
        store.bind_agent(uuid4(), uuid4(), lifecycle_revision=0)


def test_set_lifecycle_rejects_non_positive_revision() -> None:
    store = InMemoryVectorStore()
    with pytest.raises(ValueError, match="lifecycle_revision must be positive"):
        store.set_lifecycle(uuid4(), LifecycleState(lifecycle_revision=0))


@pytest.mark.asyncio
async def test_inmemory_upsert_rejects_stale_revision() -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=2)
    request = UpsertRequest(
        memory_id=mem,
        org_id=org,
        embedding=_UNIT,
        embedding_model="bge-m3",
        expected_revision=1,
    )
    with pytest.raises(LookupError, match="revision is stale"):
        await store.upsert(request)


@pytest.mark.asyncio
async def test_inmemory_search_skips_expired_rows() -> None:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    store.set_lifecycle(
        mem,
        LifecycleState(
            expires_at=datetime.now(tz=UTC) - timedelta(days=1),
            lifecycle_revision=1,
        ),
    )
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    hits = await store.search(
        SearchRequest(
            org_id=org, agent_id=agent, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    assert hits == []


@pytest.mark.asyncio
async def test_inmemory_delete_rejects_non_positive_revision() -> None:
    store = InMemoryVectorStore()
    with pytest.raises(ValueError, match="expected_revision must be positive"):
        await store.delete(memory_id=uuid4(), org_id=uuid4(), expected_revision=0)


def test_cosine_similarity_dimension_mismatch() -> None:
    with pytest.raises(ValueError, match="dimensions must match"):
        _cosine_similarity([1.0], [1.0, 2.0])


def test_cosine_similarity_zero_norm_returns_zero() -> None:
    assert _cosine_similarity(_ZERO, _UNIT) == 0.0


@pytest.mark.asyncio
async def test_search_model_fence_matches_the_sql_store_contract() -> None:
    """The in-memory double must honour SearchRequest.embedding_model like SEARCH_SQL."""
    store = InMemoryVectorStore()
    org, agent = uuid4(), uuid4()
    mem_old, mem_new = uuid4(), uuid4()
    for memory_id in (mem_old, mem_new):
        store.bind_agent(memory_id, agent, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem_old,
            org_id=org,
            embedding=_UNIT,
            embedding_model="previous-generation",
            expected_revision=1,
        )
    )
    await store.upsert(
        UpsertRequest(
            memory_id=mem_new,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )

    async def ids(embedding_model: str | None) -> set[UUID]:
        hits = await store.search(
            SearchRequest(
                org_id=org,
                agent_id=agent,
                query_embedding=_UNIT,
                limit=10,
                min_similarity=0.0,
                embedding_model=embedding_model,
            )
        )
        return {hit.memory_id for hit in hits}

    assert await ids(None) == {mem_old, mem_new}
    assert await ids("bge-m3") == {mem_new}
    assert await ids("absent-generation") == set()


async def _seeded_store() -> tuple[InMemoryVectorStore, UUID, UUID, UUID]:
    store = InMemoryVectorStore()
    org, agent, mem = uuid4(), uuid4(), uuid4()
    store.bind_agent(mem, agent, lifecycle_revision=1)
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=_UNIT,
            embedding_model="bge-m3",
            expected_revision=1,
        )
    )
    return store, org, agent, mem


async def _assert_delete_rejected(
    store: InMemoryVectorStore, *, org: UUID, mem: UUID
) -> None:
    with pytest.raises(LookupError):
        await store.delete(memory_id=mem, org_id=org, expected_revision=1)
    assert mem in store._rows


@pytest.mark.asyncio
async def test_inmemory_repeat_upsert_same_org_succeeds() -> None:
    store, org, agent, mem = await _seeded_store()
    await store.upsert(
        UpsertRequest(
            memory_id=mem,
            org_id=org,
            embedding=[0.5] + [0.0] * 1023,
            embedding_model="bge-m3-next",
            expected_revision=1,
        )
    )
    hits = await store.search(
        SearchRequest(
            org_id=org, agent_id=agent, query_embedding=_UNIT, limit=5, min_similarity=0.0
        )
    )
    assert [hit.memory_id for hit in hits] == [mem]
    assert store._rows[mem].embedding_model == "bge-m3-next"


@pytest.mark.asyncio
async def test_inmemory_delete_unknown_memory_fails_closed() -> None:
    store = InMemoryVectorStore()
    mem, org = uuid4(), uuid4()
    with pytest.raises(LookupError):
        await store.delete(memory_id=mem, org_id=org, expected_revision=1)
    assert store._rows == {}


@pytest.mark.asyncio
async def test_inmemory_delete_rejects_inconsistent_lifecycle_revision() -> None:
    store, org, _, mem = await _seeded_store()
    store._lifecycle[mem] = ("active", None, None, None, 2, False, None)
    await _assert_delete_rejected(store, org=org, mem=mem)


@pytest.mark.asyncio
async def test_inmemory_delete_rejects_deleted_at_without_tombstone() -> None:
    store, org, _, mem = await _seeded_store()
    store.set_lifecycle(
        mem,
        LifecycleState(
            status="active",
            deleted_at=datetime.now(tz=UTC),
            lifecycle_revision=1,
            tombstoned=False,
        ),
    )
    await _assert_delete_rejected(store, org=org, mem=mem)
