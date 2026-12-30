"""Live-PostgreSQL audit trail for operator agent lifecycle mutations.

One append-only `privacy_audit_ledger` row per applied operator activate/pause/
archive, written in the same transaction through the narrow
`operator_agent_audit_append` wrapper. Rejected, foreign, invalid-transition,
and idempotent-replay requests append nothing. The wrapper's grants and tenant
refusals are exercised directly as `ibex_app`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import create_engine, create_session_factory
from app.idempotency import REPLAYED_HEADER
from app.session_stub import peek_token_jti
from tests.integration.conftest import require_dsn
from tests.integration.test_operator_agent_mutations import (
    ACTIONS,
    ADMIN_WRITE,
    PAT,
    READ_ONLY,
    _insert_agent,
    _ledger_count,
    _post_lifecycle,
    _PostOptions,
    _session_client,
    _tenant,
)

pytestmark = pytest.mark.integration

GENESIS = "0" * 64
WRAPPER_SIG = (
    "ibex_core.operator_agent_audit_append("
    "uuid,uuid,text,uuid,text,text,boolean,text)"
)
APPEND_SIG = (
    "ibex_core.privacy_audit_append("
    "uuid,uuid,text,text,text,text,text,text[],text,text,text,text,text,jsonb)"
)
_LEDGER_SELECT = """
    SELECT seq, prev_hash, row_hash, actor_user_id, action, purpose,
           policy_result, object_type, object_id, fields, approval_ref,
           before_hash, after_hash, correlation_id, request_id, payload
    FROM ibex_core.privacy_audit_ledger
    WHERE org_id = CAST(:org AS uuid)
    ORDER BY seq ASC
"""
_WRAPPER_CALL = """
    SELECT * FROM ibex_core.operator_agent_audit_append(
        CAST(:org AS uuid), CAST(:actor AS uuid), CAST(:action AS text),
        CAST(:agent AS uuid), CAST(:status AS text), CAST(:jti AS text),
        CAST(:keyed AS boolean), CAST(:req AS text)
    )
"""
_PRIVILEGE_SQL = (
    "SELECT "
    "has_function_privilege('ibex_app', '"
    + WRAPPER_SIG
    + "', 'EXECUTE'), "
    "has_function_privilege('ibex_app', '"
    + APPEND_SIG
    + "', 'EXECUTE'), "
    "has_function_privilege('ibex_purge', '"
    + WRAPPER_SIG
    + "', 'EXECUTE')"
)
_CAPABILITY_ROLES = (
    "ibex_app",
    "ibex_runtime",
    "ibex_worker",
    "ibex_bootstrap",
    "ibex_purge",
    "ibex_auth",
    "ibex_erasure",
    "ibex_evidence_relay",
    "ibex_usage_export",
)
_DEFINER_SQL = """
    SELECT pg_get_userbyid(p.proowner), p.prosecdef,
           COALESCE(p.proconfig, '{}'::text[])
    FROM pg_proc p
    WHERE p.oid = CAST(:sig AS regprocedure)
"""
_PUBLIC_EXECUTE_SQL = """
    SELECT EXISTS (
        SELECT 1
        FROM pg_proc p,
             aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
        WHERE p.oid = CAST(:sig AS regprocedure)
          AND acl.grantee = 0
          AND acl.privilege_type = 'EXECUTE'
    )
