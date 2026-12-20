"""Org capture-policy persistence (4.P.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from apierror_py import CAPTURE_POLICY_CONFLICT, NOT_FOUND, VALIDATION_ERROR
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError
from app.pagination import CursorPage, decode_cursor, encode_cursor, page_from_rows
from app.schemas.capture_policies import (
    CapturePolicyCreate,
    CapturePolicyPatch,
    CapturePolicyResponse,
)

_NOT_FOUND = "Capture policy not found"
_DEFAULT_MODE = "metadata_only"
_PG_INT32_MIN = -(2**31)
_PG_INT32_MAX = 2**31 - 1

_LIST_POLICIES_SQL = """
SELECT id, org_id, agent_id, mode, priority, created_at, updated_at
FROM ibex_core.org_capture_policies
WHERE org_id = CAST(:org_id AS uuid)
  AND (
    CAST(:cursor_priority AS integer) IS NULL
    OR priority > CAST(:cursor_priority AS integer)
    OR (
      priority = CAST(:cursor_priority AS integer)
      AND created_at > CAST(:cursor_created_at AS timestamptz)
    )
    OR (
      priority = CAST(:cursor_priority AS integer)
      AND created_at = CAST(:cursor_created_at AS timestamptz)
      AND id > CAST(:cursor_id AS uuid)
    )
  )
