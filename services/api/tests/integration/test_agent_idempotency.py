"""Integration: durable request idempotency for agent mutations (live Postgres).

Every test runs the API under test on the ``ibex_runtime`` capability login and
uses the owner DSN only for seeding and assertions. The ledger is the real
``ibex_core.idempotency_ledger`` table, so the replay/conflict/lease semantics
are exercised end to end rather than through a double.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from authclient.permissions import ADMIN, OPERATOR_METADATA_READ
from authclient.revoke import NoopTokenRevoker
from fastapi.testclient import TestClient
from ibex_idempotency import (
    IDEMPOTENCY_CONTRACT,
    LedgerError,
    fingerprint_request,
    service_org_session,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.db import create_engine, create_session_factory
from app.main import ApiRuntimeOverrides, create_app
from app.revocation_publish import RecordingOrgSuspendPublisher
from app.schemas.agents import AgentPatch
from app.services.agents import agent_target_exists
from tests.integration.conftest import capability_runtime_dsn, require_dsn

pytestmark = pytest.mark.integration
_AUTH = {"Authorization": "Bearer tok"}
_KEY_HEADER = "Idempotency-Key"
_FOREIGN_OPS = ("patch", "delete", "activate", "pause", "archive")


# --------------------------------------------------------------------------
# Seeding and assertions on the owner DSN
# --------------------------------------------------------------------------


async def _sa(factory: async_sessionmaker[AsyncSession], sql: str, params: dict) -> None:
    async with factory() as session, session.begin():
        await session.execute(text(sql), params)


async def _fetch(
    factory: async_sessionmaker[AsyncSession], sql: str, params: dict
) -> list[dict]:
    async with factory() as session:
        result = await session.execute(text(sql), params)
        return [dict(row) for row in result.mappings().all()]


async def _scalar(
    factory: async_sessionmaker[AsyncSession], sql: str, params: dict
) -> object:
    async with factory() as session:
        result = await session.execute(text(sql), params)
        return result.scalar()


@dataclass(frozen=True)
class _Tenant:
    org_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class _ClaimSeed:
    org_id: UUID
    agent_id: UUID
    key: str
    request_hash: str
    lease: timedelta


@dataclass(frozen=True)
class _MutationOpts:
    key: str | None = None
    body: dict | None = None


@dataclass(frozen=True)
class _SeededPatch:
    agent_id: UUID
    key: str
    name: str
    lease: timedelta


async def _insert_org_owner(factory: async_sessionmaker[AsyncSession], name: str) -> _Tenant:
    org_id, user_id = uuid4(), uuid4()
    await _sa(
        factory,
        "INSERT INTO ibex_core.organizations (id, name, slug) VALUES "
        "(CAST(:id AS uuid), :name, :slug)",
        {"id": str(org_id), "name": name, "slug": f"{name}-{org_id.hex[:8]}"},
    )
    await _sa(
        factory,
        "INSERT INTO ibex_core.users (id, org_id, email, name, role, status) VALUES "
        "(CAST(:id AS uuid), CAST(:org AS uuid), :email, :name, 'owner', 'active')",
        {
            "id": str(user_id),
            "org": str(org_id),
            "email": f"{name}-{org_id.hex[:8]}@example.test",
            "name": f"Owner {name}",
        },
    )
    return _Tenant(org_id=org_id, user_id=user_id)


async def _insert_agent(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, name: str
) -> UUID:
    agent_id = uuid4()
    await _sa(
        factory,
        "INSERT INTO ibex_core.agents (id, org_id, name, slug) VALUES "
        "(CAST(:id AS uuid), CAST(:org AS uuid), :name, :slug)",
        {
            "id": str(agent_id),
            "org": str(org_id),
            "name": name,
            "slug": f"{name.lower()}-{agent_id.hex[:8]}",
        },
    )
    return agent_id


async def _set_agent_name(
    factory: async_sessionmaker[AsyncSession], agent_id: UUID, name: str
) -> None:
    await _sa(
        factory,
        "UPDATE ibex_core.agents SET name = :name WHERE id = CAST(:id AS uuid)",
        {"id": str(agent_id), "name": name},
    )


async def _agent_name(factory: async_sessionmaker[AsyncSession], agent_id: UUID) -> str:
    return str(
        await _scalar(
            factory,
            "SELECT name FROM ibex_core.agents WHERE id = CAST(:id AS uuid)",
            {"id": str(agent_id)},
        )
    )


async def _ledger_rows(
    factory: async_sessionmaker[AsyncSession], key: str
) -> list[dict]:
    return await _fetch(
        factory,
        "SELECT organization_id, agent_id, state, status_code, response_payload, version "
        "FROM ibex_core.idempotency_ledger WHERE dedupe_key = :key",
        {"key": key},
    )


_LEDGER_COUNT_SQL = """
    SELECT count(*)
    FROM ibex_core.idempotency_ledger
    WHERE (CAST(:keys AS text[]) IS NULL OR dedupe_key = ANY(CAST(:keys AS text[])))
      AND (CAST(:org AS uuid) IS NULL OR organization_id = CAST(:org AS uuid))
      AND (CAST(:agent AS uuid) IS NULL OR agent_id = CAST(:agent AS uuid))
