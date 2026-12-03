"""Shared builders for the operator timeseries unit tests.

Window, row and fake-transport helpers live here so each split test module
imports one definition instead of duplicating it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.schemas.operator_timeseries import OperatorTimeseriesQuery
from app.services import operator_timeseries as ts

_NOW = datetime(2026, 12, 2, tzinfo=UTC)


def _query(
    *,
    metric: str = "runs",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    bucket: str | None = None,
) -> OperatorTimeseriesQuery:
    return OperatorTimeseriesQuery(
        metric=metric,  # type: ignore[arg-type]
        date_from=date_from,
        date_to=date_to,
        bucket=bucket,  # type: ignore[arg-type]
    )


def _window(
    *,
    metric: str = "runs",
    span: timedelta = timedelta(hours=24),
    bucket: str | None = None,
) -> ts.ResolvedWindow:
    return ts.resolve_window(
        _query(metric=metric, date_to=_NOW, date_from=_NOW - span, bucket=bucket),
        now=_NOW,
    )


def _row_at(moment: datetime, **values: Any) -> dict[str, Any]:
    """One ClickHouse JSONEachRow mapping keyed to the bucket holding ``moment``."""
    return {"bucket_epoch": str(int(moment.timestamp())), **values}


def _fake_clickhouse(
    status: int, body: str
) -> Callable[..., Awaitable[tuple[int, str]]]:
    """A ``post_clickhouse_sql`` stand-in that returns one fixed transport reply."""

    async def _reply(*_args: Any, **_kwargs: Any) -> tuple[int, str]:
        return status, body

    return _reply
