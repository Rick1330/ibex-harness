"""Shared fixtures for API integration tests that need live PostgreSQL."""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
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

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from infra.testing.pgcapability import (
    RUNTIME_LOGIN,
    capability_dsn,
    provision_capability_logins,
)

CURSOR_SECRET = "cursor-secret-32-bytes-minimum!!"
# >=32 bytes: Settings rejects shorter operator HMAC material.
OPERATOR_HMAC_SECRET = "integration-operator-hmac-secret-32b!"
OPERATOR_CURSOR_SECRET = "integration-operator-cursor-secret-32b!"


def require_dsn() -> str:
    """Owner DSN for seeding and assertions (never the app under test)."""
    dsn = (
        os.environ.get("IBEX_API_DATABASE_URL")
        or os.environ.get("POSTGRES_TEST_DSN")
        or os.environ.get("IBEX_MEMORY_DATABASE_URL")
    )
    if not dsn:
        pytest.skip(
            "IBEX_API_DATABASE_URL, POSTGRES_TEST_DSN, or IBEX_MEMORY_DATABASE_URL not set"
        )
    return dsn


@cache
def _provisioned_runtime_dsn(owner_dsn: str) -> str:
    # ``provision_capability_logins`` raises RuntimeError with a redacted message
    # and leaves the outcome to the caller. This suite decides "failure", so the
    # error is left to propagate: catching it only to re-raise through
    # ``pytest.fail`` would rewrite the same message and drop the traceback.
    provision_capability_logins(owner_dsn, _REPO_ROOT)
    return capability_dsn(owner_dsn, RUNTIME_LOGIN)


def capability_runtime_dsn() -> str:
    """DSN for the app under test: ``ibex_runtime``, never the owner.

    The app asserts this login at startup. Seeding and assertions keep using
    :func:`require_dsn` (the owner), so fixtures are not blocked by RLS.
    Provisioning runs once per owner DSN.
    """
    return _provisioned_runtime_dsn(require_dsn())


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(
        Settings(database_url=require_dsn(), operator_cursor_secret=CURSOR_SECRET)
    )
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        await engine.dispose()


SeedStatement = tuple[str, dict[str, object]]


async def _seed_rows(
    factory: async_sessionmaker[AsyncSession],
    statements: Iterable[SeedStatement],
) -> None:
    """Insert fixture rows in one owner transaction (no tenant GUC)."""
    async with factory() as session, session.begin():
        for sql, params in statements:
            await session.execute(text(sql), params)

# FK-safe teardown for every row the HTTP tenancy tests may seed. Seeding runs as
# the DSN role (owner/superuser), so no `app.is_service_account` bypass is needed
# or used; migration 000063 replaced that forgeable GUC with `current_user`.
_ORGS_IN = "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
_TENANT_DELETE_STATEMENTS: tuple[str, ...] = (
    f"DELETE FROM ibex_core.memory_relationships {_ORGS_IN}",
    # Lifecycle events deliberately outlive the organization row (no FK cascade),
    # so they need an explicit delete or they leak as stray rows.
    f"DELETE FROM ibex_core.memory_lifecycle_outbox {_ORGS_IN}",
    f"DELETE FROM ibex_core.memories {_ORGS_IN}",
    f"DELETE FROM ibex_core.checkpoints {_ORGS_IN}",
    f"DELETE FROM ibex_core.evidence_runs {_ORGS_IN}",
    f"DELETE FROM ibex_core.evidence_outbox {_ORGS_IN}",
    # Sessions pin a directive version with ON DELETE RESTRICT; remove them first.
    f"DELETE FROM ibex_core.sessions {_ORGS_IN}",
    f"DELETE FROM ibex_core.directives {_ORGS_IN}",
    f"DELETE FROM ibex_core.directive_versions {_ORGS_IN}",
    # Jobs reference the organization with ON DELETE RESTRICT and take their
    # store receipts with them (receipts cascade on job_id).
    f"DELETE FROM ibex_core.org_deletion_jobs {_ORGS_IN}",
    f"DELETE FROM ibex_core.agents {_ORGS_IN}",
    f"DELETE FROM ibex_core.users {_ORGS_IN}",
    "DELETE FROM ibex_core.organizations WHERE id IN (CAST(:a AS uuid), CAST(:b AS uuid))",
)


