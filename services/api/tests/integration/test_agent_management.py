"""Integration: agent management ISO 404, lifecycle, slug conflict (live Postgres)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from authclient.permissions import ADMIN, OPERATOR_METADATA_READ
from authclient.revoke import NoopTokenRevoker
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings
from app.db import create_engine, create_session_factory
from app.main import ApiRuntimeOverrides, create_app
from app.revocation_publish import RecordingOrgSuspendPublisher
from tests.integration.conftest import capability_runtime_dsn, require_dsn

pytestmark = pytest.mark.integration
_AUTH = {"Authorization": "Bearer tok"}


async def _sa(factory: async_sessionmaker[AsyncSession], sql: str, params: dict) -> None:
    async with factory() as session, session.begin():
        await session.execute(text(sql), params)


@pytest.fixture
async def factory() -> async_sessionmaker[AsyncSession]:
    settings = Settings(database_url=require_dsn())
    engine = create_engine(settings)
    fac = create_session_factory(engine)
    try:
        yield fac
    finally:
        await engine.dispose()


def _client(org_id: UUID, user_id: str, token_publisher=None) -> TestClient:
    settings = Settings(
        # The app under test boots on the capability login; `factory` above
        # keeps the owner DSN for seeding and assertions.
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
            token_revocation_publisher=token_publisher,
        ),
    )
    return TestClient(app)


@dataclass(frozen=True)
class _Tenant:
    org_id: UUID
    user_id: UUID
    slug: str


async def _insert_org_owner(factory: async_sessionmaker[AsyncSession], name: str) -> _Tenant:
    org_id = uuid4()
    user_id = uuid4()
    slug = f"{name}-{org_id.hex[:8]}"
    await _sa(
        factory,
        "INSERT INTO ibex_core.organizations (id, name, slug) VALUES "
        "(CAST(:id AS uuid), :name, :slug)",
        {"id": str(org_id), "name": name, "slug": slug},
    )
    await _sa(
        factory,
        "INSERT INTO ibex_core.users (id, org_id, email, name, role, status) VALUES "
        "(CAST(:id AS uuid), CAST(:org AS uuid), :email, :name, 'owner', 'active')",
        {
            "id": str(user_id),
            "org": str(org_id),
            "email": f"{name}-{org_id.hex[:8]}@example.com",
            "name": f"Owner {name}",
        },
    )
    return _Tenant(org_id=org_id, user_id=user_id, slug=slug)


@dataclass(frozen=True)
class _SeedAgent:
    org_id: UUID
    name: str
    slug: str
    total_sessions: int = 0
    tags: tuple[str, ...] = ()


async def _insert_agent(factory: async_sessionmaker[AsyncSession], seed: _SeedAgent) -> UUID:
    agent_id = uuid4()
    await _sa(
        factory,
        "INSERT INTO ibex_core.agents (id, org_id, name, slug, total_sessions, tags) VALUES "
        "(CAST(:id AS uuid), CAST(:org AS uuid), :name, :slug, :sessions, "
        "ARRAY(SELECT jsonb_array_elements_text(CAST(:tags_json AS jsonb))))",
        {
            "id": str(agent_id),
            "org": str(seed.org_id),
            "name": seed.name,
            "slug": seed.slug,
            "sessions": seed.total_sessions,
            "tags_json": json.dumps(list(seed.tags)),
        },
    )
    return agent_id


async def _cleanup_orgs(factory: async_sessionmaker[AsyncSession], *org_ids: UUID) -> None:
    for org_id in org_ids:
        await _sa(
            factory,
            "DELETE FROM ibex_core.agents WHERE org_id = CAST(:id AS uuid)",
            {"id": str(org_id)},
        )
        await _sa(
            factory,
            "DELETE FROM ibex_core.users WHERE org_id = CAST(:id AS uuid)",
            {"id": str(org_id)},
        )
        await _sa(
            factory,
            "DELETE FROM ibex_core.organizations WHERE id = CAST(:id AS uuid)",
            {"id": str(org_id)},
        )


@asynccontextmanager
async def _tenants(
    factory: async_sessionmaker[AsyncSession], *names: str
) -> AsyncIterator[list[_Tenant]]:
    seeded = [await _insert_org_owner(factory, n) for n in names]
    try:
        yield seeded
    finally:
        await _cleanup_orgs(factory, *[t.org_id for t in seeded])


def _published_token_ids(publisher: RecordingOrgSuspendPublisher) -> set[str]:
    return {str(event["token_id"]) for event in publisher.token_events}


def _assert_not_found(resp) -> None:
    assert resp.status_code == 404, resp.text
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def _assert_create_pause_iso(client: TestClient, org: _Tenant, foreign_agent: UUID) -> None:
    slug = f"support-{org.org_id.hex[:8]}"
    created = client.post(
        "/v1/agents",
        headers=_AUTH,
        json={
            "name": "Support",
            "slug": slug,
            "description": "tier-1",
            "default_provider": "openai",
            "default_model": "gpt-4o",
            "tags": ["prod"],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    agent_id = body["id"]
    assert body["default_provider"] == "openai"
    assert body["active_directive_version_id"] is None

    listed = client.get(
        "/v1/agents",
        headers=_AUTH,
        params={"status": "active", "tags": "prod", "search": "Support"},
    )
    assert listed.status_code == 200
    listed_ids = {item["id"] for item in listed.json()["data"]}
    assert agent_id in listed_ids
    assert str(foreign_agent) not in listed_ids

    paused = client.post(f"/v1/agents/{agent_id}/pause", headers=_AUTH)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    _assert_not_found(client.get(f"/v1/agents/{foreign_agent}", headers=_AUTH))

    conflict = client.post("/v1/agents", headers=_AUTH, json={"name": "Dup", "slug": slug})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "AGENT_SLUG_CONFLICT"

    deleted = client.delete(f"/v1/agents/{agent_id}", headers=_AUTH)
    assert deleted.status_code == 204


def _assert_iso_agent_mutations_404(client: TestClient, foreign_agent: UUID) -> None:
    """TestAPI_ISO_AGENT_*: org A cannot modify/delete org B's agent (anti-enumeration 404)."""
    path = f"/v1/agents/{foreign_agent}"
    _assert_not_found(client.patch(path, headers=_AUTH, json={"name": "leaked"}))
    _assert_not_found(client.delete(path, headers=_AUTH))
    for action in ("pause", "activate", "archive"):
        _assert_not_found(client.post(f"{path}/{action}", headers=_AUTH))