"""


async def _ledger_count(
    factory: async_sessionmaker[AsyncSession],
    *,
    keys: Iterable[str] = (),
    org_id: UUID | None = None,
    agent_id: UUID | None = None,
) -> int:
    count = await _scalar(
        factory,
        _LEDGER_COUNT_SQL,
        {
            "keys": list(keys) or None,
            "org": str(org_id) if org_id is not None else None,
            "agent": str(agent_id) if agent_id is not None else None,
        },
    )
    return int(count)


async def _seed_claim(
    factory: async_sessionmaker[AsyncSession], seed: _ClaimSeed
) -> None:
    """Insert a live (or expired) foreign claim exactly as an in-flight request would."""
    await _sa(
        factory,
        """
        INSERT INTO ibex_core.idempotency_ledger
          (organization_id, agent_id, dedupe_key, request_hash, state,
           lease_expires_at, version)
        VALUES
          (CAST(:org AS uuid), CAST(:agent AS uuid), :key, :hash, 'claimed',
           NOW() + CAST(:lease AS interval), 1)
        """,
        {
            "org": str(seed.org_id),
            "agent": str(seed.agent_id),
            "key": seed.key,
            "hash": seed.request_hash,
            "lease": seed.lease,
        },
    )


async def _insert_agent_token(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, agent_id: UUID
) -> UUID:
    token_id = uuid4()
    await _sa(
        factory,
        """
        INSERT INTO ibex_core.tokens
          (id, org_id, agent_id, type, hash, prefix, name, permissions)
        VALUES
          (CAST(:id AS uuid), CAST(:org AS uuid), CAST(:agent AS uuid),
           'service_token', :hash, :prefix, :name, 0)
        """,
        {
            "id": str(token_id),
            "org": str(org_id),
            "agent": str(agent_id),
            "hash": f"hash-{token_id.hex}",
            "prefix": f"ibex_{token_id.hex[:12]}",
            "name": "agent token",
        },
    )
    return token_id


async def _agent_deleted(factory: async_sessionmaker[AsyncSession], agent_id: UUID) -> bool:
    deleted = await _scalar(
        factory,
        "SELECT deleted_at IS NOT NULL FROM ibex_core.agents "
        "WHERE id = CAST(:id AS uuid)",
        {"id": str(agent_id)},
    )
    return bool(deleted)


async def _token_revoked(factory: async_sessionmaker[AsyncSession], token_id: UUID) -> bool:
    revoked = await _scalar(
        factory,
        "SELECT is_revoked FROM ibex_core.tokens WHERE id = CAST(:id AS uuid)",
        {"id": str(token_id)},
    )
    return bool(revoked)


def _fail_finalize_once(client: TestClient) -> None:
    """Wrap the real ledger so the first finalize raises ``LedgerError``."""
    ledger = client.app.state.api.idempotency_ledger
    original = ledger.finalize_in_transaction
    state = {"remaining": 1}

    async def _finalize(session, claim, *, status, response):
        if state["remaining"] > 0:
            state["remaining"] -= 1
            raise LedgerError("injected finalize failure")
        await original(session, claim, status=status, response=response)

    ledger.finalize_in_transaction = _finalize


async def _cleanup_orgs(factory: async_sessionmaker[AsyncSession], *org_ids: UUID) -> None:
    for org_id in org_ids:
        for statement in (
            "DELETE FROM ibex_core.idempotency_ledger WHERE organization_id = CAST(:id AS uuid)",
            "DELETE FROM ibex_core.agents WHERE org_id = CAST(:id AS uuid)",
            "DELETE FROM ibex_core.users WHERE org_id = CAST(:id AS uuid)",
            "DELETE FROM ibex_core.organizations WHERE id = CAST(:id AS uuid)",
        ):
            await _sa(factory, statement, {"id": str(org_id)})


@asynccontextmanager
async def _tenants(
    factory: async_sessionmaker[AsyncSession], *names: str
) -> AsyncIterator[list[_Tenant]]:
    seeded = [await _insert_org_owner(factory, name) for name in names]
    try:
        yield seeded
    finally:
        await _cleanup_orgs(factory, *[tenant.org_id for tenant in seeded])


# --------------------------------------------------------------------------
# The app under test
# --------------------------------------------------------------------------


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(Settings(database_url=require_dsn()))
    session_factory = create_session_factory(engine)
    try:
        yield session_factory
    finally:
        await engine.dispose()


def _client(org_id: UUID, user_id: str) -> TestClient:
    settings = Settings(
        # The app under test boots on the capability login; the fixture's
        # factory keeps the owner DSN for seeding and assertions.
        database_url=capability_runtime_dsn(),
        environment="development",
        operator_feature_enabled=True,
    )
    validator = StaticTokenValidator(
        {
            "tok": ValidateResult(
                org_id=org_id,
                permissions=ADMIN | OPERATOR_METADATA_READ,
                user_id=user_id,
            )
        }
    )
    app = create_app(
        settings=settings,
        validator=validator,
        runtime=ApiRuntimeOverrides(
            token_revoker=NoopTokenRevoker(),
            org_suspend_publisher=RecordingOrgSuspendPublisher(),
        ),
    )
    return TestClient(app)


def _request_hash(method: str, path: str, body: dict | None = None) -> str:
    """The exact fingerprint the API computes for a request."""
    payload = (
        AgentPatch.model_validate(body).model_dump(mode="json", exclude_unset=True)
        if body is not None
        else {}
    )
    return fingerprint_request(
        contract=IDEMPOTENCY_CONTRACT,
        method=method,
        path=path,
        payload=payload,
    )


def _mutate(
    client: TestClient,
    op: str,
    agent_id: UUID,
    opts: _MutationOpts | None = None,
):
    options = opts or _MutationOpts()
    headers = dict(_AUTH)
    if options.key is not None:
        headers[_KEY_HEADER] = options.key
    path = f"/v1/agents/{agent_id}"
    if op == "patch":
        return client.patch(
            path, headers=headers, json=options.body or {"name": "Patched"}
        )
    if op == "delete":
        return client.delete(path, headers=headers)
    return client.post(f"{path}/{op}", headers=headers)


async def _send_seeded_patch(
    factory: async_sessionmaker[AsyncSession],
    org: _Tenant,
    case: _SeededPatch,
):
    await _seed_claim(
        factory,
        _ClaimSeed(
            org_id=org.org_id,
            agent_id=case.agent_id,
            key=case.key,
            request_hash=_request_hash(
                "PATCH", "/v1/agents/{agent_id}", {"name": case.name}
            ),
            lease=case.lease,
        ),
    )
    with _client(org.org_id, str(org.user_id)) as client:
        return _mutate(
            client,
            "patch",
            case.agent_id,
            _MutationOpts(key=case.key, body={"name": case.name}),
        )


def _only_row(rows: list[dict]) -> dict:
    assert len(rows) == 1
    return rows[0]


async def _assert_finalized(
    factory: async_sessionmaker[AsyncSession], key: str, *, status_code: int
) -> None:
    row = _only_row(await _ledger_rows(factory, key))
    assert row["state"] == "finalized"
    assert row["status_code"] == status_code


def _failed_mutation(
    client: TestClient, op: str, agent_id: UUID, opts: _MutationOpts
) -> None:
    _fail_finalize_once(client)
    failed = _mutate(client, op, agent_id, opts)
    assert failed.status_code == 503, failed.text
    assert failed.json()["error"]["code"] == "SERVICE_DEGRADED"


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cross_tenant_target_with_key_is_404_and_writes_no_ledger_row(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "xt-a", "xt-b") as (org_a, org_b):
        local_agent = await _insert_agent(factory, org_a.org_id, "Local")
        foreign_agent = await _insert_agent(factory, org_b.org_id, "Foreign")
        keys = [f"xt-{op}-{uuid4().hex}" for op in _FOREIGN_OPS]
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            for op, key in zip(_FOREIGN_OPS, keys, strict=True):
                response = _mutate(client, op, foreign_agent, _MutationOpts(key=key))
                assert response.status_code == 404, (op, response.text)
                assert response.json()["error"]["code"] == "NOT_FOUND"
            # Positive control: the same caller can still mutate its own agent.
            local = _mutate(
                client, "patch", local_agent, _MutationOpts(key=f"xt-local-{uuid4().hex}")
            )
            assert local.status_code == 200, local.text

        assert await _ledger_count(factory, keys=keys) == 0
        # The mixed (caller org, foreign agent) pair never reaches the ledger.
        assert (
            await _ledger_count(factory, org_id=org_a.org_id, agent_id=foreign_agent)
            == 0
        )
        assert await _agent_name(factory, foreign_agent) == "Foreign"


@pytest.mark.asyncio
async def test_soft_deleted_foreign_agent_is_still_404_and_never_claimed(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """The DELETE replay fallback resolves soft-deleted rows, but only in-org.

    A soft-deleted agent in another org exists for the FK on agent id alone, so
    this pins that the fallback's org predicate, not mere existence, is what
    admits a claim.
    """
    async with _tenants(factory, "sd-a", "sd-b") as (org_a, org_b):
        foreign_agent = await _insert_agent(factory, org_b.org_id, "Gone")
        await _sa(
            factory,
            "UPDATE ibex_core.agents SET deleted_at = NOW() WHERE id = CAST(:id AS uuid)",
            {"id": str(foreign_agent)},
        )
        keys = [f"sd-{op}-{uuid4().hex}" for op in _FOREIGN_OPS]
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            for op, key in zip(_FOREIGN_OPS, keys, strict=True):
                response = _mutate(client, op, foreign_agent, _MutationOpts(key=key))
                assert response.status_code == 404, (op, response.text)
                assert response.json()["error"]["code"] == "NOT_FOUND"

        assert await _ledger_count(factory, keys=keys) == 0
        assert (
            await _ledger_count(factory, org_id=org_a.org_id, agent_id=foreign_agent)
            == 0
        )


@pytest.mark.asyncio
async def test_the_idempotency_ledger_uses_a_dedicated_pool(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """A request holds one pooled connection; claims must not wait on it."""
    async with _tenants(factory, "pool") as (org,):
        with _client(org.org_id, str(org.user_id)) as client:
            state = client.app.state.api
            assert state.idempotency_ledger is not None
            assert state.idempotency_ledger_engine is not None
            assert state.idempotency_ledger_engine is not state.engine


@pytest.mark.asyncio
async def test_agent_target_exists_is_org_scoped_and_includes_soft_deleted(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """The pre-claim lookup pins the explicit org predicate, not just existence.

    The session is the owner (RLS-bypassing), so only the SQL predicate can
    answer False for another tenant's agent.
    """
    async with _tenants(factory, "target-a", "target-b") as (org_a, org_b):
        local = await _insert_agent(factory, org_a.org_id, "Local")
        foreign = await _insert_agent(factory, org_b.org_id, "Foreign")
        await _sa(
            factory,
            "UPDATE ibex_core.agents SET deleted_at = NOW() WHERE id = CAST(:id AS uuid)",
            {"id": str(local)},
        )
        async with factory() as session, session.begin():
            assert await agent_target_exists(session, org_a.org_id, local) is True
            assert await agent_target_exists(session, org_a.org_id, foreign) is False


@pytest.mark.asyncio
async def test_same_key_same_body_replays_without_a_second_mutation(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "replay") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Replay")
        key = f"replay-{uuid4().hex}"
        body = {"name": "First"}
        with _client(org.org_id, str(org.user_id)) as client:
            first = _mutate(client, "patch", agent, _MutationOpts(key=key, body=body))
            assert first.status_code == 200, first.text
            assert first.json()["name"] == "First"
            assert "x-idempotency-replayed" not in first.headers

            # A second, different write would be visible if the handler re-ran.
            await _set_agent_name(factory, agent, "Second")
            second = _mutate(client, "patch", agent, _MutationOpts(key=key, body=body))

        assert second.status_code == 200, second.text
        assert second.headers["x-idempotency-replayed"] == "true"
        assert second.json() == first.json()
        assert await _agent_name(factory, agent) == "Second"
        rows = await _ledger_rows(factory, key)
        assert len(rows) == 1
        assert rows[0]["state"] == "finalized"
        assert rows[0]["status_code"] == 200


@pytest.mark.asyncio
async def test_same_key_with_a_different_request_is_409_key_reuse(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "conflict") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Conflict")
        key = f"conflict-{uuid4().hex}"
        with _client(org.org_id, str(org.user_id)) as client:
            first = _mutate(client, "patch", agent, _MutationOpts(key=key, body={"name": "A"}))
            assert first.status_code == 200, first.text
            different_body = _mutate(
                client, "patch", agent, _MutationOpts(key=key, body={"name": "B"})
            )
            different_op = _mutate(client, "activate", agent, _MutationOpts(key=key))

        assert different_body.status_code == 409
        assert different_body.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
        assert different_op.status_code == 409
        assert different_op.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSE"
        assert await _agent_name(factory, agent) == "A"


@pytest.mark.asyncio
async def test_live_claim_is_409_in_progress_and_does_not_mutate(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "live") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Live")
        key = f"live-{uuid4().hex}"
        response = await _send_seeded_patch(
            factory,
            org,
            _SeededPatch(
                agent_id=agent,
                key=key,
                name="Blocked",
                lease=timedelta(seconds=120),
            ),
        )

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IDEMPOTENCY_IN_PROGRESS"
        assert int(response.headers["retry-after"]) >= 1
        assert await _agent_name(factory, agent) == "Live"
        row = _only_row(await _ledger_rows(factory, key))
        assert row["state"] == "claimed"


@pytest.mark.asyncio
async def test_expired_claim_lease_is_reclaimed_and_executed(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "expired") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Expired")
        key = f"expired-{uuid4().hex}"
        response = await _send_seeded_patch(
            factory,
            org,
            _SeededPatch(
                agent_id=agent,
                key=key,
                name="Reclaimed",
                lease=timedelta(seconds=-60),
            ),
        )

        assert response.status_code == 200, response.text
        assert response.json()["name"] == "Reclaimed"
        assert await _agent_name(factory, agent) == "Reclaimed"
        row = _only_row(await _ledger_rows(factory, key))
        assert row["state"] == "finalized"
        assert row["status_code"] == 200
        assert int(row["version"]) == 3  # reclaim (+1) then finalize (+1)


@pytest.mark.asyncio
async def test_delete_replay_is_204_with_an_empty_body(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "delete") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Delete")
        key = f"delete-{uuid4().hex}"
        with _client(org.org_id, str(org.user_id)) as client:
            first = _mutate(client, "delete", agent, _MutationOpts(key=key))
            assert first.status_code == 204, first.text
            assert first.content == b""
            second = _mutate(client, "delete", agent, _MutationOpts(key=key))
            # Without the key the agent is gone: the replay, not a second
            # delete, is what answered 204.
            third = _mutate(client, "delete", agent)

        assert second.status_code == 204
        assert second.content == b""
        assert second.headers["x-idempotency-replayed"] == "true"
        assert third.status_code == 404
        rows = await _ledger_rows(factory, key)
        assert len(rows) == 1
        assert rows[0]["state"] == "finalized"
        assert rows[0]["status_code"] == 204


@pytest.mark.asyncio
async def test_ledger_rows_are_rls_scoped_to_the_bound_org(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "rls-a", "rls-b") as (org_a, org_b):
        agent_a = await _insert_agent(factory, org_a.org_id, "RlsA")
        agent_b = await _insert_agent(factory, org_b.org_id, "RlsB")
        key = f"rls-{uuid4().hex}"
        request_hash = _request_hash("PATCH", "/v1/agents/{agent_id}", {"name": "X"})
        for org_id, agent_id in ((org_a.org_id, agent_a), (org_b.org_id, agent_b)):
            await _seed_claim(
                factory,
                _ClaimSeed(
                    org_id=org_id,
                    agent_id=agent_id,
                    key=key,
                    request_hash=request_hash,
                    lease=timedelta(seconds=120),
                ),
            )

        async with service_org_session(factory, str(org_a.org_id)) as session:
            visible_a = (
                await session.execute(
                    text(
                        "SELECT organization_id FROM ibex_core.idempotency_ledger "
                        "WHERE dedupe_key = :key"
                    ),
                    {"key": key},
                )
            ).scalars().all()
        async with service_org_session(factory, str(org_b.org_id)) as session:
            visible_b = (
                await session.execute(
                    text(
                        "SELECT organization_id FROM ibex_core.idempotency_ledger "
                        "WHERE dedupe_key = :key"
                    ),
                    {"key": key},
                )
            ).scalars().all()

        # No org GUC: the policy fails closed instead of exposing every row.
        async with factory() as session, session.begin():
            await session.execute(text("SET LOCAL ROLE ibex_app"))
            unscoped = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM ibex_core.idempotency_ledger "
                        "WHERE dedupe_key = :key"
                    ),
                    {"key": key},
                )
            ).scalar()

        assert visible_a == [org_a.org_id]
        assert visible_b == [org_b.org_id]
        assert unscoped == 0
        # The owner (RLS-bypassing) sees both seeded rows.
        assert await _ledger_count(factory, keys=[key]) == 2


@pytest.mark.asyncio
async def test_finalized_replay_body_is_stored_json(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "stored") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Stored")
        key = f"stored-{uuid4().hex}"
        with _client(org.org_id, str(org.user_id)) as client:
            response = _mutate(
                client, "activate", agent, _MutationOpts(key=key)
            )  # active -> active is invalid
        rows = await _ledger_rows(factory, key)
        assert response.status_code == 400
        assert rows == []  # a rejected mutation releases the claim

        with _client(org.org_id, str(org.user_id)) as client:
            paused = _mutate(client, "pause", agent, _MutationOpts(key=key))
            assert paused.status_code == 200, paused.text
            replayed = _mutate(client, "pause", agent, _MutationOpts(key=key))
        stored = await _ledger_rows(factory, key)
        assert len(stored) == 1
        # The replay is compared with the live response, not with itself.
        assert replayed.content == paused.content
        assert json.loads(bytes(stored[0]["response_payload"])) == paused.json()


@pytest.mark.asyncio
async def test_finalize_failure_rolls_back_patch_and_key_retries(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "atomic-patch") as (org,):
        agent = await _insert_agent(factory, org.org_id, "Atomic")
        key = f"atomic-patch-{uuid4().hex}"
        opts = _MutationOpts(key=key, body={"name": "Changed"})
        with _client(org.org_id, str(org.user_id)) as client:
            _failed_mutation(client, "patch", agent, opts)
            assert await _agent_name(factory, agent) == "Atomic"
            assert await _ledger_rows(factory, key) == []
            retried = _mutate(client, "patch", agent, opts)

        assert retried.status_code == 200, retried.text
        assert retried.json()["name"] == "Changed"
        assert await _agent_name(factory, agent) == "Changed"
        await _assert_finalized(factory, key, status_code=200)


@pytest.mark.asyncio
async def test_finalize_failure_rolls_back_delete_and_revocation(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "atomic-delete") as (org,):
        agent = await _insert_agent(factory, org.org_id, "AtomicDelete")
        token = await _insert_agent_token(factory, org.org_id, agent)
        key = f"atomic-delete-{uuid4().hex}"
        opts = _MutationOpts(key=key)
        with _client(org.org_id, str(org.user_id)) as client:
            _failed_mutation(client, "delete", agent, opts)
            assert await _agent_deleted(factory, agent) is False
            assert await _token_revoked(factory, token) is False
            assert await _ledger_rows(factory, key) == []
            retried = _mutate(client, "delete", agent, opts)

        assert retried.status_code == 204, retried.text
        assert await _agent_deleted(factory, agent) is True
        assert await _token_revoked(factory, token) is True
        await _assert_finalized(factory, key, status_code=204)
