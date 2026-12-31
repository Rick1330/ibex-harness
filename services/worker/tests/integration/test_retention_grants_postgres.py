"""P1-21: the retention guarantee is grant-based, so assert the grants.

``failed_tasks`` has no RLS because its ``org_id`` is nullable, so the only
thing that keeps a task from reading or deleting every tenant's dead letters
directly is the privilege set: ``ibex_app`` may only INSERT, ``ibex_worker``
and every role reachable through its SET-enabled memberships hold nothing, and
``ibex_service`` reaches only the columns the definer functions need. A stray
GRANT, direct or transitive, must fail here rather than go unnoticed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.integration

_SQL_TABLE = (
    "SELECT has_table_privilege("
    "CAST(:r AS name), 'ibex_core.failed_tasks', CAST(:p AS text))"
)
_SQL_ANY_COLUMN = (
    "SELECT has_any_column_privilege("
    "CAST(:r AS name), 'ibex_core.failed_tasks', CAST(:p AS text))"
)
_SQL_COLUMN = (
    "SELECT has_column_privilege("
    "CAST(:r AS name), 'ibex_core.failed_tasks', "
    "CAST(:c AS text), CAST(:p AS text))"
)
_TABLE_PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)
_COLUMN_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "REFERENCES")
_APP_ROLE = "ibex_app"
_WORKER_ROLE = "ibex_worker"
_SERVICE_ROLE = "ibex_service"
_WORKER_REACHABLE_ROLES = frozenset(
    {"ibex_purge", "ibex_usage_export", "ibex_erasure", "ibex_idempotency_reconcile"}
)
_DEFINER_FUNCTIONS = (
    "ibex_core.retention_scrub_failed_tasks(timestamptz)",
    "ibex_core.retention_delete_failed_tasks(timestamptz)",
    "ibex_core.retention_delete_finalized_idempotency(timestamptz)",
)
_SERVICE_UPDATE_COLUMNS = frozenset({"args", "kwargs", "exception_message", "traceback"})
_SERVICE_SELECT_COLUMNS = frozenset(
    {"id", "failed_at", "exception_message", "traceback", "org_id"}
)
_SERVICE_TABLE_EXPECTED = {
    "SELECT": False,
    "INSERT": False,
    "UPDATE": False,
    "DELETE": True,
    "TRUNCATE": False,
    "REFERENCES": False,
    "TRIGGER": False,
}
_SERVICE_COLUMN_EXPECTED = (
    ("SELECT", _SERVICE_SELECT_COLUMNS),
    ("UPDATE", _SERVICE_UPDATE_COLUMNS),
    ("INSERT", frozenset()),
    ("REFERENCES", frozenset()),
)


async def _holds(session: AsyncSession, sql: str, **params: str) -> bool:
    return bool(await session.scalar(text(sql), params))


async def _reachable_roles(session: AsyncSession) -> list[str]:
    rows = await session.scalars(
        text(
            "WITH RECURSIVE reachable(role_oid) AS ("
            " SELECT m.roleid"
            " FROM pg_auth_members m"
            " JOIN pg_roles member_role ON member_role.oid = m.member"
            " WHERE member_role.rolname::text = CAST(:r AS text) AND m.set_option"
            " UNION"
            " SELECT m.roleid"
            " FROM pg_auth_members m"
            " JOIN reachable ON reachable.role_oid = m.member"
            " WHERE m.set_option"
            ")"
            " SELECT granted.rolname::text"
            " FROM reachable"
            " JOIN pg_roles granted ON granted.oid = reachable.role_oid"
            " ORDER BY 1"
        ),
        {"r": _WORKER_ROLE},
    )
    return list(rows.all())


async def _table_columns(session: AsyncSession) -> list[str]:
    rows = await session.scalars(
        text(
            "SELECT a.attname::text"
            " FROM pg_attribute a"
            " JOIN pg_class c ON c.oid = a.attrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'ibex_core'"
            " AND c.relname::text = CAST(:t AS text)"
            " AND a.attnum > 0 AND NOT a.attisdropped"
            " ORDER BY a.attnum"
        ),
        {"t": "failed_tasks"},
    )
    return list(rows.all())


async def _assert_role_has_no_privileges(session: AsyncSession, role: str) -> None:
    for privilege in _TABLE_PRIVILEGES:
        allowed = await _holds(session, _SQL_TABLE, r=role, p=privilege)
        assert allowed is False, f"{role} table {privilege}"
    for privilege in _COLUMN_PRIVILEGES:
        allowed = await _holds(session, _SQL_ANY_COLUMN, r=role, p=privilege)
        assert allowed is False, f"{role} column {privilege}"


async def _assert_app_insert_only(session: AsyncSession) -> None:
    for privilege in _TABLE_PRIVILEGES:
        allowed = await _holds(session, _SQL_TABLE, r=_APP_ROLE, p=privilege)
        expected = privilege == "INSERT"
        assert allowed is expected, f"{_APP_ROLE} table {privilege}"
    for privilege in _COLUMN_PRIVILEGES:
        allowed = await _holds(session, _SQL_ANY_COLUMN, r=_APP_ROLE, p=privilege)
        expected = privilege == "INSERT"
        assert allowed is expected, f"{_APP_ROLE} column {privilege}"


async def _assert_definer_functions(session: AsyncSession) -> None:
    for function in _DEFINER_FUNCTIONS:
        for role, expected in ((_WORKER_ROLE, True), (_APP_ROLE, False)):
            granted = await session.scalar(
                text("SELECT has_function_privilege(CAST(:r AS name), :f, 'EXECUTE')"),
                {"r": role, "f": function},
            )
            assert bool(granted) is expected, (role, function)
        owner = await session.scalar(
            text(
                "SELECT pg_get_userbyid(proowner)"
                " FROM pg_proc WHERE oid = CAST(:f AS regprocedure)"
            ),
            {"f": function},
        )
        assert owner == _SERVICE_ROLE, function


async def _assert_service_column(session: AsyncSession, column: str) -> None:
    for privilege, granted_columns in _SERVICE_COLUMN_EXPECTED:
        allowed = await _holds(
            session, _SQL_COLUMN, r=_SERVICE_ROLE, c=column, p=privilege
        )
        expected = column in granted_columns
        assert allowed is expected, (_SERVICE_ROLE, privilege, column)


async def _assert_service_privileges(
    session: AsyncSession, columns: list[str]
) -> None:
    for privilege in _TABLE_PRIVILEGES:
        allowed = await _holds(session, _SQL_TABLE, r=_SERVICE_ROLE, p=privilege)
        expected = _SERVICE_TABLE_EXPECTED[privilege]
        assert allowed is expected, f"{_SERVICE_ROLE} table {privilege}"
    for column in columns:
        await _assert_service_column(session, column)


async def test_failed_tasks_grants_stay_minimal(
    owner_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with owner_factory() as session:
        await _assert_app_insert_only(session)
        await _assert_role_has_no_privileges(session, _WORKER_ROLE)
        reachable = set(await _reachable_roles(session))
        assert _WORKER_REACHABLE_ROLES <= reachable
        # ibex_worker is also a SET-enabled member of ibex_app (000064); that
        # role is the one checked above as INSERT-only. Every other reachable
        # role must hold nothing at all on failed_tasks.
        for role in sorted(reachable - {_APP_ROLE}):
            await _assert_role_has_no_privileges(session, role)
        await _assert_definer_functions(session)
        await _assert_service_privileges(session, await _table_columns(session))
