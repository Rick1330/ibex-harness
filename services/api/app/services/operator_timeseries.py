"""Tenant-scoped ClickHouse timeseries for the operator read plane.

ClickHouse has no row-level security, so every statement binds ``org_id`` as a
typed parameter and the service refuses to run without one. A query failure is a
503, never an empty series: a zero means "read, found none".

Retention is measured on the table's day-granular TTL boundary, not from the
requested end or the observation instant, so a window that ended before ClickHouse
expires its rows is reported as an uncovered gap (no points, ``covers_from`` after
the window) instead of as confirmed zeros. A window whose lower bound has not
arrived yet is reported the same way: no bucket has elapsed, so there is nothing
to draw. Otherwise the bucket grid may start before the statement's lower bound;
that leading bucket is flagged ``complete: false``. So is a trailing bucket that
runs past the requested end, which is clipped rather than open.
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
    ClickHouseCall,
    parse_clickhouse_rows,
    post_clickhouse_sql,
    require_clickhouse_dsn,
)

_DEFAULT_RANGE = timedelta(hours=24)
_MAX_RANGE = timedelta(days=90)
_RETENTION = timedelta(days=90)
_MAX_POINTS = 750
_MILLISECOND = 1000  # requested_at is DateTime64(3): the column stores milliseconds
_CLICKHOUSE_TIMEOUT_SECONDS = 5.0  # must exceed the statement's max_execution_time
_MAX_EXECUTION_SECONDS = 3
_TIMESERIES_UNAVAILABLE = "Timeseries data is temporarily unavailable"
_TIMESERIES_UNCONFIGURED = "Timeseries unavailable: ClickHouse is not configured"
_TIMESERIES_CALL = ClickHouseCall(
    timeout_seconds=_CLICKHOUSE_TIMEOUT_SECONDS,
    failure_message=_TIMESERIES_UNAVAILABLE,
    log_context="clickhouse timeseries query",
)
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
_BUCKET_SECONDS: dict[TimeseriesBucket, int] = {
    "15m": 900,
    "1h": 3600,
    "6h": 21600,
    "1d": 86400,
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
    """Validated read window, its bucket grid, and the exact statement bound.

    ``statement_from`` is the true lower bound of the query:
    ``max(range_from, retention_floor)``. The statement snaps it up onto the
    millisecond grid ``requested_at`` stores, so the SQL bound never predates it.
    ``covers_from`` is the first bucket start on the grid and is what the console
    reads as "coverage begins here"; it is earlier than ``statement_from``
    whenever the window starts inside a bucket, because that leading partial
    bucket still belongs on the chart. When no bucket has elapsed at all (the
    lower bound is at or after ``observed_at``) it equals ``statement_from`` and
    the grid is empty.
    """

    range_from: datetime
    range_to: datetime
    grid_end: datetime
    observed_at: datetime
    bucket: TimeseriesBucket
    sampled: bool
    sample_reason: str | None
    covers_from: datetime
    statement_from: datetime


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


def _floor(moment: datetime, width: timedelta) -> datetime:
    seconds = int(width.total_seconds())
    stamp = int(moment.timestamp())
    return datetime.fromtimestamp(stamp - stamp % seconds, UTC)


def _grid_points(
    covers_floor: datetime, grid_end: datetime, bucket: TimeseriesBucket
) -> int:
    """Points the grid will hold from ``covers_floor``'s bucket to ``grid_end``."""
    return _point_count(grid_end - _floor(covers_floor, _BUCKET_WIDTHS[bucket]), bucket)


def _widen_bucket(
    requested: TimeseriesBucket, covers_floor: datetime, grid_end: datetime
) -> tuple[TimeseriesBucket, bool, str | None]:
    """Widen until the grid fits 750 points; never truncate or narrow.

    The grid, not the requested range, is what has to fit: flooring the first
    bucket moves the left edge earlier, so measuring the requested span would let
    the grid slip one bucket past the ceiling.
    """
    for effective in _BUCKET_ORDER[_BUCKET_ORDER.index(requested) :]:
        if _grid_points(covers_floor, grid_end, effective) <= _MAX_POINTS:
            if effective == requested:
                return requested, False, None
            return effective, True, f"bucket widened {requested} to {effective}"
    # A span wider than the widest bucket allows still returns the widest bucket: the
    # response is then honestly marked sampled rather than truncated.
    widest = _BUCKET_ORDER[-1]
    return widest, True, f"bucket widened {requested} to {widest}"


