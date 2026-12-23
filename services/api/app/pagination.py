"""Cursor pagination helpers for management API list endpoints."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.response_base import OperatorResponseModel

_INVALID_CURSOR_MSG = "invalid cursor"
T = TypeVar("T")


class PaginationMeta(OperatorResponseModel):
    has_more: bool
    next_cursor: str | None = Field(default=None, max_length=2048)
    prev_cursor: str | None = Field(default=None, max_length=2048)
    total_count: int | None = Field(default=None, ge=0)


class CursorPage[T](OperatorResponseModel):
    data: list[T] = Field(max_length=100)
    pagination: PaginationMeta


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    pad = "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(cursor + pad)
        data = json.loads(raw.decode("utf-8"))
    except (RecursionError, ValueError) as exc:
        raise ValueError(_INVALID_CURSOR_MSG) from exc
    if not isinstance(data, dict):
        # Prefer TypeError for wrong JSON shape (ruff TRY004); decode errors above stay ValueError.
        raise TypeError(_INVALID_CURSOR_MSG)
    return data


def cursor_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if type(value) is not str:
        raise TypeError(_INVALID_CURSOR_MSG)
    return value


def cursor_timestamp(payload: dict[str, Any]) -> datetime:
    created_at = datetime.fromisoformat(cursor_string(payload, "created_at"))
    if created_at.tzinfo is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    if created_at.utcoffset() is None:
        raise ValueError("cursor timestamp must be timezone-aware")
    return created_at.astimezone(UTC)


def cursor_uuid(payload: dict[str, Any], key: str) -> UUID:
    return UUID(cursor_string(payload, key))


def page_from_rows[T](
    rows: list[T],
    *,
    limit: int,
    next_cursor: str | None = None,
    total_count: int | None = None,
) -> CursorPage[T]:
    has_more = len(rows) > limit
    return CursorPage(
        data=rows[:limit],
        pagination=PaginationMeta(
            has_more=has_more,
            next_cursor=next_cursor if has_more else None,
            total_count=total_count,
        ),
    )


class ListQuery(BaseModel):
    cursor: str | None = None
    limit: int = Field(default=50, ge=1, le=100)
