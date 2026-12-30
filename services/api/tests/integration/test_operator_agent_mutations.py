"""Live-PostgreSQL tenancy and authorization for operator agent mutations.

Each client boots the API on the ``ibex_runtime`` capability login, so the
route, dependency, RLS, role lookup, session, and idempotency ledger paths are
all exercised over HTTP. The owner DSN is used only for seeding assertions.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from authclient.permissions import ADMIN, OPERATOR_METADATA_READ, ORG_SETTINGS_WRITE
from authclient.revoke import NoopTokenRevoker
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.client import StaticTokenValidator, ValidateResult
from app.config import Settings, secret_or_none
from app.db import create_engine, create_session_factory
from app.main import ApiRuntimeOverrides, create_app
from app.revocation_publish import RecordingOrgSuspendPublisher
from app.session_stub import (
    SESSION_KIND_ACCESS,
    SESSION_KIND_STEP_UP,
    TokenIssueOpts,
    TokenVerifyOpts,
    issue_token_opts,
    verify_token_opts,
)
from tests.integration.conftest import (
    OPERATOR_CURSOR_SECRET,
    OPERATOR_HMAC_SECRET,
    capability_runtime_dsn,
    require_dsn,
)

pytestmark = pytest.mark.integration

PAT = "ibex_pat_integration_operator_lifecycle"
CSRF_SECRET = "integration-operator-csrf-secret-32b!!"
ADMIN_WRITE = ADMIN | OPERATOR_METADATA_READ | ORG_SETTINGS_WRITE
READ_ONLY = (ADMIN & ~ORG_SETTINGS_WRITE) | OPERATOR_METADATA_READ
ACTIONS = (
    ("activate", "paused", "active"),
    ("pause", "active", "paused"),
    ("archive", "active", "archived"),
)
FORBIDDEN_FIELDS = frozenset({"org_id", "config", "metadata"})

_INSERT_ORG = (
    "INSERT INTO ibex_core.organizations (id, name, slug) "
    "VALUES (CAST(:id AS uuid), :name, :slug)"
)
_INSERT_USER = (
    "INSERT INTO ibex_core.users (id, org_id, email, name, role, status) "
    "VALUES (CAST(:id AS uuid), CAST(:org AS uuid), :email, :name, :role, 'active')"
)
_INSERT_AGENT = (
    "INSERT INTO ibex_core.agents "
    "(id, org_id, name, slug, status, config, metadata) "
    "VALUES (CAST(:id AS uuid), CAST(:org AS uuid), :name, :slug, :status, "
    "CAST(:config AS jsonb), CAST(:metadata AS jsonb))"
)


@dataclass(frozen=True)
class _Tenant:
    org_id: UUID
    user_id: UUID


async def _sa(
    factory: async_sessionmaker[AsyncSession], sql: str, params: dict[str, object]
) -> None:
    async with factory() as session, session.begin():
        await session.execute(text(sql), params)


async def _scalar(
    factory: async_sessionmaker[AsyncSession],
    sql: str,
    params: dict[str, object],
) -> object:
    async with factory() as session:
        result = await session.execute(text(sql), params)
        return result.scalar()


@asynccontextmanager
async def _tenant(
    factory: async_sessionmaker[AsyncSession], *, role: str
) -> AsyncIterator[_Tenant]:
    org_id, user_id = uuid4(), uuid4()
    suffix = org_id.hex[:8]
    await _sa(
        factory,
        _INSERT_ORG,
        {
            "id": str(org_id),
            "name": f"Operator Mutations {suffix}",
            "slug": f"operator-mutations-{suffix}",
        },
    )
    await _sa(
        factory,
        _INSERT_USER,
        {
            "id": str(user_id),
            "org": str(org_id),
            "email": f"operator-mutations-{suffix}@example.test",
            "name": f"Operator {role} {suffix}",
            "role": role,
        },
    )
    try:
        yield _Tenant(org_id=org_id, user_id=user_id)
    finally:
        await _cleanup_tenant(factory, org_id)


async def _cleanup_tenant(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    for sql in (
        (
            "DELETE FROM ibex_core.idempotency_ledger "
            "WHERE organization_id = CAST(:id AS uuid)"
        ),
        "DELETE FROM ibex_core.agents WHERE org_id = CAST(:id AS uuid)",
        "DELETE FROM ibex_core.users WHERE org_id = CAST(:id AS uuid)",
        "DELETE FROM ibex_core.organizations WHERE id = CAST(:id AS uuid)",
    ):
        await _sa(factory, sql, {"id": str(org_id)})


async def _insert_agent(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, status: str
) -> UUID:
    agent_id = uuid4()
    await _sa(
        factory,
        _INSERT_AGENT,
        {
            "id": str(agent_id),
            "org": str(org_id),
            "name": f"Agent {agent_id.hex[:8]}",
            "slug": f"agent-{agent_id.hex[:8]}",
            "status": status,
            "config": '{"secret":"must-not-leak"}',
            "metadata": '{"internal":"must-not-leak"}',
        },
    )
    return agent_id


async def _agent_status(
    factory: async_sessionmaker[AsyncSession], agent_id: UUID
) -> str:
    return str(
        await _scalar(
            factory,
            "SELECT status FROM ibex_core.agents WHERE id = CAST(:id AS uuid)",
            {"id": str(agent_id)},
        )
    )


async def _ledger_count(
    factory: async_sessionmaker[AsyncSession], key: str
) -> int:
    return int(
        await _scalar(
            factory,
            "SELECT count(*) FROM ibex_core.idempotency_ledger "
            "WHERE dedupe_key = :key",
            {"key": key},
        )
    )


def _settings() -> Settings:
    return Settings(
        database_url=capability_runtime_dsn(),
        environment="development",
        operator_feature_enabled=True,
        jwt_hmac_secret=OPERATOR_HMAC_SECRET,
        operator_cursor_secret=OPERATOR_CURSOR_SECRET,
        dashboard_csrf_secret=CSRF_SECRET,
        cookie_secure=False,
        cookie_samesite="lax",
    )


def _operator_client(
    org_id: UUID, user_id: UUID, *, permissions: int
) -> TestClient:
    validator = StaticTokenValidator(
        {
            PAT: ValidateResult(
                org_id=org_id,
                permissions=permissions,
                user_id=str(user_id),
            )
        }
    )
    app = create_app(
        settings=_settings(),
        validator=validator,
        runtime=ApiRuntimeOverrides(
            token_revoker=NoopTokenRevoker(),
            org_suspend_publisher=RecordingOrgSuspendPublisher(),
        ),
    )
    return TestClient(app)


def _login(client: TestClient, org_id: UUID) -> str:
    response = client.post("/v1/operator/session/login", json={"pat": PAT})
    assert response.status_code == 200, response.text
    assert response.json()["org_id"] == str(org_id)
    return str(response.json()["csrf_token"])


@dataclass(frozen=True)
class _StepUpOptions:
    action: str
    subject: str | None = None
    session_id: str | None = None
    org_id: UUID | None = None
    ttl_seconds: int = 300


@dataclass(frozen=True)
class _Session:
    client: TestClient
    csrf: str
    settings: Settings
    access_token: str

    def mint_step_up(self, action: str, **overrides: object) -> str:
        return _mint_step_up(
            self.settings,
            self.access_token,
            _StepUpOptions(action=action, **overrides),  # type: ignore[arg-type]
        )


def _mint_step_up(
    settings: Settings,
    access_token: str,
    options: _StepUpOptions,
) -> str:
    claims = verify_token_opts(
        access_token,
        TokenVerifyOpts(
            secret=secret_or_none(settings.jwt_hmac_secret) or OPERATOR_HMAC_SECRET,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            expect_kind=SESSION_KIND_ACCESS,
        ),
    )
    return issue_token_opts(
        TokenIssueOpts(
            secret=secret_or_none(settings.jwt_hmac_secret) or OPERATOR_HMAC_SECRET,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            org_id=options.org_id or claims.org_id,
            permissions=ORG_SETTINGS_WRITE,
            subject=options.subject or claims.sub,
            session_kind=SESSION_KIND_STEP_UP,
            ttl_seconds=options.ttl_seconds,
            session_id=options.session_id or claims.session_id,
            action=options.action,
        )
    )


@contextmanager
def _session_client(
    tenant: _Tenant, *, permissions: int
) -> Iterator[_Session]:
    settings = _settings()
    with _operator_client(
        tenant.org_id, tenant.user_id, permissions=permissions
    ) as client:
        csrf = _login(client, tenant.org_id)
        access_token = client.cookies.get(settings.dashboard_session_cookie_name) or ""
        assert access_token
        yield _Session(
            client=client,
            csrf=csrf,
            settings=settings,
            access_token=access_token,
        )


@dataclass(frozen=True)
class _PostOptions:
    key: str | None = None
    step_up: str | None = None
    request_id: str | None = None


def _post_lifecycle(
    session: _Session,
    agent_id: UUID,
    action: str,
    options: _PostOptions | None = None,
):
    opts = options or _PostOptions()
    headers = {"X-CSRF-Token": session.csrf}
    if opts.key is not None:
        headers["Idempotency-Key"] = opts.key
    if opts.request_id is not None:
        headers["X-Request-ID"] = opts.request_id
    if opts.step_up != "":
        proof = (
            opts.step_up
            if opts.step_up is not None
            else session.mint_step_up(f"operator.agent.{action}")
        )
        headers["X-IBEX-Step-Up"] = proof
    return session.client.post(
        f"/v1/operator/agents/{agent_id}/{action}",
        headers=headers,
    )


def _error_shape(response) -> dict[str, object]:
    error = response.json()["error"]
    assert isinstance(error, dict)
    return {
        k: v
        for k, v in error.items()
        if k not in {"request_id", "timestamp"}
    }


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(Settings(database_url=require_dsn()))
    session_factory = create_session_factory(engine)
    try:
        yield session_factory
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "transition", ACTIONS, ids=[action for action, _, _ in ACTIONS]
)
@pytest.mark.parametrize("role", ["admin", "owner"])
async def test_own_org_admin_mutation_returns_operator_projection(
    factory: async_sessionmaker[AsyncSession],
    role: str,
    transition: tuple[str, str, str],
) -> None:
    action, initial, expected = transition
    async with _tenant(factory, role=role) as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, initial)
        with _session_client(tenant, permissions=ADMIN_WRITE) as session:
            response = _post_lifecycle(session, agent_id, action)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["id"] == str(agent_id)
        assert body["status"] == expected
        assert FORBIDDEN_FIELDS.isdisjoint(body)
        assert "must-not-leak" not in response.text
        assert await _agent_status(factory, agent_id) == expected


async def test_foreign_agent_is_404_without_mutation_or_existence_leak(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _tenant(factory, role="admin") as caller,
        _tenant(factory, role="owner") as foreign,
    ):
        foreign_agent = await _insert_agent(factory, foreign.org_id, "active")
        key = f"foreign-{uuid4().hex}"
        missing_key = f"missing-{uuid4().hex}"
        with _session_client(caller, permissions=ADMIN_WRITE) as session:
            denied = _post_lifecycle(
                session, foreign_agent, "pause", _PostOptions(key=key)
            )
            missing = _post_lifecycle(
                session, uuid4(), "pause", _PostOptions(key=missing_key)
            )

        assert denied.status_code == 404, denied.text
        assert missing.status_code == 404, missing.text
        assert set(denied.json()) == set(missing.json())
        assert _error_shape(denied) == _error_shape(missing)
        assert denied.json()["error"]["code"] == "NOT_FOUND"
        assert str(foreign.org_id) not in denied.text
        assert str(foreign_agent) not in denied.text
        assert "Operator Mutations" not in denied.text
        assert "example.test" not in denied.text
        assert await _agent_status(factory, foreign_agent) == "active"
        assert await _ledger_count(factory, key) == 0
        assert await _ledger_count(factory, missing_key) == 0


@dataclass(frozen=True)
class _DeniedMutationCase:
    role: str
    permissions: int
    message: str
    action: str = "pause"
    key_prefix: str = "denied"
    omit_step_up: bool = False
    proof_action: str | None = None


_DENIED_MUTATION_CASES = (
    pytest.param(
        _DeniedMutationCase(
            role="member",
            permissions=ADMIN_WRITE,
            message="Insufficient role",
        ),
        id="member-role",
    ),
    pytest.param(
        _DeniedMutationCase(
            role="admin",
            permissions=READ_ONLY,
            message="Insufficient permissions",
        ),
        id="missing-org-settings-write",
    ),
    pytest.param(
        _DeniedMutationCase(
            role="admin",
            permissions=ADMIN_WRITE,
            message="Step-up authentication required",
            key_prefix="no-step-up",
            omit_step_up=True,
        ),
        id="missing-step-up-proof",
    ),
    pytest.param(
        _DeniedMutationCase(
            role="owner",
            permissions=ADMIN_WRITE,
            message="Step-up authentication required",
            action="archive",
            key_prefix="wrong-action",
            proof_action="operator.agent.activate",
        ),
        id="wrong-action-step-up",
    ),
)


@pytest.mark.parametrize("case", _DENIED_MUTATION_CASES)
async def test_denied_mutation_is_403_without_claim_or_mutation(
    factory: async_sessionmaker[AsyncSession],
    case: _DeniedMutationCase,
) -> None:
    async with _tenant(factory, role=case.role) as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, "active")
        key = f"{case.key_prefix}-{uuid4().hex}"
        with _session_client(tenant, permissions=case.permissions) as session:
            options = _PostOptions(key=key)
            if case.omit_step_up:
                options = _PostOptions(key=key, step_up="")
            elif case.proof_action is not None:
                options = _PostOptions(
                    key=key, step_up=session.mint_step_up(case.proof_action)
                )
            response = _post_lifecycle(session, agent_id, case.action, options)

        assert response.status_code == 403, response.text
        error = response.json()["error"]
        assert error["code"] == "INSUFFICIENT_PERMISSIONS"
        assert error["message"] == case.message
        assert await _agent_status(factory, agent_id) == "active"
        assert await _ledger_count(factory, key) == 0