"""
_ROLE_EXECUTE_SQL = (
    "SELECT has_function_privilege("
    "CAST(:role AS text), CAST(:sig AS text), 'EXECUTE')"
)
_INSERT_DELETED_USER = (
    "INSERT INTO ibex_core.users "
    "(id, org_id, email, name, role, status, deleted_at) "
    "VALUES (CAST(:id AS uuid), CAST(:org AS uuid), :email, :name, "
    "'admin', 'active', NOW())"
)


@pytest.fixture
async def factory() -> async_sessionmaker[AsyncSession]:
    engine = create_engine(Settings(database_url=require_dsn()))
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def _payload(raw: object) -> dict[str, object]:
    value = json.loads(raw) if isinstance(raw, str) else raw
    assert isinstance(value, dict)
    return value


async def _ledger_rows(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> list[dict[str, object]]:
    async with factory() as session:
        result = await session.execute(text(_LEDGER_SELECT), {"org": str(org_id)})
        return [dict(row) for row in result.mappings().all()]


async def _as_app(
    factory: async_sessionmaker[AsyncSession],
    org_id: UUID,
    sql: str,
    params: dict[str, object],
) -> None:
    async with factory() as session, session.begin():
        await session.execute(text("SET LOCAL ROLE ibex_app"))
        await session.execute(
            text("SELECT set_config('app.current_org_id', :org, true)"),
            {"org": str(org_id)},
        )
        await session.execute(text(sql), params)


@pytest.mark.parametrize(
    "transition", ACTIONS, ids=[action for action, _, _ in ACTIONS]
)
async def test_applied_mutation_writes_one_audit_row(
    factory: async_sessionmaker[AsyncSession],
    transition: tuple[str, str, str],
) -> None:
    action, initial, expected = transition
    async with _tenant(factory, role="admin") as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, initial)
        request_id = str(uuid4())
        with _session_client(tenant, permissions=ADMIN_WRITE) as session:
            proof = session.mint_step_up(f"operator.agent.{action}")
            response = _post_lifecycle(
                session,
                agent_id,
                action,
                _PostOptions(step_up=proof, request_id=request_id),
            )

        assert response.status_code == 200, response.text
        assert response.headers["X-Request-ID"] == request_id
        rows = await _ledger_rows(factory, tenant.org_id)
        assert len(rows) == 1
        row = rows[0]
        assert row["seq"] == 1
        assert row["prev_hash"] == GENESIS
        assert len(str(row["row_hash"])) == 64
        assert str(row["actor_user_id"]) == str(tenant.user_id)
        assert row["action"] == f"operator.agent.{action}"
        assert row["purpose"] == "operator_agent_lifecycle"
        assert row["policy_result"] == "allow"
        assert row["object_type"] == "agent"
        assert row["object_id"] == str(agent_id)
        assert list(row["fields"]) == []
        assert row["approval_ref"] is None
        assert row["before_hash"] is None
        assert row["after_hash"] is None
        assert row["correlation_id"] == request_id
        assert row["request_id"] == request_id
        payload = _payload(row["payload"])
        assert payload == {
            "agent_id": str(agent_id),
            "action": f"operator.agent.{action}",
            "status_after": expected,
            "step_up_jti": peek_token_jti(proof),
            "idempotency_keyed": False,
        }
        serialized = json.dumps(payload)
        for forbidden in ("must-not-leak", "secret", proof, PAT):
            assert forbidden not in serialized


async def test_keyed_mutation_and_replay_write_one_audit_row(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenant(factory, role="admin") as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, "active")
        key = f"audit-keyed-{uuid4().hex}"
        first_request = str(uuid4())
        second_request = str(uuid4())
        with _session_client(tenant, permissions=ADMIN_WRITE) as session:
            proof_one = session.mint_step_up("operator.agent.pause")
            first = _post_lifecycle(
                session,
                agent_id,
                "pause",
                _PostOptions(
                    key=key, step_up=proof_one, request_id=first_request
                ),
            )
            proof_two = session.mint_step_up("operator.agent.pause")
            replay = _post_lifecycle(
                session,
                agent_id,
                "pause",
                _PostOptions(
                    key=key, step_up=proof_two, request_id=second_request
                ),
            )

        assert first.status_code == 200, first.text
        assert replay.status_code == 200, replay.text
        assert replay.headers[REPLAYED_HEADER] == "true"
        rows = await _ledger_rows(factory, tenant.org_id)
        assert len(rows) == 1
        row = rows[0]
        assert row["request_id"] == first_request
        payload = _payload(row["payload"])
        assert payload["idempotency_keyed"] is True
        assert payload["step_up_jti"] == peek_token_jti(proof_one)
        assert await _ledger_count(factory, key) == 1


@dataclass(frozen=True)
class _RejectedCase:
    role: str
    permissions: int
    action: str
    initial: str
    status_code: int
    omit_step_up: bool = False
    proof_action: str | None = None


_REJECTED_CASES = (
    pytest.param(
        _RejectedCase("member", ADMIN_WRITE, "pause", "active", 403),
        id="member-role",
    ),
    pytest.param(
        _RejectedCase("admin", READ_ONLY, "pause", "active", 403),
        id="missing-org-settings-write",
    ),
    pytest.param(
        _RejectedCase(
            "admin", ADMIN_WRITE, "pause", "active", 403, omit_step_up=True
        ),
        id="missing-step-up-proof",
    ),
    pytest.param(
        _RejectedCase(
            "owner",
            ADMIN_WRITE,
            "archive",
            "active",
            403,
            proof_action="operator.agent.activate",
        ),
        id="wrong-action-step-up",
    ),
    pytest.param(
        _RejectedCase("admin", ADMIN_WRITE, "pause", "paused", 400),
        id="invalid-transition",
    ),
)


@pytest.mark.parametrize("case", _REJECTED_CASES)
async def test_rejected_mutation_appends_no_audit_row(
    factory: async_sessionmaker[AsyncSession], case: _RejectedCase
) -> None:
    async with _tenant(factory, role=case.role) as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, case.initial)
        key = f"rejected-{uuid4().hex}"
        with _session_client(tenant, permissions=case.permissions) as session:
            options = _PostOptions(key=key)
            if case.omit_step_up:
                options = _PostOptions(key=key, step_up="")
            elif case.proof_action is not None:
                options = _PostOptions(
                    key=key, step_up=session.mint_step_up(case.proof_action)
                )
            response = _post_lifecycle(session, agent_id, case.action, options)

        assert response.status_code == case.status_code, response.text
        assert await _ledger_rows(factory, tenant.org_id) == []
        assert await _ledger_count(factory, key) == 0


async def test_foreign_or_missing_agent_appends_no_audit_row(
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
        assert await _ledger_rows(factory, caller.org_id) == []
        assert await _ledger_rows(factory, foreign.org_id) == []
        assert await _ledger_count(factory, key) == 0
        assert await _ledger_count(factory, missing_key) == 0


async def test_applied_mutations_chain_continuously(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with _tenant(factory, role="owner") as tenant:
        agent_id = await _insert_agent(factory, tenant.org_id, "active")
        with _session_client(tenant, permissions=ADMIN_WRITE) as session:
            pause = _post_lifecycle(
                session,
                agent_id,
                "pause",
                _PostOptions(step_up=session.mint_step_up("operator.agent.pause")),
            )
            activate = _post_lifecycle(
                session,
                agent_id,
                "activate",
                _PostOptions(
                    step_up=session.mint_step_up("operator.agent.activate")
                ),
            )

        assert pause.status_code == 200, pause.text
        assert activate.status_code == 200, activate.text
        rows = await _ledger_rows(factory, tenant.org_id)
        assert [row["seq"] for row in rows] == [1, 2]
        assert rows[0]["prev_hash"] == GENESIS
        assert rows[1]["prev_hash"] == rows[0]["row_hash"]
        assert rows[0]["row_hash"] != rows[1]["row_hash"]
        for row in rows:
            digest = str(row["row_hash"])
            assert len(digest) == 64
            assert set(digest) <= set("0123456789abcdef")


def _wrapper_params(
    org: UUID, actor: UUID, agent: UUID, **overrides: object
) -> dict[str, object]:
    params: dict[str, object] = {
        "org": str(org),
        "actor": str(actor),
        "action": "operator.agent.pause",
        "agent": str(agent),
        "status": "paused",
        "jti": "jti-direct",
        "keyed": False,
        "req": str(uuid4()),
    }
    params.update(overrides)
    return params


async def _assert_wrapper_privileges(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as session:
        privilege = await session.execute(
            text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text -- module-level static privilege-matrix SQL constant, no user input
                _PRIVILEGE_SQL
            )
        )
        app_wrapper, app_append, purge_wrapper = privilege.one()
    assert app_wrapper is True
    assert app_append is False
    assert purge_wrapper is False


async def _assert_direct_write_refusals(
    factory: async_sessionmaker[AsyncSession],
    org_id: UUID,
    actor_id: UUID,
    agent_id: UUID,
) -> None:
    direct_append = {
        "org": str(org_id),
        "actor": str(actor_id),
        "agent": str(agent_id),
    }
    with pytest.raises(SQLAlchemyError):
        await _as_app(
            factory,
            org_id,
            "SELECT * FROM ibex_core.privacy_audit_append("
            "CAST(:org AS uuid), CAST(:actor AS uuid), 'forged', 'p', "
            "'allow', 'agent', CAST(:agent AS text), ARRAY[]::text[], "
            "NULL, NULL, NULL, NULL, NULL, '{}'::jsonb)",
            direct_append,
        )
    for statement in (
        (
            "UPDATE ibex_core.privacy_audit_ledger SET action = 'forged' "
            "WHERE org_id = CAST(:org AS uuid)"
        ),
        (
            "DELETE FROM ibex_core.privacy_audit_ledger "
            "WHERE org_id = CAST(:org AS uuid)"
        ),
    ):
        with pytest.raises(SQLAlchemyError):
            await _as_app(
                factory, org_id, statement, {"org": str(org_id)}
            )


async def test_wrapper_grants_and_direct_write_refusals(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _tenant(factory, role="admin") as org_a,
        _tenant(factory, role="admin") as org_b,
    ):
        agent_a = await _insert_agent(factory, org_a.org_id, "active")
        await _assert_wrapper_privileges(factory)

        good = _wrapper_params(org_a.org_id, org_a.user_id, agent_a)
        await _as_app(factory, org_a.org_id, _WRAPPER_CALL, good)
        rows_a = await _ledger_rows(factory, org_a.org_id)
        assert len(rows_a) == 1
        assert _payload(rows_a[0]["payload"])["step_up_jti"] == "jti-direct"

        await _assert_direct_write_refusals(
            factory, org_a.org_id, org_a.user_id, agent_a
        )
        assert len(await _ledger_rows(factory, org_a.org_id)) == 1
        assert await _ledger_rows(factory, org_b.org_id) == []


async def test_wrapper_tenant_refusals(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _tenant(factory, role="admin") as org_a,
        _tenant(factory, role="admin") as org_b,
    ):
        agent_a = await _insert_agent(factory, org_a.org_id, "active")
        agent_b = await _insert_agent(factory, org_b.org_id, "active")
        good = _wrapper_params(org_a.org_id, org_a.user_id, agent_a)
        await _as_app(factory, org_a.org_id, _WRAPPER_CALL, good)
        rows_a = await _ledger_rows(factory, org_a.org_id)
        assert len(rows_a) == 1
        assert _payload(rows_a[0]["payload"])["step_up_jti"] == "jti-direct"

        mismatched_org = _wrapper_params(
            org_b.org_id, org_b.user_id, agent_b
        )
        with pytest.raises(SQLAlchemyError):
            await _as_app(factory, org_a.org_id, _WRAPPER_CALL, mismatched_org)
        assert await _ledger_rows(factory, org_b.org_id) == []

        foreign_agent = {**good, "agent": str(agent_b), "req": str(uuid4())}
        with pytest.raises(SQLAlchemyError):
            await _as_app(factory, org_a.org_id, _WRAPPER_CALL, foreign_agent)
        assert len(await _ledger_rows(factory, org_a.org_id)) == 1
        assert await _ledger_rows(factory, org_b.org_id) == []


async def test_wrapper_definer_attributes_and_grant_matrix(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as session:
        owner, security_definer, config = (
            await session.execute(text(_DEFINER_SQL), {"sig": WRAPPER_SIG})
        ).one()
        assert owner == "ibex_service"
        assert security_definer is True
        assert "search_path=ibex_core, public, pg_temp" in list(config)

        public_execute = (
            await session.execute(
                text(_PUBLIC_EXECUTE_SQL), {"sig": WRAPPER_SIG}
            )
        ).scalar()
        assert public_execute is False

        for role in _CAPABILITY_ROLES:
            allowed = (
                await session.execute(
                    text(_ROLE_EXECUTE_SQL),
                    {"role": role, "sig": WRAPPER_SIG},
                )
            ).scalar()
            assert allowed is (role == "ibex_app"), role


async def test_wrapper_rejects_bad_pairing_and_actor(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with (
        _tenant(factory, role="admin") as org_a,
        _tenant(factory, role="admin") as org_b,
    ):
        agent_a = await _insert_agent(factory, org_a.org_id, "active")
        base = {
            "org": str(org_a.org_id),
            "actor": str(org_a.user_id),
            "action": "operator.agent.pause",
            "agent": str(agent_a),
            "status": "paused",
            "jti": "jti-negative",
            "keyed": False,
            "req": str(uuid4()),
        }
        wrong_pairings = (
            {**base, "action": "operator.agent.pause", "status": "active"},
            {**base, "action": "operator.agent.activate", "status": "paused"},
            {**base, "action": "operator.agent.archive", "status": "active"},
        )
        for case in wrong_pairings:
            with pytest.raises(SQLAlchemyError):
                await _as_app(factory, org_a.org_id, _WRAPPER_CALL, case)

        deleted_user = uuid4()
        deleted_email = "deleted-" + deleted_user.hex[:8] + "@example.test"
        async with factory() as session, session.begin():
            await session.execute(
                text(_INSERT_DELETED_USER),
                {
                    "id": str(deleted_user),
                    "org": str(org_a.org_id),
                    "email": deleted_email,
                    "name": "Deleted Operator",
                },
            )
        bad_actors = (
            {**base, "actor": str(org_b.user_id), "req": str(uuid4())},
            {**base, "actor": str(uuid4()), "req": str(uuid4())},
            {**base, "actor": str(deleted_user), "req": str(uuid4())},
        )
        for case in bad_actors:
            with pytest.raises(SQLAlchemyError):
                await _as_app(factory, org_a.org_id, _WRAPPER_CALL, case)

        assert await _ledger_rows(factory, org_a.org_id) == []
        assert await _ledger_rows(factory, org_b.org_id) == []
