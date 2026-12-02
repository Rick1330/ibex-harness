"""Tenant-scoped ClickHouse timeseries for the operator read plane.

ClickHouse has no row-level security, so every statement binds ``org_id`` as a
typed literal and the service refuses to run without one. A query failure is a
503, never an empty series: an empty chart must mean "read, found none".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from apierror_py import SERVICE_DEGRADED, VALIDATION_ERROR

from app.errors import ApiError
from app.schemas.operator_timeseries import (
    OperatorTimeseriesPoint,
    OperatorTimeseriesQuery,
    OperatorTimeseriesResponse,
    OperatorTimeseriesSeries,
    TimeseriesBucket,
    TimeseriesMetric,
    TimeseriesUnit,
)
from app.services.clickhouse_http import (
    parse_clickhouse_rows,
    post_clickhouse_sql,
    require_clickhouse_dsn,
)

_DEFAULT_RANGE = timedelta(hours=24)
_MAX_RANGE = timedelta(days=90)
_RETENTION = timedelta(days=90)
_MAX_POINTS = 750
_CLICKHOUSE_TIMEOUT_SECONDS = 5.0  # must exceed the statement's max_execution_time
_MAX_EXECUTION_SECONDS = 3
_TIMESERIES_UNAVAILABLE = "Timeseries data is temporarily unavailable"
_TIMESERIES_UNCONFIGURED = "Timeseries unavailable: ClickHouse is not configured"
# Frozen predicate: is_complete is not an error signal, and status_code = 0 with
# an empty error_code is not an error either.
_ERRORS_PREDICATE = "status_code >= 400 OR error_code != ''"

_BUCKET_WIDTHS: dict[TimeseriesBucket, timedelta] = {
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "1d": timedelta(days=1),
}
_BUCKET_ORDER: tuple[TimeseriesBucket, ...] = ("15m", "1h", "6h", "1d")
_SQL_INTERVALS: dict[TimeseriesBucket, str] = {
    "15m": "INTERVAL 15 MINUTE",
    "1h": "INTERVAL 1 HOUR",
    "6h": "INTERVAL 6 HOUR",
    "1d": "INTERVAL 1 DAY",
}


@dataclass(frozen=True, slots=True)
class _SeriesSpec:
    key: str
    label: str
    unit: TimeseriesUnit
    percentile: bool


_SERIES_SPECS: dict[TimeseriesMetric, tuple[_SeriesSpec, ...]] = {
    "runs": (
        _SeriesSpec(key="runs", label="Runs", unit="runs", percentile=False),
        _SeriesSpec(key="errors", label="Errors", unit="count", percentile=False),
    ),
    "latency": (
        _SeriesSpec(key="latency_p50", label="Latency p50", unit="ms", percentile=True),
        _SeriesSpec(key="latency_p95", label="Latency p95", unit="ms", percentile=True),
    ),
    "sessions": (
        _SeriesSpec(key="sessions", label="Sessions", unit="count", percentile=False),
    ),
}

_SQL_SELECTS: dict[TimeseriesMetric, str] = {
    "runs": (
        "count() AS runs,\n"
        f"  countIf({_ERRORS_PREDICATE}) AS errors,\n"
        "  count() AS n"
    ),
    "latency": (
        "quantileTDigest(0.5)(total_latency_ms) AS latency_p50,\n"
        "  quantileTDigest(0.95)(total_latency_ms) AS latency_p95,\n"
        "  count() AS n"
    ),
    "sessions": "uniqExact(session_id) AS sessions,\n  count() AS n",
}


@dataclass(frozen=True, slots=True)
class ResolvedWindow:
    """Validated read window and the effective bucket after widening."""

    range_from: datetime
    range_to: datetime
    grid_end: datetime
    observed_at: datetime
    bucket: TimeseriesBucket
    sampled: bool
    sample_reason: str | None
    covers_from: datetime


def _require_org_id(org_id: UUID) -> None:
    if org_id is None:
        raise ApiError(code=VALIDATION_ERROR, message="org_id is required")


def _normalize(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ApiError(
            code=VALIDATION_ERROR,
            message="Timeseries time range must include a timezone",
        )
    return moment.astimezone(UTC)


def _validate_range(range_from: datetime, range_to: datetime) -> None:
    if range_to <= range_from:
        raise ApiError(code=VALIDATION_ERROR, message="Invalid timeseries time range")
    if range_to - range_from > _MAX_RANGE:
        raise ApiError(
            code=VALIDATION_ERROR,
            message="Timeseries time range exceeds maximum of 90 days",
        )


def _default_bucket(span: timedelta) -> TimeseriesBucket:
    if span <= timedelta(hours=24):
        return "15m"
    if span <= timedelta(days=7):
        return "1h"
    if span <= timedelta(days=30):
        return "6h"
    return "1d"


def _point_count(span: timedelta, bucket: TimeseriesBucket) -> int:
    width = _BUCKET_WIDTHS[bucket].total_seconds()
    return math.ceil(span.total_seconds() / width)


def _widen_bucket(
    requested: TimeseriesBucket, span: timedelta
) -> tuple[TimeseriesBucket, bool, str | None]:
    """Widen until the grid fits 750 points; never truncate or narrow."""
    effective = requested
    while _point_count(span, effective) > _MAX_POINTS:
        index = _BUCKET_ORDER.index(effective)
        if index == len(_BUCKET_ORDER) - 1:
            break
        effective = _BUCKET_ORDER[index + 1]
    if effective == requested:
        return requested, False, None
    return effective, True, f"bucket widened {requested} to {effective}"


def _covers_from(range_from: datetime, range_to: datetime) -> datetime:
    return max(range_from, range_to - _RETENTION)


def resolve_window(
    query: OperatorTimeseriesQuery, *, now: datetime | None = None
) -> ResolvedWindow:
    observed_at = _normalize(now) if now is not None else datetime.now(UTC)
    range_to = _normalize(query.date_to) if query.date_to is not None else observed_at
    range_from = (
        _normalize(query.date_from)
        if query.date_from is not None
        else range_to - _DEFAULT_RANGE
    )
    _validate_range(range_from, range_to)
    span = range_to - range_from
    requested = query.bucket or _default_bucket(span)
    bucket, sampled, sample_reason = _widen_bucket(requested, span)
    return ResolvedWindow(
        range_from=range_from,
        range_to=range_to,
        # Never zero-fill buckets that have not elapsed yet.
        grid_end=min(range_to, observed_at),
        observed_at=observed_at,
        bucket=bucket,
        sampled=sampled,
        sample_reason=sample_reason,
        covers_from=_covers_from(range_from, range_to),
    )


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def sql_for(
    metric: TimeseriesMetric,
    org_id: UUID,
    window: ResolvedWindow,
) -> str:
    """Render one org-bound statement; every interpolated value is typed scalar."""
    return f"""
