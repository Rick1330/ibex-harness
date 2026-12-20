"""Integration: privacy list pagination keyset predicates and cursor binds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import session_with_org
from app.pagination import encode_cursor
from app.services import capture_policies as capture_svc
from app.services import legal_holds as hold_svc

pytestmark = pytest.mark.integration

_BASE = datetime(2026, 9, 16, 12, 0, 0, tzinfo=UTC)
_BEFORE = _BASE - timedelta(hours=1)
_AFTER = _BASE + timedelta(hours=1)

_CAPTURE_TIE_LOW = UUID(int=5)
_CAPTURE_TIE_HIGH = UUID(int=9)
_CAPTURE_LATER = UUID(int=1)
_CAPTURE_PRIORITY_TWO = UUID(int=15)
_CAPTURE_ORG_B = UUID(int=255)

_HOLD_ACTIVE_A = UUID(int=201)
_HOLD_CLEARED_A = UUID(int=202)
_HOLD_ACTIVE_B = UUID(int=203)


@dataclass(frozen=True)
class _CaptureRow:
    policy_id: UUID
    org_id: UUID
    priority: int
    created_at: datetime


@dataclass(frozen=True)
class _HoldRow:
    hold_id: UUID
    org_id: UUID
    created_at: datetime
    cleared: bool


async def _insert_org(admin: AsyncSession, org_id: UUID, label: str) -> None:
    await admin.execute(
        text(
            "INSERT INTO ibex_core.organizations (id, name, slug) "
            "VALUES (CAST(:id AS uuid), :name, :slug)"
        ),
        {
            "id": str(org_id),
            "name": f"Privacy Pagination {label}",
            "slug": f"privacy-pagination-{org_id.hex}",
        },
    )


async def _insert_capture_policy(admin: AsyncSession, row: _CaptureRow) -> None:
    await admin.execute(
        text(
            """
            INSERT INTO ibex_core.org_capture_policies (
                id, org_id, agent_id, mode, priority, created_at, updated_at
            ) VALUES (
                CAST(:id AS uuid), CAST(:org_id AS uuid), CAST(:agent_id AS uuid),
                'metadata_only', :priority, CAST(:created_at AS timestamptz),
                CAST(:updated_at AS timestamptz)
            )
            """
        ),
        {
            "id": str(row.policy_id),
            "org_id": str(row.org_id),
            "agent_id": str(uuid4()),
            "priority": row.priority,
            "created_at": row.created_at,
            "updated_at": row.created_at,
        },
    )


async def _insert_legal_hold(admin: AsyncSession, row: _HoldRow) -> None:
    cleared_at = row.created_at + timedelta(minutes=1) if row.cleared else None
    await admin.execute(
        text(
            """
            INSERT INTO ibex_core.legal_holds (
                id, org_id, scope, reason, set_by, cleared_by, created_at, cleared_at
            ) VALUES (
                CAST(:id AS uuid), CAST(:org_id AS uuid), 'org', 'pagination hold',
                CAST(:set_by AS uuid), CAST(:cleared_by AS uuid),
                CAST(:created_at AS timestamptz), CAST(:cleared_at AS timestamptz)
            )
            """
        ),
        {
            "id": str(row.hold_id),
            "org_id": str(row.org_id),
            "set_by": str(uuid4()),
            "cleared_by": str(uuid4()) if row.cleared else None,
            "created_at": row.created_at,
            "cleared_at": cleared_at,
        },
    )


async def _seed_fixture(
    session_factory: async_sessionmaker[AsyncSession], org_a: UUID, org_b: UUID
) -> None:
    capture_rows = (
        _CaptureRow(_CAPTURE_TIE_LOW, org_a, 1, _BASE),
        _CaptureRow(_CAPTURE_TIE_HIGH, org_a, 1, _BASE),
        _CaptureRow(_CAPTURE_LATER, org_a, 1, _AFTER),
        _CaptureRow(_CAPTURE_PRIORITY_TWO, org_a, 2, _BEFORE),
        _CaptureRow(_CAPTURE_ORG_B, org_b, 0, _BEFORE),
    )
    hold_rows = (
        _HoldRow(_HOLD_ACTIVE_A, org_a, _BASE, False),
        _HoldRow(_HOLD_CLEARED_A, org_a, _AFTER, True),
        _HoldRow(_HOLD_ACTIVE_B, org_b, _BEFORE, False),
    )
    async with session_factory() as admin, admin.begin():
        await _insert_org(admin, org_a, "A")
        await _insert_org(admin, org_b, "B")
        for row in capture_rows:
            await _insert_capture_policy(admin, row)
        for row in hold_rows:
            await _insert_legal_hold(admin, row)


async def _cleanup(
    session_factory: async_sessionmaker[AsyncSession], org_a: UUID, org_b: UUID
) -> None:
    targets = {"a": str(org_a), "b": str(org_b)}
    async with session_factory() as cleanup, cleanup.begin():
        for statement in (
            (
                "DELETE FROM ibex_core.legal_holds "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            (
                "DELETE FROM ibex_core.org_capture_policies "
                "WHERE org_id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
            (
                "DELETE FROM ibex_core.organizations "
                "WHERE id IN (CAST(:a AS uuid), CAST(:b AS uuid))"
            ),
        ):
            await cleanup.execute(text(statement), targets)


@pytest.mark.asyncio
async def test_capture_policy_pagination_walks_keyset_pages_within_tenant(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_a, org_b = uuid4(), uuid4()
    expected = [
        _CAPTURE_TIE_LOW,
        _CAPTURE_TIE_HIGH,
        _CAPTURE_LATER,
        _CAPTURE_PRIORITY_TWO,
    ]
    try:
        await _seed_fixture(session_factory, org_a, org_b)

        async with session_with_org(session_factory, str(org_a)) as session:
            first = await capture_svc.list_policies_paginated(session, org_a, limit=2)
            assert [policy.id for policy in first.data] == expected[:2]
            assert first.pagination.has_more is True
            assert first.pagination.next_cursor is not None

            second = await capture_svc.list_policies_paginated(
                session,
                org_a,
                cursor=first.pagination.next_cursor,
                limit=2,
            )
            assert [policy.id for policy in second.data] == expected[2:]
            assert second.pagination.has_more is False
            assert second.pagination.next_cursor is None

            # limit=1 forces the id > tie-break branch between equal sort keys.
            seen: list[UUID] = []
            cursor: str | None = None
            for index, expected_id in enumerate(expected):
                page = await capture_svc.list_policies_paginated(
                    session, org_a, cursor=cursor, limit=1
                )
                assert [policy.id for policy in page.data] == [expected_id]
                seen.append(expected_id)
                has_more = index < len(expected) - 1
                assert page.pagination.has_more is has_more
                cursor = page.pagination.next_cursor
                assert (cursor is not None) == has_more
            assert seen == expected
            assert len(set(seen)) == len(expected)

        async with session_with_org(session_factory, str(org_b)) as session:
            other = await capture_svc.list_policies_paginated(session, org_b, limit=2)
        assert [policy.id for policy in other.data] == [_CAPTURE_ORG_B]
        assert other.pagination.has_more is False
        assert other.pagination.next_cursor is None
    finally:
        await _cleanup(session_factory, org_a, org_b)


@pytest.mark.asyncio
async def test_legal_hold_pagination_handles_cursor_and_active_tenant_scope(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    org_a, org_b = uuid4(), uuid4()
    try:
        await _seed_fixture(session_factory, org_a, org_b)

        async with session_with_org(session_factory, str(org_a)) as session:
            page = await hold_svc.list_active_holds_paginated(session, org_a)
            assert [hold.id for hold in page.data] == [_HOLD_ACTIVE_A]
            assert page.pagination.has_more is False
            assert page.pagination.next_cursor is None

            active = page.data[0]
            cursor = encode_cursor(
                {"created_at": active.created_at.isoformat(), "id": str(active.id)}
            )
            after = await hold_svc.list_active_holds_paginated(session, org_a, cursor=cursor)
            assert after.data == []
            assert after.pagination.has_more is False
            assert after.pagination.next_cursor is None

        async with session_with_org(session_factory, str(org_b)) as session:
            other = await hold_svc.list_active_holds_paginated(session, org_b)
        assert [hold.id for hold in other.data] == [_HOLD_ACTIVE_B]
        assert other.pagination.has_more is False
        assert other.pagination.next_cursor is None
    finally:
        await _cleanup(session_factory, org_a, org_b)
