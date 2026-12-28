"""Integration tests for POST /v1/memories HTTP surface."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from ibex_idempotency import LedgerError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.main import create_app
from app.permissions import MEMORY_WRITE
from tests.envelope_assertions import assert_error_envelope, normalized_error
from tests.integration import lifecycle_erasure_support
from tests.integration.conftest import seed_org_agent_memory
from tests.integration.http_pii_fixtures import (
    HTTP_BROKEN_REDIS_WRITE_CONTENT,
    HTTP_DUPLICATE_PAYLOAD_CONTENT,
    HTTP_IDEMPOTENT_WRITE_CONTENT,
    HTTP_NOVEL_WRITE_CONTENT,
    HTTP_REDIS_CACHE_CONTENT,
    HTTP_SEED_CONTENT,
)
from tests.integration.write_orchestrator_support import (
    EmbedProbe,
    OrchestratorTestDeps,
    QuarantinePii,
    build_orchestrator,
    ensure_pii_ready,
    set_content_hash,
)

pytestmark = pytest.mark.integration

TOKEN = "test-memory-write-token"


def _idempotency_headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}", "X-Idempotency-Key": key}


class _FinalizeFailingLedger:
    """Proxy failing in-transaction finalization while delegating claim/release."""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.finalize_calls = 0

    async def claim(self, **kwargs):
        return await self._inner.claim(**kwargs)  # type: ignore[attr-defined]

    async def release(self, claim):
        return await self._inner.release(claim)  # type: ignore[attr-defined]

    async def finalize_in_transaction(self, session, claim, spec):
        del session, claim, spec
        self.finalize_calls += 1
        raise LedgerError("ledger unavailable")


def _redis_url() -> str | None:
    return os.getenv("IBEX_MEMORY_REDIS_URL") or os.getenv("REDIS_URL")


@pytest.fixture
async def http_context(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    store,
) -> AsyncIterator[tuple[AsyncClient, object, object, object]]:
    probe = EmbedProbe()
    redis_url = _redis_url()
    cfg = settings.model_copy(update={"redis_url": redis_url}) if redis_url else settings
    orch = build_orchestrator(OrchestratorTestDeps(session_factory, cfg, store, embed=probe))
    await ensure_pii_ready(orch)

    org_id, agent_id, _ = await seed_org_agent_memory(
        session_factory, content=HTTP_SEED_CONTENT
    )
    validator = StaticTokenValidator(
        {
            TOKEN: ValidateResult(
                org_id=org_id,
                permissions=MEMORY_WRITE,
                agent_id=agent_id,
            )
        }
    )
    redis_client: Redis | None = None
    try:
        if redis_url:
            from app.write.after_commit import AfterCommitHandler
            from app.write.cache import MemoryCacheWriter

            redis_client = Redis.from_url(redis_url)
            after_commit = AfterCommitHandler(
                cache=MemoryCacheWriter(redis_client, cfg),
                store=store,
            ).__call__
            orch._after_commit = after_commit

        app = create_app(settings=cfg, validator=validator)
        async with app.router.lifespan_context(app):
            app.state.memory.write_orchestrator = orch
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                yield client, org_id, agent_id, probe
    finally:
        if redis_client is not None:
            await redis_client.aclose()


@pytest.mark.asyncio
async def test_create_memory_requires_auth(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/v1/memories",
                json={"agent_id": str(uuid4()), "content": "No auth header"},
            )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_create_memory_happy_path_201(http_context) -> None:
    client, org_id, agent_id, _probe = http_context
    response = await client.post(
        "/v1/memories",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"agent_id": str(agent_id), "content": HTTP_NOVEL_WRITE_CONTENT},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["data"]["org_id"] == str(org_id)
    assert body["data"]["content"] == HTTP_NOVEL_WRITE_CONTENT
    assert body["meta"]["deduplication"]["is_duplicate"] is False


@pytest.mark.asyncio
async def test_create_memory_duplicate_409(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    store,
) -> None:
    from app.dedup.hash import content_hash_sha256

    probe = EmbedProbe()
    orch = build_orchestrator(OrchestratorTestDeps(session_factory, settings, store, embed=probe))
    await ensure_pii_ready(orch)

    content = HTTP_DUPLICATE_PAYLOAD_CONTENT
    digest = content_hash_sha256(content)
    org_id, agent_id, memory_id = await seed_org_agent_memory(
        session_factory, content=content
    )
    await set_content_hash(
        session_factory,
        org_id=org_id,
        memory_id=memory_id,
        content_hash=digest,
    )
    validator = StaticTokenValidator(
        {
            TOKEN: ValidateResult(
                org_id=org_id,
                permissions=MEMORY_WRITE,
                agent_id=agent_id,
            )
        }
    )

    app = create_app(settings=settings, validator=validator)
    async with app.router.lifespan_context(app):
        app.state.memory.write_orchestrator = orch
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/v1/memories",
                headers={"Authorization": f"Bearer {TOKEN}"},
                json={"agent_id": str(agent_id), "content": content},
            )
    assert response.status_code == 409
    from tests.envelope_assertions import assert_error_envelope

    error = assert_error_envelope(response, "DUPLICATE_CONTENT")
    assert error["existing_memory_id"] == str(memory_id)


@pytest.mark.asyncio
async def test_create_memory_redis_cache_populated(http_context) -> None:
    redis_url = _redis_url()
    if not redis_url:
        pytest.skip("REDIS_URL not set")

    client, org_id, agent_id, _probe = http_context
    response = await client.post(
        "/v1/memories",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"agent_id": str(agent_id), "content": HTTP_REDIS_CACHE_CONTENT},
    )
    assert response.status_code == 201, response.text
    memory_id = response.json()["data"]["id"]
    redis = Redis.from_url(redis_url)
    try:
        cached = await redis.get(f"{org_id}:memory:{memory_id}")
        assert cached is not None
    finally:
        await redis.aclose()


@pytest.mark.asyncio
async def test_cache_failure_does_not_fail_write(
    http_context,
    settings: Settings,
    store,
) -> None:
    client, _org_id, agent_id, _probe = http_context
    transport: ASGITransport = client._transport  # type: ignore[assignment]
    app = transport.app
    orch = app.state.memory.write_orchestrator

    class _BrokenRedis:
        async def set(self, *_args, **_kwargs):
            raise OSError("redis down")

        async def zadd(self, *_args, **_kwargs):
            raise OSError("redis down")

        async def expire(self, *_args, **_kwargs):
            raise OSError("redis down")

    from app.write.after_commit import AfterCommitHandler
    from app.write.cache import MemoryCacheWriter

    broken = AfterCommitHandler(
        cache=MemoryCacheWriter(_BrokenRedis(), settings),  # type: ignore[arg-type]
        store=store,
    )
    orch._after_commit = broken.__call__
    response = await client.post(
        "/v1/memories",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={
            "agent_id": str(agent_id),
            "content": HTTP_BROKEN_REDIS_WRITE_CONTENT,
        },
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_nil_agent_uuid_is_the_same_validation_400_with_or_without_key(
    http_context,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, org_id, _agent_id, _probe = http_context
    key = f"nil-agent-{uuid4()}"
    content = f"nil agent sentinel {uuid4()}"
    body = {"agent_id": str(UUID(int=0)), "content": content}
    unkeyed = await client.post(
        "/v1/memories",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json=body,
    )
    keyed = await client.post(
        "/v1/memories",
        headers=_idempotency_headers(key),
        json=body,
    )
    assert unkeyed.status_code == 400, unkeyed.text
    assert keyed.status_code == 400, keyed.text
    assert normalized_error(keyed, "VALIDATION_ERROR") == normalized_error(
        unkeyed, "VALIDATION_ERROR"
    )
    assert "X-Idempotency-Replayed" not in keyed.headers

    memory_rows = await lifecycle_erasure_support.fetch_rows(
        session_factory,
        org_id,
        "SELECT id FROM ibex_core.memories WHERE org_id=:org AND content=:content",
        {"org": org_id, "content": content},
    )
    ledger_rows = await lifecycle_erasure_support.fetch_rows(
        session_factory,
        org_id,
        "SELECT id FROM ibex_core.idempotency_ledger"
        " WHERE organization_id=:org AND dedupe_key=:key",
        {"org": org_id, "key": key},
    )
    assert memory_rows == []
    assert ledger_rows == []


@pytest.mark.asyncio
async def test_idempotency_replay(http_context) -> None:
    # Durability comes from the Postgres ledger; no Redis required.
    client, _org_id, agent_id, _probe = http_context
    key = str(uuid4())
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "X-Idempotency-Key": key,
    }
    body = {
        "agent_id": str(agent_id),
        "content": HTTP_IDEMPOTENT_WRITE_CONTENT,
    }
    first = await client.post("/v1/memories", headers=headers, json=body)
    assert first.status_code == 201
    second = await client.post("/v1/memories", headers=headers, json=body)
    assert second.status_code == 201
    assert second.headers.get("x-idempotency-replayed") == "true"
    assert first.json()["data"]["id"] == second.json()["data"]["id"]

    # Same key with a different body is a conflict, not a silent replay.
    conflict = await client.post(
        "/v1/memories",
        headers=headers,
        json={"agent_id": str(agent_id), "content": f"{HTTP_IDEMPOTENT_WRITE_CONTENT} changed"},
    )
    assert conflict.status_code == 409
    assert_error_envelope(conflict, "IDEMPOTENCY_CONFLICT")


@pytest.mark.asyncio
async def test_keyed_finalize_failure_rolls_back_and_releases(
    http_context,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    client, org_id, agent_id, _probe = http_context
    app = client._transport.app
    orchestrator = app.state.memory.write_orchestrator
    after_commit_calls: list[object] = []

    async def _record_after_commit(outcome) -> None:
        after_commit_calls.append(outcome)

    orchestrator._after_commit = _record_after_commit
    failing = _FinalizeFailingLedger(app.state.memory.idempotency_ledger)
    app.state.memory.idempotency_ledger = failing
    key = str(uuid4())
    content = f"finalize rollback sentinel {uuid4()}"
    response = await client.post(
        "/v1/memories",
        headers=_idempotency_headers(key),
        json={"agent_id": str(agent_id), "content": content},
    )
    assert response.status_code == 503, response.text
    assert_error_envelope(response, "IDEMPOTENCY_UNAVAILABLE")
    assert failing.finalize_calls == 1
    assert after_commit_calls == []

    memory_rows = await lifecycle_erasure_support.fetch_rows(
        session_factory,
        org_id,
        "SELECT id FROM ibex_core.memories WHERE org_id=:org AND content=:content",
        {"org": org_id, "content": content},
    )
    assert memory_rows == []
    ledger_rows = await lifecycle_erasure_support.fetch_rows(
        session_factory,
        org_id,
        "SELECT id FROM ibex_core.idempotency_ledger"
        " WHERE organization_id=:org AND dedupe_key=:key",
        {"org": org_id, "key": key},
    )
    assert ledger_rows == []


@pytest.mark.asyncio
async def test_keyed_replay_after_forget_is_409_erased(http_context) -> None:
    client, _org_id, agent_id, _probe = http_context
    key = str(uuid4())
    body = {
        "agent_id": str(agent_id),
        "content": "erase keyed create sentinel",
    }
    created = await client.post(
        "/v1/memories", headers=_idempotency_headers(key), json=body
    )
    assert created.status_code == 201, created.text
    memory_id = created.json()["data"]["id"]
    revision = created.json()["data"]["lifecycle_revision"]
    forgotten = await client.post(
        f"/v1/memories/{memory_id}/forget",
        headers={"Authorization": f"Bearer {TOKEN}"},
        json={"expected_revision": revision},
    )
    assert forgotten.status_code == 200, forgotten.text
    replay = await client.post(
        "/v1/memories", headers=_idempotency_headers(key), json=body
    )
    assert replay.status_code == 409
    assert_error_envelope(replay, "IDEMPOTENCY_KEY_ERASED")


@pytest.mark.asyncio
async def test_keyed_quarantine_replays_202(
    http_context,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    store,
) -> None:
    client, _org_id, agent_id, probe = http_context
    app = client._transport.app
    orchestrator = build_orchestrator(
        OrchestratorTestDeps(
            session_factory, settings, store, embed=probe, pii=QuarantinePii()
        )
    )
    app.state.memory.write_orchestrator = orchestrator
    key = str(uuid4())
    body = {"agent_id": str(agent_id), "content": f"Contact Jordan {uuid4()}"}
    first = await client.post(
        "/v1/memories", headers=_idempotency_headers(key), json=body
    )
    assert first.status_code == 202, first.text
    second = await client.post(
        "/v1/memories", headers=_idempotency_headers(key), json=body
    )
    assert second.status_code == 202, second.text
    assert second.headers.get("x-idempotency-replayed") == "true"
    assert first.json() == second.json()