SELECT
  toUnixTimestamp(toStartOfInterval(requested_at, {_SQL_INTERVALS[window.bucket]})) AS bucket_epoch,
  {_SQL_SELECTS[metric]}
FROM ibex.llm_traces
WHERE org_id = toUUID('{org_id}')
  AND requested_at >= toDateTime64('{_fmt_ts(window.covers_from)}', 3, 'UTC')
  AND requested_at < toDateTime64('{_fmt_ts(window.grid_end)}', 3, 'UTC')
GROUP BY bucket_epoch
ORDER BY bucket_epoch
SETTINGS max_execution_time = {_MAX_EXECUTION_SECONDS}
""".strip()


def _floor(moment: datetime, width: timedelta) -> datetime:
    seconds = int(width.total_seconds())
    stamp = int(moment.timestamp())
    return datetime.fromtimestamp(stamp - stamp % seconds, UTC)


def _ceil(moment: datetime, width: timedelta) -> datetime:
    floored = _floor(moment, width)
    return floored if floored == moment else floored + width


def grid_starts(window: ResolvedWindow) -> list[datetime]:
    """Bucket starts from ``covers_from`` to the elapsed end of the window.

    The first start is on or after ``covers_from``: a bucket that begins before
    retention cannot be zero-filled, because a zero means "read, found none".
    """
    width = _BUCKET_WIDTHS[window.bucket]
    start = _ceil(window.covers_from, width)
    if start >= window.grid_end:
        start = _floor(window.covers_from, width)
    starts: list[datetime] = []
    while start < window.grid_end:
        starts.append(start)
        start += width
    return starts


def _row_int(row: dict[str, Any], key: str) -> int:
    try:
        return int(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(code=SERVICE_DEGRADED, message=_TIMESERIES_UNAVAILABLE) from exc


def _row_value(row: dict[str, Any], key: str, *, percentile: bool) -> int | float:
    try:
        return float(row[key]) if percentile else int(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(code=SERVICE_DEGRADED, message=_TIMESERIES_UNAVAILABLE) from exc


def _rows_by_epoch(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    by_epoch: dict[int, dict[str, Any]] = {}
    for row in rows:
        by_epoch[_row_int(row, "bucket_epoch")] = row
    return by_epoch


def _series(
    spec: _SeriesSpec,
    window: ResolvedWindow,
    starts: list[datetime],
    rows: dict[int, dict[str, Any]],
) -> OperatorTimeseriesSeries:
    width = _BUCKET_WIDTHS[window.bucket]
    points: list[OperatorTimeseriesPoint] = []
    for start in starts:
        row = rows.get(int(start.timestamp()))
        if row is None:
            if spec.percentile:
                continue  # 0 ms would be a false claim; omit the bucket instead
            value: int | float = 0
            n = 0
        else:
            value = _row_value(row, spec.key, percentile=spec.percentile)
            n = _row_int(row, "n")
        points.append(
            OperatorTimeseriesPoint(
                at=start,
                value=value,
                n=n,
                complete=start + width <= window.observed_at,
            )
        )
    return OperatorTimeseriesSeries(
        key=spec.key,
        label=spec.label,
        unit=spec.unit,
        bucket=window.bucket,
        covers_from=window.covers_from,
        points=points,
    )


def build_series(
    metric: TimeseriesMetric,
    window: ResolvedWindow,
    rows: list[dict[str, Any]],
) -> list[OperatorTimeseriesSeries]:
    by_epoch = _rows_by_epoch(rows)
    starts = grid_starts(window)
    return [_series(spec, window, starts, by_epoch) for spec in _SERIES_SPECS[metric]]


async def read_operator_timeseries(
    org_id: UUID,
    query: OperatorTimeseriesQuery,
    *,
    clickhouse_url: str | None = None,
    now: datetime | None = None,
) -> OperatorTimeseriesResponse:
    _require_org_id(org_id)
    window = resolve_window(query, now=now)
    dsn = require_clickhouse_dsn(clickhouse_url, failure_message=_TIMESERIES_UNCONFIGURED)
    statement = sql_for(query.metric, org_id, window)
    status, text = await post_clickhouse_sql(
        dsn,
        statement,
        timeout_seconds=_CLICKHOUSE_TIMEOUT_SECONDS,
        failure_message=_TIMESERIES_UNAVAILABLE,
        log_context="clickhouse timeseries query",
    )
    rows = parse_clickhouse_rows(
        status,
        text,
        failure_message=_TIMESERIES_UNAVAILABLE,
        log_context="clickhouse timeseries query",
    )
    return OperatorTimeseriesResponse(
        metric=query.metric,
        bucket=window.bucket,
        sampled=window.sampled,
        sample_reason=window.sample_reason,
        from_=window.range_from,
        to_=window.range_to,
        observed_at=window.observed_at,
        series=build_series(query.metric, window, rows),
    )
