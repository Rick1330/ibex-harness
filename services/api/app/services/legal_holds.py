"""Legal hold persistence (4.P.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import NoReturn
from uuid import UUID

from apierror_py import (
    LEGAL_HOLD_SCOPE_CONFLICT,
    NOT_FOUND,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ApiError
from app.pagination import (
    CursorPage,
    cursor_timestamp,
    cursor_uuid,
    decode_cursor,
    encode_cursor,
    page_from_rows,
)
from app.schemas.legal_holds import LegalHoldCreate, LegalHoldResponse

_NOT_FOUND = "Legal hold not found"
_SCOPE_UNIQUE = "legal_holds_one_active_per_scope"
# The advisory key the retention sweep holds in shared mode (migration
# 000084, ibex_core.retention_sweep_lock_shared). Keep both literals in sync.
RETENTION_SWEEP_LOCK_KEY = "ibex_core.retention_sweep"
# Bounded wait for the advisory locks below: a retention sweep can hold the
# shared key for a long transaction, and a hold request must fail fast with
# 503 instead of blocking the API. Static SQL on purpose -- no interpolation.
HOLD_LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '5s'"
# PostgreSQL lock_not_available, raised when the wait above expires.
_LOCK_NOT_AVAILABLE = "55P03"

_LIST_ACTIVE_HOLDS_PAGINATED_SQL = """
SELECT id, org_id, scope, reason, set_by, cleared_by, created_at, cleared_at
FROM ibex_core.legal_holds
WHERE org_id = CAST(:org_id AS uuid)
  AND cleared_at IS NULL
  AND (
    CAST(:cursor_created_at AS timestamptz) IS NULL
    OR created_at < CAST(:cursor_created_at AS timestamptz)
    OR (
      created_at = CAST(:cursor_created_at AS timestamptz)
      AND id < CAST(:cursor_id AS uuid)
    )
  )
