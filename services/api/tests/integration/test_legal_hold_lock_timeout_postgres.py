"""Integration: legal-hold creation blocked by the retention-sweep lock -> 503."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from apierror_py import SERVICE_DEGRADED
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_with_org
from app.errors import ApiError
from app.schemas.legal_holds import LegalHoldCreate
from app.services import legal_holds as hold_svc

pytestmark = pytest.mark.integration

_SWEEP_LOCK_SQL = "SELECT pg_advisory_lock(hashtext(:key))"
_SWEEP_UNLOCK_SQL = "SELECT pg_advisory_unlock(hashtext(:key))"
_FAST_LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '100ms'"
_EXPECTED_DEFAULT_TIMEOUT_SQL = "SET LOCAL lock_timeout = '5s'"


def test_hold_lock_timeout_default_is_five_seconds() -> None:
    """Pin the production wait bound the integration test shortens."""
    assert hold_svc.HOLD_LOCK_TIMEOUT_SQL == _EXPECTED_DEFAULT_TIMEOUT_SQL


async def _insert_org(
    session_factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    async with session_factory() as admin, admin.begin():
        await admin.execute(
            text(
                "INSERT INTO ibex_core.organizations (id, name, slug) "
                "VALUES (CAST(:id AS uuid), :name, :slug)"
            ),
            {
                "id": str(org_id),
                "name": "Legal Hold Lock Timeout",
                "slug": f"legal-hold-lock-{org_id.hex}",
            },
        )


async def _cleanup(
    session_factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    async with session_factory() as cleanup, cleanup.begin():
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.legal_holds "
                "WHERE org_id = CAST(:org_id AS uuid)"
            ),
            {"org_id": str(org_id)},
        )
        await cleanup.execute(
            text(
                "DELETE FROM ibex_core.organizations "
                "WHERE id = CAST(:org_id AS uuid)"
            ),
            {"org_id": str(org_id)},
        )


async def _take_sweep_lock(holder: AsyncSession) -> None:
    await holder.execute(
        text(_SWEEP_LOCK_SQL), {"key": hold_svc.RETENTION_SWEEP_LOCK_KEY}
    )


async def _release_sweep_lock(holder: AsyncSession) -> None:
    await holder.execute(
        text(_SWEEP_UNLOCK_SQL), {"key": hold_svc.RETENTION_SWEEP_LOCK_KEY}
    )
    await holder.rollback()


async def _assert_hold_count(
    session_factory: async_sessionmaker[AsyncSession], org_id: UUID, expected: int
) -> None:
    async with session_factory() as admin:
        result = await admin.execute(
            text(
                "SELECT count(*) FROM ibex_core.legal_holds "
                "WHERE org_id = CAST(:org_id AS uuid)"
            ),
            {"org_id": str(org_id)},
        )
        assert result.scalar_one() == expected


async def _assert_set_hold_degrades(
    session_factory: async_sessionmaker[AsyncSession], org_id: UUID
) -> None:
    async with session_with_org(session_factory, str(org_id)) as session:
        with pytest.raises(ApiError) as ei:
            await hold_svc.set_hold(
                session,
                org_id,
                LegalHoldCreate(reason="lock timeout probe"),
                set_by=uuid4(),
            )
    assert ei.value.code == SERVICE_DEGRADED
    assert ei.value.message == "Legal hold is busy; retry"


@pytest.mark.asyncio
async def test_set_hold_blocked_by_sweep_lock_degrades_to_503(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hold_svc, "HOLD_LOCK_TIMEOUT_SQL", _FAST_LOCK_TIMEOUT_SQL)
    org_id = uuid4()
    try:
        await _insert_org(session_factory, org_id)
        async with session_factory() as holder:
            await _take_sweep_lock(holder)
            try:
                await _assert_set_hold_degrades(session_factory, org_id)
            finally:
                await _release_sweep_lock(holder)
        await _assert_hold_count(session_factory, org_id, 0)
    finally:
        await _cleanup(session_factory, org_id)
