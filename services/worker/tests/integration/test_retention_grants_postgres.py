"""P1-21: the retention guarantee is grant-based, so assert the grants.

``failed_tasks`` has no RLS (``org_id`` is nullable), so the only thing that
keeps a task from reading or deleting every tenant's dead letters directly is
the privilege set: ``ibex_app`` may only INSERT, ``ibex_worker`` may only
EXECUTE the definer functions, and ``ibex_service`` reaches the columns the
definers need. A stray GRANT must fail here, not go unnoticed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

pytestmark = pytest.mark.integration


async def test_failed_tasks_grants_stay_minimal(
    owner_factory: async_sessionmaker,
) -> None:
    """P1-21: the retention guarantee is grant-based, so assert the grants.

    ``failed_tasks`` has no RLS (``org_id`` is nullable), so the only thing that
    keeps a task from reading or deleting every tenant's dead letters directly is
    the privilege set: ``ibex_app`` may only INSERT, ``ibex_worker`` may only
    EXECUTE the definer functions, and ``ibex_service`` reaches the columns the
    definers need. A stray GRANT must fail here, not go unnoticed.
    """
    app_privileges = ("SELECT", "INSERT", "UPDATE", "DELETE")
    worker_privileges = ("SELECT", "INSERT", "UPDATE", "DELETE")
    service_columns = ("args", "kwargs", "exception_message", "traceback")
    async with owner_factory() as session:
        for privilege in app_privileges:
            allowed = await session.scalar(
                text("SELECT has_table_privilege('ibex_app', 'ibex_core.failed_tasks', :p)"),
                {"p": privilege},
            )
            assert allowed is (privilege == "INSERT"), f"ibex_app {privilege}"
        for privilege in worker_privileges:
            allowed = await session.scalar(
                text("SELECT has_table_privilege('ibex_worker', 'ibex_core.failed_tasks', :p)"),
                {"p": privilege},
            )
            assert allowed is False, f"ibex_worker {privilege}"
        for function in (
            "ibex_core.retention_scrub_failed_tasks(timestamptz)",
            "ibex_core.retention_delete_failed_tasks(timestamptz)",
            "ibex_core.retention_delete_finalized_idempotency(timestamptz)",
        ):
            worker_execute = await session.scalar(
                text("SELECT has_function_privilege('ibex_worker', :f, 'EXECUTE')"),
                {"f": function},
            )
            assert worker_execute is True, function
            app_execute = await session.scalar(
                text("SELECT has_function_privilege('ibex_app', :f, 'EXECUTE')"),
                {"f": function},
            )
            assert app_execute is False, function
            owner = await session.scalar(
                text("SELECT pg_get_userbyid(proowner) FROM pg_proc WHERE oid = CAST(:f AS regprocedure)"),
                {"f": function},
            )
            assert owner == "ibex_service", function
        for column in service_columns:
            allowed = await session.scalar(
                text("SELECT has_column_privilege('ibex_service', 'ibex_core.failed_tasks', :c, 'UPDATE')"),
                {"c": column},
            )
            assert allowed is True, column
