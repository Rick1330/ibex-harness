"""Unit tests for operator.timeseries.read.v1 bucketing, SQL, and density rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from apierror_py import SERVICE_DEGRADED, VALIDATION_ERROR
from pydantic import ValidationError

from app.errors import ApiError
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


def test_defaults_are_last_24_hours_at_15_minutes() -> None:
    window = ts.resolve_window(_query(), now=_NOW)
    assert window.range_from == _NOW - timedelta(hours=24)
    assert window.range_to == _NOW
    assert window.bucket == "15m"
    assert window.sampled is False
    assert window.sample_reason is None
    assert window.covers_from == window.range_from
    assert len(ts.grid_starts(window)) == 96


@pytest.mark.parametrize(
    ("span", "expected"),
    [
        (timedelta(hours=24), "15m"),
        (timedelta(hours=24, seconds=1), "1h"),
        (timedelta(days=7), "1h"),
        (timedelta(days=7, seconds=1), "6h"),
        (timedelta(days=30), "6h"),
        (timedelta(days=30, seconds=1), "1d"),
        (timedelta(days=90), "1d"),
    ],
)
def test_default_bucket_follows_the_range(span: timedelta, expected: str) -> None:
    window = _window(span=span)
    assert window.bucket == expected
    assert window.sampled is False


def test_750_point_ceiling_widens_and_reports() -> None:
    window = _window(span=timedelta(days=30), bucket="15m")
    assert window.bucket == "1h"
    assert window.sampled is True
    assert window.sample_reason == "bucket widened 15m to 1h"
    assert ts._point_count(window.range_to - window.range_from, window.bucket) <= 750


def test_widening_cascades_until_the_grid_fits() -> None:
    window = _window(span=timedelta(days=90), bucket="15m")
    assert window.bucket == "6h"
    assert window.sampled is True
    assert window.sample_reason == "bucket widened 15m to 6h"
    assert len(ts.grid_starts(window)) <= 750


def test_wider_requested_bucket_is_kept_unsampled() -> None:
    window = _window(span=timedelta(hours=24), bucket="1h")
    assert window.bucket == "1h"
    assert window.sampled is False
    assert window.sample_reason is None


def test_range_over_90_days_is_rejected() -> None:
    with pytest.raises(ApiError) as exc:
        _window(span=timedelta(days=90, seconds=1))
    assert exc.value.code == VALIDATION_ERROR
    assert "90 days" in exc.value.message


@pytest.mark.parametrize("span", [timedelta(0), timedelta(seconds=-1)])
def test_to_must_be_after_from(span: timedelta) -> None:
    with pytest.raises(ApiError) as exc:
        _window(span=span)
    assert exc.value.code == VALIDATION_ERROR


def test_naive_datetime_is_rejected_by_the_service() -> None:
    naive = _query().model_copy(
        update={"date_from": datetime(2026, 12, 1)}  # noqa: DTZ001 — naive on purpose
    )
    with pytest.raises(ApiError) as exc:
        ts.resolve_window(naive, now=_NOW)
    assert exc.value.code == VALIDATION_ERROR
    assert "timezone" in exc.value.message


def test_query_model_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        OperatorTimeseriesQuery.model_validate(
            {"metric": "runs", "from": "2026-12-01T00:00:00", "to": "2026-12-02T00:00:00Z"}
        )


@pytest.mark.parametrize("metric", ["requests", "", "RUNS"])
def test_unknown_metric_is_rejected(metric: str) -> None:
    with pytest.raises(ValidationError):
        OperatorTimeseriesQuery.model_validate({"metric": metric})


@pytest.mark.parametrize("bucket", ["5m", "2h", "", "15M"])
def test_bucket_allowlist_is_enforced(bucket: str) -> None:
    with pytest.raises(ValidationError):
        OperatorTimeseriesQuery.model_validate({"metric": "runs", "bucket": bucket})


def test_covers_from_is_max_of_from_and_retention_floor() -> None:
    recent = _NOW - timedelta(days=10)
    assert ts._covers_from(recent, _NOW) == recent
    assert ts._covers_from(_NOW - timedelta(days=120), _NOW) == _NOW - timedelta(days=90)


def test_grid_does_not_zero_fill_before_covers_from() -> None:
    window = ts.ResolvedWindow(
        range_from=_NOW - timedelta(days=120),
        range_to=_NOW,
        grid_end=_NOW,
        observed_at=_NOW,
        bucket="1d",
        sampled=False,
        sample_reason=None,
        covers_from=_NOW - timedelta(days=90),
    )
    starts = ts.grid_starts(window)
    assert starts[0] == window.covers_from
    assert all(start >= window.covers_from for start in starts)
    assert len(starts) == 90
    series = ts.build_series("runs", window, [])
    assert len(series[0].points) == 90
    assert all(point.at >= window.covers_from for point in series[0].points)


def test_unaligned_retention_edge_starts_on_the_next_bucket() -> None:
    shared = datetime(2026, 9, 3, 0, 30, tzinfo=UTC)
    window = ts.ResolvedWindow(
        range_from=shared - timedelta(days=30),
        range_to=shared + timedelta(days=90),
        grid_end=shared + timedelta(days=90),
        observed_at=shared + timedelta(days=90),
        bucket="1d",
        sampled=False,
        sample_reason=None,
        covers_from=shared,
    )
    starts = ts.grid_starts(window)
    assert starts[0] == datetime(2026, 9, 3, tzinfo=UTC) + timedelta(days=1)


def test_count_series_zero_fills_every_grid_bucket() -> None:
    window = _window(span=timedelta(hours=3), bucket="1h")
    first = window.covers_from
    rows = [
        {
            "bucket_epoch": str(int(first.timestamp())),
            "runs": "12",
            "errors": "2",
            "n": "12",
        }
    ]
    runs, errors = ts.build_series("runs", window, rows)
    assert len(runs.points) == 3
    assert runs.points[0].value == 12
    assert runs.points[0].n == 12
    assert runs.points[1].value == 0
    assert runs.points[1].n == 0
    assert errors.points[0].value == 2
    assert errors.points[1].value == 0
    assert all(isinstance(point.value, int) for point in runs.points)


def test_percentile_series_omits_empty_buckets_instead_of_zeroing() -> None:
    window = _window(metric="latency", span=timedelta(hours=2), bucket="1h")
    second = window.covers_from + timedelta(hours=1)
    rows = [
        {
            "bucket_epoch": str(int(second.timestamp())),
            "latency_p50": 12.5,
            "latency_p95": 40.0,
            "n": "4",
        }
    ]
    p50, p95 = ts.build_series("latency", window, rows)
    assert len(p50.points) == 1
    assert p50.points[0].at == second
    assert p50.points[0].value == 12.5
    assert p50.points[0].n == 4
    assert p95.points[0].value == 40.0


def test_sessions_series_uses_uniq_exact_and_does_not_sum() -> None:
    window = _window(metric="sessions", span=timedelta(hours=2), bucket="1h")
    first = window.covers_from
    rows = [
        {"bucket_epoch": str(int(first.timestamp())), "sessions": "9", "n": "20"},
        {
            "bucket_epoch": str(int((first + timedelta(hours=1)).timestamp())),
            "sessions": "4",
            "n": "8",
        },
    ]
    (sessions,) = ts.build_series("sessions", window, rows)
    assert [point.value for point in sessions.points] == [9, 4]
    assert [point.n for point in sessions.points] == [20, 8]


def test_complete_is_false_only_for_the_open_bucket() -> None:
    now = datetime(2026, 12, 2, 0, 30, tzinfo=UTC)
    query = _query(date_to=now, date_from=now - timedelta(hours=3), bucket="1h")
    window = ts.resolve_window(query, now=now)
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.complete for point in runs.points] == [True, True, False]
    assert runs.points[-1].at == datetime(2026, 12, 2, tzinfo=UTC)


def test_sql_binds_org_and_every_metric_expression() -> None:
    org_id = uuid4()
    window = _window(bucket="1h")
    runs_sql = ts.sql_for("runs", org_id, window)
    assert f"org_id = toUUID('{org_id}')" in runs_sql
    assert "count() AS runs" in runs_sql
    assert "countIf(status_code >= 400 OR error_code != '') AS errors" in runs_sql
    assert "is_complete" not in runs_sql
    assert "SETTINGS max_execution_time = 3" in runs_sql
    assert "FROM ibex.llm_traces" in runs_sql
    assert "toDateTime64('2026-12-01 00:00:00.000', 3, 'UTC')" in runs_sql

    latency_sql = ts.sql_for("latency", org_id, window)
    assert "quantileTDigest(0.5)(total_latency_ms) AS latency_p50" in latency_sql
    assert "quantileTDigest(0.95)(total_latency_ms) AS latency_p95" in latency_sql
    assert "count() AS n" in latency_sql

    sessions_sql = ts.sql_for("sessions", org_id, window)
    assert "uniqExact(session_id) AS sessions" in sessions_sql


def test_errors_predicate_truth_table() -> None:
    # 400, a set error_code, is_complete=0 alone, and status_code=0 alone.
    cases = [
        (400, "", False, True),
        (200, "rate_limited", False, True),
        (200, "", False, False),
        (0, "", True, False),
        (500, "", True, True),
    ]
    for status_code, error_code, _is_complete, expected in cases:
        assert (status_code >= 400 or error_code != "") is expected
    assert ts._ERRORS_PREDICATE == "status_code >= 400 OR error_code != ''"


def test_http_timeout_exceeds_statement_deadline() -> None:
    assert ts._CLICKHOUSE_TIMEOUT_SECONDS > ts._MAX_EXECUTION_SECONDS


def test_malformed_clickhouse_row_is_a_503() -> None:
    window = _window(span=timedelta(hours=2), bucket="1h")
    row = {"bucket_epoch": str(int(window.covers_from.timestamp())), "runs": "1"}
    with pytest.raises(ApiError) as exc:
        ts.build_series("runs", window, [row])
    assert exc.value.code == SERVICE_DEGRADED


def test_malformed_percentile_value_is_a_503() -> None:
    window = _window(metric="latency", span=timedelta(hours=2), bucket="1h")
    row = {
        "bucket_epoch": str(int(window.covers_from.timestamp())),
        "latency_p50": "not-a-number",
        "latency_p95": 1.0,
        "n": "1",
    }
    with pytest.raises(ApiError) as exc:
        ts.build_series("latency", window, [row])
    assert exc.value.code == SERVICE_DEGRADED


def test_window_shorter_than_one_bucket_keeps_the_bucket_it_lands_in() -> None:
    window = ts.resolve_window(
        _query(date_to=_NOW, date_from=_NOW - timedelta(minutes=5)), now=_NOW
    )
    # One bar, aligned to the 15-minute boundary that contains the range.
    assert ts.grid_starts(window) == [datetime(2026, 12, 1, 23, 45, tzinfo=UTC)]


@pytest.mark.asyncio
async def test_missing_org_is_refused() -> None:
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(None, _query())  # type: ignore[arg-type]
    assert exc.value.code == VALIDATION_ERROR


@pytest.mark.asyncio
async def test_unconfigured_clickhouse_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLICKHOUSE_HTTP_URL", raising=False)
    monkeypatch.delenv("IBEX_CLICKHOUSE_HTTP_URL", raising=False)
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), _query(), now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED
    assert "ClickHouse" in exc.value.message


@pytest.mark.asyncio
async def test_clickhouse_error_is_a_503_not_an_empty_series(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _failed(*_args: Any, **_kwargs: Any) -> tuple[int, str]:
        return 500, "boom"

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _failed)
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), _query(), now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED


@pytest.mark.asyncio
async def test_non_json_clickhouse_body_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _garbage(*_args: Any, **_kwargs: Any) -> tuple[int, str]:
        return 200, "not-json\n"

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _garbage)
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), _query(), now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED


@pytest.mark.asyncio
async def test_successful_read_returns_the_frozen_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    window = _window(span=timedelta(hours=2), bucket="1h")
    rows = [
        {
            "bucket_epoch": str(int(window.covers_from.timestamp())),
            "runs": "3",
            "errors": "1",
            "n": "3",
        }
    ]

    async def _ok(*_args: Any, **_kwargs: Any) -> tuple[int, str]:
        return 200, "\n".join(
            f'{{"bucket_epoch":"{row["bucket_epoch"]}","runs":"{row["runs"]}",'
            f'"errors":"{row["errors"]}","n":"{row["n"]}"}}'
            for row in rows
        )

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _ok)
    response = await ts.read_operator_timeseries(
        org_id,
        _query(metric="runs", date_to=_NOW, date_from=_NOW - timedelta(hours=2), bucket="1h"),
        now=_NOW,
    )
    body = response.model_dump(by_alias=True)
    assert body["schema_version"] == "operator.timeseries.read.v1"
    assert body["metric"] == "runs"
    assert body["bucket"] == "1h"
    assert body["sampled"] is False
    assert body["sample_reason"] is None
    assert body["from"] == window.range_from
    assert body["to"] == window.range_to
    assert body["observed_at"] == window.observed_at
    assert [series["key"] for series in body["series"]] == ["runs", "errors"]
    assert body["series"][0]["points"][0]["value"] == 3
    assert body["series"][1]["points"][0]["value"] == 1