def _retention_floor(observed_at: datetime) -> datetime:
    """Earliest instant the table's date-based TTL still guarantees.

    ``ibex.llm_traces`` expires on ``TTL event_date + INTERVAL 90 DAY`` with
    ``event_date = toDate(requested_at)``. A row whose ``event_date`` is ``D``
    becomes deletable once ``now > D + 90 days``, so the day ``D`` for which
    ``D + 90 days == now`` is already eligible for deletion. The guaranteed floor
    is therefore the first day *strictly after* ``observed_at - 90 days`` —
    ``toDate(observed_at - 90d) + 1 day`` — which is truncating ``observed_at`` to
    UTC midnight and then subtracting 89 days. The extra day stops the floor from
    claiming a window whose rows ClickHouse may have already dropped, which would
    render confirmed zeros where the honest answer is a gap.
    """
    day_start = observed_at.astimezone(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return day_start - _RETENTION + timedelta(days=1)


def _covers_from(range_from: datetime, observed_at: datetime) -> datetime:
    """First instant still inside the retention window.

    Measured from the table's day-granular TTL boundary, not from the requested
    end: a window that ended months ago is entirely inside ClickHouse's TTL, and
    treating it as covered would report confirmed zeros for rows that were
    already deleted.
    """
    return max(range_from, _retention_floor(observed_at))


def _cover_start(covers_floor: datetime, width: timedelta) -> datetime:
    """Bucket start holding the first covered instant.

    The grid starts at the bucket containing ``covers_floor`` so a window that
    starts mid-bucket still shows its leading partial bar. Flooring cannot reach
    back before retention: the retention floor is a UTC day boundary, and every
    bucket width divides a day cleanly.
    """
    return _floor(covers_floor, width)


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
    # Never zero-fill buckets that have not elapsed yet.
    grid_end = min(range_to, observed_at)
    covers_floor = _covers_from(range_from, observed_at)
    bucket, sampled, sample_reason = _widen_bucket(requested, covers_floor, grid_end)
    # A lower bound at or after ``observed_at`` has no elapsed instant to report,
    # so the grid is empty: flooring the bound would fabricate a bucket that
    # starts before the window and before the observation, and the console would
    # draw a confirmed-zero bar for a stretch that has not happened yet.
    # ``covers_from`` then equals ``statement_from``, at or after ``grid_end``,
    # which is the same uncovered shape as a pre-retention window.
    covers_from = (
        covers_floor
        if covers_floor >= observed_at
        else _cover_start(covers_floor, _BUCKET_WIDTHS[bucket])
    )
    return ResolvedWindow(
        range_from=range_from,
        range_to=range_to,
        grid_end=grid_end,
        observed_at=observed_at,
        bucket=bucket,
        sampled=sampled,
        sample_reason=sample_reason,
        covers_from=covers_from,
        statement_from=covers_floor,
    )


def _ceil_ms(moment: datetime) -> datetime:
    """Round ``moment`` up onto the millisecond grid ``requested_at`` stores.

    ``requested_at`` is ``DateTime64(3)``: the column holds whole milliseconds.
    A requested lower bound with sub-millisecond precision cannot be expressed in
    it, and truncating the bound would widen the window — ``12:05:00.0005`` would
    become ``12:05:00.000`` and the statement would count rows stored at
    ``.000``, which may predate what the reader asked for. Rounding up never
    includes data outside the requested window; it can only omit a
    sub-millisecond sliver the column cannot represent. An already-aligned bound
    is returned unchanged, so it stays byte-identical in the parameter.
    """
    remainder = moment.microsecond % _MILLISECOND
    if remainder == 0:
        return moment
    return moment + timedelta(microseconds=_MILLISECOND - remainder)


def _floor_ms(moment: datetime) -> datetime:
    """Round ``moment`` down onto the millisecond grid ``requested_at`` stores.

    The upper bound is exclusive (``requested_at < to``), so rounding it *up*
    would count rows stored inside the millisecond that follows ``to`` — data the
    reader did not ask for. Flooring instead keeps the statement inside the
    requested window: it can omit a sub-millisecond sliver at the tail, never add
    one past ``to``. An already-aligned bound is returned unchanged, so it stays
    byte-identical in the parameter.
    """
    return moment.replace(
        microsecond=moment.microsecond - moment.microsecond % _MILLISECOND
    )


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


#: One statement, and no value is ever formatted into it. The org, the window bounds
#: and the bucket width travel as ClickHouse HTTP parameters (`?param_org=…`) bound to
#: `{name:Type}` placeholders, so a hostile value cannot change the statement. Only the
#: SELECT list varies, and it comes from the closed metric enum.
_SQL_TEMPLATE = """
SELECT
  toUnixTimestamp(toStartOfInterval(requested_at, toIntervalSecond({sec:UInt32}))) AS bucket_epoch,
  __SELECT__
FROM ibex.llm_traces
WHERE org_id = toUUID({org:String})
  AND requested_at >= toDateTime64({from:String}, 3, 'UTC')
  AND requested_at < toDateTime64({to:String}, 3, 'UTC')
GROUP BY bucket_epoch
ORDER BY bucket_epoch
SETTINGS max_execution_time = {max_execution_seconds:UInt32}
"""


def sql_for(metric: TimeseriesMetric) -> str:
    """Return the constant statement for one metric family (no values inside)."""
    return _SQL_TEMPLATE.replace("__SELECT__", _SQL_SELECTS[metric]).strip()


def sql_params(org_id: UUID, window: ResolvedWindow) -> dict[str, str]:
    """Bind the org, the exact window bound and the bucket width as parameters.

    ``from`` is ``statement_from``, not the grid start: a window that begins at
    12:05 must not count the 12:00–12:05 rows even though its first bar is the
    bucket starting at 12:00.

    Both bounds are snapped onto the millisecond grid the column stores
    (``DateTime64(3)``): ``from`` rounds up and ``to`` rounds down. Truncating
    either bound would widen the window by up to a millisecond of rows outside
    the request; rounding ``to`` up would include a sliver past it. Snapping
    inward means the statement never counts data the reader did not ask for. A
    bound already on the grid is unchanged.
    """
    return {
        "org": str(org_id),
        "from": _fmt_ts(_ceil_ms(window.statement_from)),
        "to": _fmt_ts(_floor_ms(window.grid_end)),
        "sec": str(_BUCKET_SECONDS[window.bucket]),
        "max_execution_seconds": str(_MAX_EXECUTION_SECONDS),
    }


def grid_starts(window: ResolvedWindow) -> list[datetime]:
    """Bucket starts from ``covers_from`` to the elapsed end of the window.

    ``covers_from`` is already floored onto the bucket grid by ``resolve_window``.
    The first bucket may start before ``statement_from`` and so be partial; its
    ``complete`` flag says so. A window that ended before the retention floor
    yields no starts: an uncovered stretch is a gap, not a row of zeros. So does a
    window whose lower bound is at or after ``observed_at``, where no bucket has
    elapsed: ``covers_from`` is then at or after ``grid_end``.
    """
    width = _BUCKET_WIDTHS[window.bucket]
    starts: list[datetime] = []
    start = window.covers_from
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


def _point_is_complete(
    start: datetime, window: ResolvedWindow, width: timedelta
) -> bool:
    """Whether every row this bucket spans was counted and already written.

    ``complete`` is false for three distinct reasons, and the response does not
    distinguish them:
    - ``start < statement_from``: the leading bucket begins before the query's
      lower bound (a mid-bucket window start, or the retention edge), so rows
      before ``statement_from`` were never counted.
    - ``start + width > observed_at``: the bucket has not elapsed yet, so its
      count is still growing.
    - ``start + width > grid_end``: the trailing bucket runs past the requested
      end, so it is clipped by the request, not merely still open; the rows
      after ``grid_end`` were never counted either.
    """
    return (
        start >= window.statement_from
        and start + width <= window.observed_at
        and start + width <= window.grid_end
    )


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
                complete=_point_is_complete(start, window, width),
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
    statement = sql_for(query.metric)
    statement_params = sql_params(org_id, window)
    status, text = await post_clickhouse_sql(
        dsn,
        statement,
        _TIMESERIES_CALL,
        params=statement_params,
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