@pytest.mark.asyncio
async def test_agent_crud_pause_and_cross_tenant_404(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "aga", "agb") as (org_a, org_b):
        foreign = await _insert_agent(
            factory,
            _SeedAgent(
                org_id=org_b.org_id,
                name="Support (foreign)",
                slug=f"support-b-{org_b.org_id.hex[:8]}",
                tags=("prod",),
            ),
        )
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            _assert_create_pause_iso(client, org_a, foreign)


@pytest.mark.asyncio
async def test_api_iso_agent_cross_tenant_mutations_404(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "iso-a", "iso-b") as (org_a, org_b):
        foreign = await _insert_agent(
            factory,
            _SeedAgent(
                org_id=org_b.org_id,
                name="Foreign Agent",
                slug=f"foreign-{org_b.org_id.hex[:8]}",
            ),
        )
        with _client(org_a.org_id, str(org_a.user_id)) as client:
            _assert_not_found(client.get(f"/v1/agents/{foreign}", headers=_AUTH))
            _assert_iso_agent_mutations_404(client, foreign)


@pytest.mark.asyncio
async def test_agent_has_sessions_blocks_delete(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenants(factory, "sess") as (org,):
        agent_id = await _insert_agent(
            factory,
            _SeedAgent(
                org_id=org.org_id,
                name="Busy",
                slug=f"busy-{org.org_id.hex[:8]}",
                total_sessions=2,
            ),
        )
        with _client(org.org_id, str(org.user_id)) as client:
            resp = client.delete(f"/v1/agents/{agent_id}", headers=_AUTH)
            assert resp.status_code == 409
            assert resp.json()["error"]["code"] == "AGENT_HAS_SESSIONS"


async def _seed_agent_token(
    factory: async_sessionmaker[AsyncSession],
    *,
    org_id: UUID,
    agent_id: UUID | None,
    token_type: str = "pat",
) -> UUID:
    token_id = uuid4()
    await _sa(
        factory,
        "INSERT INTO ibex_core.tokens "
        "(id, org_id, agent_id, type, hash, prefix, name, permissions, is_revoked) "
        "VALUES (CAST(:id AS uuid), CAST(:org AS uuid), CAST(:agent AS uuid), :type, "
        ":hash, :prefix, :name, 3, false)",
        {
            "id": str(token_id),
            "org": str(org_id),
            "agent": str(agent_id) if agent_id is not None else None,
            "type": token_type,
            "hash": f"hash-{token_id}",
            "prefix": f"ibex_pat_{token_id}",
            "name": "agent-token",
        },
    )
    return token_id


async def _token_state(
    factory: async_sessionmaker[AsyncSession], token_id: UUID
) -> tuple[bool, str | None]:
    async with factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT is_revoked, revoke_reason FROM ibex_core.tokens "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": str(token_id)},
            )
        ).first()
    assert row is not None
    return bool(row[0]), row[1]