@dataclass(frozen=True)
class TwoTenantOperator:
    """Two logged-in operator clients, each bound to its own organization.

    Each ``TestClient`` boots the app under test on the ``ibex_runtime``
    capability login (startup asserts it), so its requests exercise real RLS.
    ``factory`` is an owner-DSN session factory: tests seed and clean up rows
    outside the application's RLS-bound session.
    """

    org_a: UUID
    org_b: UUID
    user_a: UUID
    user_b: UUID
    org_a_name: str
    org_b_name: str
    org_a_slug: str
    org_b_slug: str
    pat_a: str
    pat_b: str
    client_a: TestClient
    client_b: TestClient
    factory: async_sessionmaker[AsyncSession]

    async def seed(self, statements: Iterable[SeedStatement]) -> None:
        """Insert fixture rows in one owner transaction (no tenant GUC)."""
        await _seed_rows(self.factory, statements)


@dataclass(frozen=True)
class OperatorAuthzVariants:
    """One tenant reached with and without the operator metadata-read bit.

    ``no_metadata_client`` exchanged a PAT for ``ADMIN`` alone: against the
    full client that differs by exactly bit 19 (``OPERATOR_METADATA_READ``), so
    the operator read routes must reject it for that one reason. ``full_client``
    exchanged a different PAT for ``ADMIN | OPERATOR_METADATA_READ`` against the
    same org and user. ``foreign_client`` owns the rows a permitted read must
    still not return; the foreign org's name, slug, and user email are carried
    so the 404 leak assertions can look for them. The three clients are separate
    app instances, so no cookie is shared between them.
    """

    org_a: UUID
    org_b: UUID
    user_a: UUID
    user_b: UUID
    org_b_name: str
    org_b_slug: str
    org_b_email: str
    pat_no_metadata: str
    pat_full: str
    pat_foreign: str
    no_metadata_client: TestClient
    full_client: TestClient
    foreign_client: TestClient
    factory: async_sessionmaker[AsyncSession]

    async def seed(self, statements: Iterable[SeedStatement]) -> None:
        """Insert fixture rows in one owner transaction (no tenant GUC)."""
        await _seed_rows(self.factory, statements)


def _operator_settings() -> Settings:
    return Settings(
        # The app under test boots on the capability login and asserts it at
        # startup; the owner DSN is only for the fixture's own seeding.
        database_url=capability_runtime_dsn(),
        environment="development",
        operator_feature_enabled=True,
        jwt_hmac_secret=OPERATOR_HMAC_SECRET,
        operator_cursor_secret=OPERATOR_CURSOR_SECRET,
        cookie_secure=False,
        cookie_samesite="lax",
    )


def _operator_client(
    org_id: UUID,
    user_id: UUID,
    pat: str,
    *,
    permissions: int = ADMIN | OPERATOR_METADATA_READ,
) -> TestClient:
    validator = StaticTokenValidator(
        {
            pat: ValidateResult(
                org_id=org_id,
                permissions=permissions,
                user_id=str(user_id),
            )
        }
    )
    app = create_app(
        settings=_operator_settings(),
        validator=validator,
        runtime=ApiRuntimeOverrides(
            token_revoker=NoopTokenRevoker(),
            org_suspend_publisher=RecordingOrgSuspendPublisher(),
        ),
    )
    return TestClient(app)


def _login(client: TestClient, pat: str, org_id: UUID) -> None:
    response = client.post("/v1/operator/session/login", json={"pat": pat})
    assert response.status_code == 200, response.text
    assert response.json()["org_id"] == str(org_id)


async def _seed_tenant_identities(
    factory: async_sessionmaker[AsyncSession],
    tenants: list[tuple[UUID, UUID, str, str, str]],
) -> None:
    async with factory() as session, session.begin():
        for org_id, user_id, name, slug, email in tenants:
            await session.execute(
                text(
                    "INSERT INTO ibex_core.organizations (id, name, slug) "
                    "VALUES (CAST(:id AS uuid), :name, :slug)"
                ),
                {"id": str(org_id), "name": name, "slug": slug},
            )
            await session.execute(
                text(
                    "INSERT INTO ibex_core.users (id, org_id, email, name, role, status) "
                    "VALUES (CAST(:id AS uuid), CAST(:org AS uuid), :email, :name, "
                    "'owner', 'active')"
                ),
                {
                    "id": str(user_id),
                    "org": str(org_id),
                    "email": email,
                    "name": f"Owner {name}",
                },
            )


async def _cleanup_tenants(
    factory: async_sessionmaker[AsyncSession], org_a: UUID, org_b: UUID
) -> None:
    targets = {"a": str(org_a), "b": str(org_b)}
    async with factory() as session, session.begin():
        for statement in _TENANT_DELETE_STATEMENTS:
            await session.execute(text(statement), targets)