ORDER BY created_at DESC, id DESC
LIMIT :limit
"""


@dataclass(frozen=True, slots=True)
class _ListCursor:
    created_at: datetime
    hold_id: UUID


def _row(r) -> LegalHoldResponse:
    return LegalHoldResponse(
        id=r["id"],
        org_id=r["org_id"],
        scope=r["scope"],
        reason=r["reason"],
        set_by=r["set_by"],
        cleared_by=r["cleared_by"],
        created_at=r["created_at"],
        cleared_at=r["cleared_at"],
    )


def _constraint_name(exc: IntegrityError) -> str:
    orig = getattr(exc, "orig", None)
    name = getattr(orig, "constraint_name", None)
    if name:
        return str(name)
    diag = getattr(orig, "diag", None)
    if diag is not None:
        diag_name = getattr(diag, "constraint_name", None)
        if diag_name:
            return str(diag_name)
    return str(orig or exc)


def _is_scope_conflict(exc: IntegrityError) -> bool:
    name = _constraint_name(exc)
    return name == _SCOPE_UNIQUE or _SCOPE_UNIQUE in name


def _reraise_hold_unique_violation(exc: IntegrityError) -> NoReturn:
    """Map active-scope unique violations to LEGAL_HOLD_SCOPE_CONFLICT; re-raise others."""
    if _is_scope_conflict(exc):
        raise ApiError(
            code=LEGAL_HOLD_SCOPE_CONFLICT,
            message="Active legal hold already exists for scope",
        ) from exc
    raise exc


def _sqlstate(exc: DBAPIError) -> str | None:
    state = getattr(getattr(exc, "orig", None), "sqlstate", None)
    return str(state) if state else None


def _reraise_hold_db_error(exc: DBAPIError) -> NoReturn:
    """Map an advisory-lock timeout to 503 SERVICE_DEGRADED; re-raise others."""
    if _sqlstate(exc) == _LOCK_NOT_AVAILABLE:
        raise ApiError(
            code=SERVICE_DEGRADED,
            message="Legal hold is busy; retry",
        ) from exc
    raise exc


def _parse_list_cursor(cursor: str | None) -> _ListCursor | None:
    if not cursor:
        return None
    try:
        payload = decode_cursor(cursor) or {}
        return _ListCursor(
            created_at=cursor_timestamp(payload),
            hold_id=cursor_uuid(payload, "id"),
        )
    except (OverflowError, TypeError, ValueError) as exc:
        raise ApiError(code=VALIDATION_ERROR, message="Invalid cursor") from exc


def _list_params(org_id: UUID, cursor: _ListCursor | None, limit: int) -> dict[str, object]:
    return {
        "org_id": str(org_id),
        "cursor_created_at": cursor.created_at if cursor else None,
        "cursor_id": str(cursor.hold_id) if cursor else None,
        "limit": limit + 1,
    }


def _next_cursor(rows: list[LegalHoldResponse], limit: int) -> str | None:
    if len(rows) <= limit:
        return None
    last = rows[limit - 1]
    return encode_cursor(
        {
            "created_at": last.created_at.isoformat(),
            "id": str(last.id),
        }
    )


async def list_active_holds(
    session: AsyncSession, org_id: UUID
) -> list[LegalHoldResponse]:
    result = await session.execute(
        text(
            """
            SELECT id, org_id, scope, reason, set_by, cleared_by, created_at, cleared_at
            FROM ibex_core.legal_holds
            WHERE org_id = :org_id AND cleared_at IS NULL
            ORDER BY created_at DESC
            """
        ),
        {"org_id": str(org_id)},
    )
    return [_row(m) for m in result.mappings().all()]


async def list_active_holds_paginated(
    session: AsyncSession,
    org_id: UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
) -> CursorPage[LegalHoldResponse]:
    list_cursor = _parse_list_cursor(cursor)
    result = await session.execute(
        text(_LIST_ACTIVE_HOLDS_PAGINATED_SQL),
        _list_params(org_id, list_cursor, limit),
    )
    rows = [_row(m) for m in result.mappings().all()]
    return page_from_rows(rows, limit=limit, next_cursor=_next_cursor(rows, limit))


async def set_hold(
    session: AsyncSession,
    org_id: UUID,
    body: LegalHoldCreate,
    *,
    set_by: UUID,
) -> LegalHoldResponse:
    if not set_by:
        raise ApiError(code=VALIDATION_ERROR, message="User-scoped token required")
    try:
        row = await _insert_hold(session, org_id, body, set_by=set_by)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        _reraise_hold_unique_violation(exc)
    except DBAPIError as exc:
        await session.rollback()
        _reraise_hold_db_error(exc)
    return _row(row)


async def _insert_hold(
    session: AsyncSession,
    org_id: UUID,
    body: LegalHoldCreate,
    *,
    set_by: UUID,
):
    # Bound every wait below: a retention sweep holding the shared key must
    # surface as 503, not as an unbounded request.
    await session.execute(text(HOLD_LOCK_TIMEOUT_SQL))
    # Serialize with the retention sweep first: its functions take this key in
    # shared mode, so a hold cannot commit while a sweep statement that would
    # miss it is running. A hold committed before the sweep starts is visible
    # to it.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": RETENTION_SWEEP_LOCK_KEY},
    )
    # Same advisory key as org-deletion hold checks (serialize create vs purge).
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(CAST(:org_id AS text)))"),
        {"org_id": str(org_id)},
    )
    result = await session.execute(
        text(
            """
            INSERT INTO ibex_core.legal_holds (org_id, scope, reason, set_by)
            VALUES (:org_id, :scope, :reason, :set_by)
            RETURNING id, org_id, scope, reason, set_by, cleared_by, created_at, cleared_at
            """
        ),
        {
            "org_id": str(org_id),
            "scope": body.scope,
            "reason": body.reason,
            "set_by": str(set_by),
        },
    )
    row = result.mappings().first()
    if row is None:
        raise ApiError(code=VALIDATION_ERROR, message="Legal hold insert returned no row")
    return row


async def clear_hold(
    session: AsyncSession,
    org_id: UUID,
    hold_id: UUID,
    *,
    cleared_by: UUID,
) -> LegalHoldResponse:
    result = await session.execute(
        text(
            """
            UPDATE ibex_core.legal_holds
            SET cleared_at = NOW(), cleared_by = :cleared_by
            WHERE id = :hold_id AND org_id = :org_id AND cleared_at IS NULL
            RETURNING id, org_id, scope, reason, set_by, cleared_by, created_at, cleared_at
            """
        ),
        {
            "hold_id": str(hold_id),
            "org_id": str(org_id),
            "cleared_by": str(cleared_by),
        },
    )
    row = result.mappings().first()
    if row is None:
        raise ApiError(code=NOT_FOUND, message=_NOT_FOUND)
    await session.commit()
    return _row(row)