@pytest.mark.asyncio
async def test_agent_archive_and_delete_revoke_only_bound_tokens(factory) -> None:
    async with _tenants(factory, "token-archive-a", "token-archive-b") as tenants:
        org_a, org_b = tenants
        agent_a1 = await _insert_agent(
            factory, _SeedAgent(org_a.org_id, "A1", f"a1-{org_a.org_id.hex[:6]}")
        )
        agent_a2 = await _insert_agent(
            factory, _SeedAgent(org_a.org_id, "A2", f"a2-{org_a.org_id.hex[:6]}")
        )
        agent_b1 = await _insert_agent(
            factory, _SeedAgent(org_b.org_id, "B1", f"b1-{org_b.org_id.hex[:6]}")
        )
        token_a1 = await _seed_agent_token(factory, org_id=org_a.org_id, agent_id=agent_a1)
        token_a2 = await _seed_agent_token(factory, org_id=org_a.org_id, agent_id=agent_a2)
        token_a2_service = await _seed_agent_token(
            factory,
            org_id=org_a.org_id,
            agent_id=agent_a2,
            token_type="service_token",
        )
        token_org = await _seed_agent_token(factory, org_id=org_a.org_id, agent_id=None)
        token_b1 = await _seed_agent_token(factory, org_id=org_b.org_id, agent_id=agent_b1)

        publisher = RecordingOrgSuspendPublisher()
        with _client(org_a.org_id, str(org_a.user_id), publisher) as client:
            archived = client.post(f"/v1/agents/{agent_a2}/archive", headers=_AUTH)
            assert archived.status_code == 200, archived.text
            assert await _token_state(factory, token_a2) == (True, "agent archived")
            assert await _token_state(factory, token_a2_service) == (True, "agent archived")
            assert await _token_state(factory, token_a1) == (False, None)
            assert await _token_state(factory, token_org) == (False, None)
            assert await _token_state(factory, token_b1) == (False, None)
            assert _published_token_ids(publisher) == {str(token_a2), str(token_a2_service)}

            # Reactivation does not resurrect the revoked token.
            reactivated = client.post(f"/v1/agents/{agent_a2}/activate", headers=_AUTH)
            assert reactivated.status_code == 200, reactivated.text
            assert await _token_state(factory, token_a2) == (True, "agent archived")
            assert _published_token_ids(publisher) == {str(token_a2), str(token_a2_service)}

            deleted = client.delete(f"/v1/agents/{agent_a1}", headers=_AUTH)
            assert deleted.status_code == 204, deleted.text
            assert await _token_state(factory, token_a1) == (True, "agent deleted")
            assert _published_token_ids(publisher) == {
                str(token_a1), str(token_a2), str(token_a2_service)
            }
            # A foreign agent id is not found and revokes nothing.
            foreign = client.delete(f"/v1/agents/{agent_b1}", headers=_AUTH)
            _assert_not_found(foreign)
            assert await _token_state(factory, token_b1) == (False, None)
            assert _published_token_ids(publisher) == {
                str(token_a1), str(token_a2), str(token_a2_service)
            }