ORDER BY priority ASC, created_at ASC, id ASC
LIMIT :limit
"""


@dataclass(frozen=True, slots=True)
class _ListCursor:
    priority: int
    created_at: datetime
    policy_id: UUID


def _row(r) -> CapturePolicyResponse:
    return CapturePolicyResponse(
        id=r["id"],
        org_id=r["org_id"],
        agent_id=r["agent_id"],
        mode=r["mode"],
        priority=r["priority"],
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )


def _cursor_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if type(value) is not str:
        raise TypeError("invalid cursor")
    return value


def _cursor_priority(payload: dict[str, Any]) -> int:
    priority = payload.get("priority")
    if type(priority) is not int:
        raise TypeError("invalid cursor")
    if priority < _PG_INT32_MIN:
        raise ValueError("cursor priority out of range")
    if priority > _PG_INT32_MAX:
        raise ValueError("cursor priority out of range")
    return priority


def _cursor_timestamp(payload: dict[str, Any]) -> datetime:
    created_at = datetime.fromisoformat(_cursor_string(payload, "created_at"))
    if created_at.tzinfo is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    if created_at.utcoffset() is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    return created_at.astimezone(UTC)


def _cursor_uuid(payload: dict[str, Any], key: str) -> UUID:
    return UUID(_cursor_string(payload, key))


def _parse_list_cursor(cursor: str | None) -> _ListCursor | None:
    if not cursor:
        return None
    try:
        payload = decode_cursor(cursor) or {}
        return _ListCursor(
            priority=_cursor_priority(payload),
            created_at=_cursor_timestamp(payload),
            policy_id=_cursor_uuid(payload, "id"),
        )
    except (OverflowError, TypeError, ValueError) as exc:
        raise ApiError(code=VALIDATION_ERROR, message="Invalid cursor") from exc


def _list_params(org_id: UUID, cursor: _ListCursor | None, limit: int) -> dict[str, object]:
    return {
        "org_id": str(org_id),
        "cursor_priority": cursor.priority if cursor else None,
        "cursor_created_at": cursor.created_at if cursor else None,
        "cursor_id": str(cursor.policy_id) if cursor else None,
        "limit": limit + 1,
    }


def _next_cursor(rows: list[CapturePolicyResponse], limit: int) -> str | None:
    if len(rows) <= limit:
        return None
    last = rows[limit - 1]
    return encode_cursor(
        {
            "priority": last.priority,
            "created_at": last.created_at.isoformat(),
            "id": str(last.id),
        }
    )


async def list_policies(
    session: AsyncSession,
    org_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
) -> CursorPage[CapturePolicyResponse]:
    list_cursor = _parse_list_cursor(cursor)
    result = await session.execute(
        text(_LIST_POLICIES_SQL),
        _list_params(org_id, list_cursor, limit),
    )
    rows = [_row(m) for m in result.mappings().all()]
    return page_from_rows(rows, limit=limit, next_cursor=_next_cursor(rows, limit))


async def resolve_mode(
    session: AsyncSession, org_id: UUID, agent_id: UUID | None = None
) -> str:
    result = await session.execute(
        text(
            """
            SELECT mode FROM ibex_core.org_capture_policies
            WHERE org_id = :org_id
              AND (
                    (:agent_id IS NULL AND agent_id IS NULL)
                 OR (agent_id IS NOT DISTINCT FROM CAST(:agent_id AS uuid))
                 OR agent_id IS NULL
              )
            ORDER BY
                CASE WHEN agent_id IS NOT NULL THEN 0 ELSE 1 END,
                priority ASC
            LIMIT 1
            """
        ),
        {
            "org_id": str(org_id),
            "agent_id": str(agent_id) if agent_id else None,
        },
    )
    row = result.first()
    return str(row[0]) if row else _DEFAULT_MODE


async def create_policy(
    session: AsyncSession, org_id: UUID, body: CapturePolicyCreate
) -> CapturePolicyResponse:
    try:
        result = await session.execute(
            text(
                """
                INSERT INTO ibex_core.org_capture_policies (org_id, agent_id, mode, priority)
                VALUES (:org_id, :agent_id, :mode, :priority)
                RETURNING id, org_id, agent_id, mode, priority, created_at, updated_at
                """
            ),
            {
                "org_id": str(org_id),
                "agent_id": str(body.agent_id) if body.agent_id else None,
                "mode": body.mode,
                "priority": body.priority,
            },
        )
    except Exception as exc:
        if "org_capture_policies_org_agent_unique" in str(exc):
            raise ApiError(code=CAPTURE_POLICY_CONFLICT, message="Capture policy already exists") from exc
        raise
    row = result.mappings().first()
    if row is None:
        raise ApiError(code=CAPTURE_POLICY_CONFLICT, message="Capture policy insert returned no row")
    await session.commit()
    return _row(row)


async def patch_policy(
    session: AsyncSession, org_id: UUID, policy_id: UUID, body: CapturePolicyPatch
) -> CapturePolicyResponse:
    current = await get_policy(session, org_id, policy_id)
    mode = body.mode if body.mode is not None else current.mode
    priority = body.priority if body.priority is not None else current.priority
    result = await session.execute(
        text(
            """
            UPDATE ibex_core.org_capture_policies
            SET mode = :mode, priority = :priority
            WHERE id = :id AND org_id = :org_id
            RETURNING id, org_id, agent_id, mode, priority, created_at, updated_at
            """
        ),
        {
            "id": str(policy_id),
            "org_id": str(org_id),
            "mode": mode,
            "priority": priority,
        },
    )
    row = result.mappings().first()
    if row is None:
        raise ApiError(code=NOT_FOUND, message=_NOT_FOUND)
    await session.commit()
    return _row(row)


async def get_policy(
    session: AsyncSession, org_id: UUID, policy_id: UUID
) -> CapturePolicyResponse:
    result = await session.execute(
        text(
            """
            SELECT id, org_id, agent_id, mode, priority, created_at, updated_at
            FROM ibex_core.org_capture_policies
            WHERE id = :id AND org_id = :org_id
            """
        ),
        {"id": str(policy_id), "org_id": str(org_id)},
    )
    row = result.mappings().first()
    if row is None:
        raise ApiError(code=NOT_FOUND, message=_NOT_FOUND)
    return _row(row)


async def delete_policy(session: AsyncSession, org_id: UUID, policy_id: UUID) -> None:
    result = await session.execute(
        text(
            """
            DELETE FROM ibex_core.org_capture_policies
            WHERE id = :id AND org_id = :org_id
            RETURNING id
            """
        ),
        {"id": str(policy_id), "org_id": str(org_id)},
    )
    if result.first() is None:
        raise ApiError(code=NOT_FOUND, message=_NOT_FOUND)
    await session.commit()
