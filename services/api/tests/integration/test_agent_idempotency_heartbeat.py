"""Integration: claim-lease heartbeat fence on the real PostgreSQL ledger.

Runs the management API on the ``ibex_runtime`` capability login and drives
``PostgresIdempotencyLedger.heartbeat`` against the real
``ibex_core.idempotency_ledger`` table, using the owner DSN only to age
fixture rows and assert their persisted state.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from uuid import uuid4

import pytest
from ibex_idempotency import (
    KIND_OWNED,
    ClaimPrincipal,
    ClaimRequest,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import create_engine, create_session_factory
from tests.integration.conftest import require_dsn
from tests.integration.test_agent_idempotency import (
    _client,
    _fetch,
    _insert_agent,
    _request_hash,
    _sa,
    _tenants,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(Settings(database_url=require_dsn()))
    session_factory = create_session_factory(engine)
    try:
        yield session_factory
    finally:
        await engine.dispose()


async def _ledger_lease_row(
    factory: async_sessionmaker[AsyncSession], key: str
) -> dict:
    rows = await _fetch(
        factory,
        "SELECT state, version, lease_expires_at, updated_at "
        "FROM ibex_core.idempotency_ledger WHERE dedupe_key = :key",
        {"key": key},
    )
    assert len(rows) == 1
    return rows[0]


@pytest.mark.asyncio
async def test_heartbeat_revives_lease_without_changing_state_or_version(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "hb-revive") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Heartbeat")
        key = f"hb-revive-{uuid4().hex}"
        request_hash = _request_hash(
            "PATCH", "/v1/agents/{agent_id}", {"name": "Heartbeat"}
        )
        with _client(org.org_id, str(org.user_id)) as client:
            ledger = client.app.state.api.idempotency_ledger
            assert ledger is not None
            outcome = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org.org_id, agent_id=agent),
                    key=key,
                    request_hash=request_hash,
                )
            )
            assert outcome.kind == KIND_OWNED
            assert outcome.claim is not None
            claim = outcome.claim
            # The lease is expired but still unreclaimed: the owner's heartbeat
            # revives it rather than waiting for a reclaim.
            await _sa(
                factory,
                "UPDATE ibex_core.idempotency_ledger "
                "SET lease_expires_at = NOW() - interval '1 hour', "
                "    updated_at = NOW() - interval '1 hour' "
                "WHERE dedupe_key = :key",
                {"key": key},
            )
            before = await _ledger_lease_row(factory, key)

            assert await ledger.heartbeat(claim) is True

            after = await _ledger_lease_row(factory, key)
            assert after["state"] == "claimed"
            assert after["version"] == before["version"] == 1
            assert after["lease_expires_at"] > before["lease_expires_at"]
            assert after["updated_at"] > before["updated_at"]


@pytest.mark.asyncio
async def test_heartbeat_fences_wrong_identity_fields(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "hb-a", "hb-b") as (org_a, org_b):
        agent = await _insert_agent(factory, org_a.org_id, "HeartbeatFence")
        request_hash = _request_hash(
            "PATCH", "/v1/agents/{agent_id}", {"name": "Fence"}
        )
        key = f"hb-wrong-{uuid4().hex}"
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            ledger = client.app.state.api.idempotency_ledger
            assert ledger is not None
            owned = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org_a.org_id, agent_id=agent),
                    key=key,
                    request_hash=request_hash,
                )
            )
            assert owned.kind == KIND_OWNED
            assert owned.claim is not None
            claim = owned.claim

            assert await ledger.heartbeat(replace(claim, org_id=org_b.org_id)) is False
            assert await ledger.heartbeat(replace(claim, agent_id=uuid4())) is False
            assert await ledger.heartbeat(replace(claim, key=f"{key}-other")) is False
            assert await ledger.heartbeat(replace(claim, request_hash="b" * 64)) is False
            assert await ledger.heartbeat(claim) is True


@pytest.mark.asyncio
async def test_heartbeat_fences_finalize_release_and_reclaim(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "hb-a", "hb-b") as (org_a, _org_b):
        agent = await _insert_agent(factory, org_a.org_id, "HeartbeatFence")
        request_hash = _request_hash(
            "PATCH", "/v1/agents/{agent_id}", {"name": "Fence"}
        )
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            ledger = client.app.state.api.idempotency_ledger
            assert ledger is not None

            # Finalize bumps version/state, so the same token no longer matches.
            owned = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org_a.org_id, agent_id=agent),
                    key=f"hb-fin-{uuid4().hex}",
                    request_hash=request_hash,
                )
            )
            assert owned.kind == KIND_OWNED
            assert owned.claim is not None
            await ledger.finalize(owned.claim, status=200, response=b"{}")
            assert await ledger.heartbeat(owned.claim) is False

            # Released rows are gone.
            released = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org_a.org_id, agent_id=agent),
                    key=f"hb-release-{uuid4().hex}",
                    request_hash=request_hash,
                )
            )
            assert released.kind == KIND_OWNED
            assert released.claim is not None
            await ledger.release(released.claim)
            assert await ledger.heartbeat(released.claim) is False

            # A reclaim bumps version: stale owner misses, new owner matches.
            reclaim_key = f"hb-reclaim-{uuid4().hex}"
            original = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org_a.org_id, agent_id=agent),
                    key=reclaim_key,
                    request_hash=request_hash,
                )
            )
            assert original.kind == KIND_OWNED
            assert original.claim is not None
            await _sa(
                factory,
                "UPDATE ibex_core.idempotency_ledger "
                "SET lease_expires_at = NOW() - interval '1 hour' "
                "WHERE dedupe_key = :key",
                {"key": reclaim_key},
            )
            reclaimed = await ledger.claim(
                ClaimRequest(
                    principal=ClaimPrincipal(org_id=org_a.org_id, agent_id=agent),
                    key=reclaim_key,
                    request_hash=request_hash,
                )
            )
            assert reclaimed.kind == KIND_OWNED
            assert reclaimed.claim is not None
            assert reclaimed.claim.version == original.claim.version + 1
            assert await ledger.heartbeat(original.claim) is False
            assert await ledger.heartbeat(reclaimed.claim) is True
