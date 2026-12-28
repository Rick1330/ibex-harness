"""Legal-hold fixtures for the retention PostgreSQL tests.

Kept out of the test module so each test file stays inside the CodeScene
file-size threshold, following ``usage_export_postgres_support``.
"""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _sql(statement: str):
    return text(  # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        statement
    )


async def seed_legal_hold(
    factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> UUID:
    """Insert one active org-scoped hold and return its id."""
    hold_id = uuid4()
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                "INSERT INTO ibex_core.legal_holds (id, org_id, reason, set_by) "
                "VALUES (:id, :org_id, :reason, :set_by)"
            ),
            {
                "id": hold_id,
                "org_id": org_id,
                "reason": "retention integration test",
                "set_by": uuid4(),
            },
        )
    return hold_id


async def clear_legal_hold(
    factory: async_sessionmaker[AsyncSession], hold_id: UUID
) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            _sql(
                "UPDATE ibex_core.legal_holds "
                "SET cleared_at = NOW(), cleared_by = :cleared_by WHERE id = :id"
            ),
            {"id": hold_id, "cleared_by": uuid4()},
        )


async def delete_legal_hold(
    factory: async_sessionmaker[AsyncSession], hold_id: UUID
) -> None:
    async with factory() as session, session.begin():
        await session.execute(
            _sql("DELETE FROM ibex_core.legal_holds WHERE id = :id"), {"id": hold_id}
        )