@pytest.fixture
async def two_tenant_operator() -> AsyncIterator[TwoTenantOperator]:
    """Two orgs, two users, two PATs, two cookie sessions, and an owner seeder.

    Each ``TestClient`` is a separate app instance whose only accepted PAT maps
    to one org; ``POST /v1/operator/session/login`` exchanges it for the operator
    session cookie, so requests after login carry the cookie-bound org rather
    than the PAT.
    """
    engine = create_engine(Settings(database_url=require_dsn()))
    factory = create_session_factory(engine)
    suffix = uuid4().hex[:12]
    org_a, org_b = uuid4(), uuid4()
    user_a, user_b = uuid4(), uuid4()
    org_a_name, org_b_name = f"Tenant Alpha {suffix}", f"Tenant Bravo {suffix}"
    org_a_slug, org_b_slug = f"tenancy-http-a-{suffix}", f"tenancy-http-b-{suffix}"
    pat_a, pat_b = f"ibex_pat_tenancy_a_{suffix}", f"ibex_pat_tenancy_b_{suffix}"
    try:
        await _seed_tenant_identities(
            factory,
            [
                (org_a, user_a, org_a_name, org_a_slug, f"alpha-{suffix}@example.test"),
                (org_b, user_b, org_b_name, org_b_slug, f"bravo-{suffix}@example.test"),
            ],
        )
        with (
            _operator_client(org_a, user_a, pat_a) as client_a,
            _operator_client(org_b, user_b, pat_b) as client_b,
        ):
            _login(client_a, pat_a, org_a)
            _login(client_b, pat_b, org_b)
            yield TwoTenantOperator(
                org_a=org_a,
                org_b=org_b,
                user_a=user_a,
                user_b=user_b,
                org_a_name=org_a_name,
                org_b_name=org_b_name,
                org_a_slug=org_a_slug,
                org_b_slug=org_b_slug,
                pat_a=pat_a,
                pat_b=pat_b,
                client_a=client_a,
                client_b=client_b,
                factory=factory,
            )
    finally:
        await _cleanup_tenants(factory, org_a, org_b)
        await engine.dispose()


@pytest.fixture
async def operator_authz_variants() -> AsyncIterator[OperatorAuthzVariants]:
    """Two orgs and three sessions: no-bit-19, full bitmap, and a foreign org."""
    engine = create_engine(Settings(database_url=require_dsn()))
    factory = create_session_factory(engine)
    suffix = uuid4().hex[:12]
    org_a, org_b = uuid4(), uuid4()
    user_a, user_b = uuid4(), uuid4()
    org_b_name = f"Authz Bravo {suffix}"
    org_b_slug = f"authz-b-{suffix}"
    org_b_email = f"authz-bravo-{suffix}@example.test"
    pat_no_metadata = f"ibex_pat_authz_low_{suffix}"
    pat_full = f"ibex_pat_authz_full_{suffix}"
    pat_foreign = f"ibex_pat_authz_foreign_{suffix}"
    try:
        await _seed_tenant_identities(
            factory,
            [
                (
                    org_a,
                    user_a,
                    f"Authz Alpha {suffix}",
                    f"authz-a-{suffix}",
                    f"authz-alpha-{suffix}@example.test",
                ),
                (org_b, user_b, org_b_name, org_b_slug, org_b_email),
            ],
        )
        with (
            _operator_client(
                org_a, user_a, pat_no_metadata, permissions=ADMIN
            ) as no_metadata_client,
            _operator_client(
                org_a, user_a, pat_full, permissions=ADMIN | OPERATOR_METADATA_READ
            ) as full_client,
            _operator_client(org_b, user_b, pat_foreign) as foreign_client,
        ):
            _login(no_metadata_client, pat_no_metadata, org_a)
            _login(full_client, pat_full, org_a)
            _login(foreign_client, pat_foreign, org_b)
            yield OperatorAuthzVariants(
                org_a=org_a,
                org_b=org_b,
                user_a=user_a,
                user_b=user_b,
                org_b_name=org_b_name,
                org_b_slug=org_b_slug,
                org_b_email=org_b_email,
                pat_no_metadata=pat_no_metadata,
                pat_full=pat_full,
                pat_foreign=pat_foreign,
                no_metadata_client=no_metadata_client,
                full_client=full_client,
                foreign_client=foreign_client,
                factory=factory,
            )
    finally:
        await _cleanup_tenants(factory, org_a, org_b)
        await engine.dispose()
