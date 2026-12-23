"""Zero-fill, completeness, series assembly, and response contract tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from apierror_py import SERVICE_DEGRADED
from pydantic import ValidationError

from app.errors import ApiError
from app.schemas.operator_timeseries import OperatorTimeseriesPoint, OperatorTimeseriesSeries
from app.services import operator_timeseries as ts
from tests.unit.operator._timeseries_support import (
    _NOW,
    _fake_clickhouse,
    _query,
    _row_at,
    _window,
)


def test_window_starting_on_a_bucket_boundary_has_a_complete_first_point() -> None:
    observed = datetime(2026, 12, 2, 13, 5, tzinfo=UTC)
    range_from = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    window = ts.resolve_window(
        _query(date_from=range_from, date_to=observed, bucket="15m"), now=observed
    )
    assert window.covers_from == range_from
    assert window.statement_from == range_from
    assert ts.sql_params(uuid4(), window)["from"] == "2026-12-02 12:00:00.000"
    runs, _errors = ts.build_series("runs", window, [])
    assert runs.points[0].complete is True


def test_series_points_keep_the_4096_wire_bound() -> None:
    window = _window(span=timedelta(hours=2), bucket="1h")
    runs, _errors = ts.build_series("runs", window, [])
    assert OperatorTimeseriesSeries.model_validate(runs.model_dump()) == runs
    point = runs.points[0]
    base = {
        "key": runs.key,
        "label": runs.label,
        "unit": runs.unit,
        "bucket": runs.bucket,
        "covers_from": runs.covers_from,
    }
    accepted = OperatorTimeseriesSeries(**base, points=[point] * 4096)
    assert len(accepted.points) == 4096
    with pytest.raises(ValidationError):
        OperatorTimeseriesSeries(**base, points=[point] * 4097)


@pytest.mark.parametrize("value", [-1, -0.5, float("nan")])
def test_negative_timeseries_point_value_is_rejected(value: float) -> None:
    with pytest.raises(ValidationError, match="value must be non-negative"):
        OperatorTimeseriesPoint(at=_NOW, value=value, n=0, complete=True)


def test_large_integer_timeseries_point_value_is_accepted() -> None:
    value = 10**400
    assert OperatorTimeseriesPoint(at=_NOW, value=value, n=0, complete=True).value == value


def test_count_series_zero_fills_every_grid_bucket() -> None:
    window = _window(span=timedelta(hours=3), bucket="1h")
    first = window.covers_from
    rows = [_row_at(first, runs="12", errors="2", n="12")]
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
    rows = [_row_at(second, latency_p50=12.5, latency_p95=40.0, n="4")]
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
        _row_at(first, sessions="9", n="20"),
        _row_at(first + timedelta(hours=1), sessions="4", n="8"),
    ]
    (sessions,) = ts.build_series("sessions", window, rows)
    assert [point.value for point in sessions.points] == [9, 4]
    assert [point.n for point in sessions.points] == [20, 8]


def test_complete_is_false_for_the_partial_lead_and_the_open_bucket() -> None:
    now = datetime(2026, 12, 2, 0, 30, tzinfo=UTC)
    query = _query(date_to=now, date_from=now - timedelta(hours=3), bucket="1h")
    window = ts.resolve_window(query, now=now)
    runs, _errors = ts.build_series("runs", window, [])
    # 21:30 floors to 21:00: that lead bucket is partial (starts before the true
    # bound 21:30); the 00:00 bucket is still open at 00:30.
    assert [point.complete for point in runs.points] == [False, True, True, False]
    assert runs.points[0].at == datetime(2026, 12, 1, 21, 0, tzinfo=UTC)
    assert runs.points[-1].at == datetime(2026, 12, 2, 0, 0, tzinfo=UTC)


def test_historical_window_clips_its_trailing_bucket() -> None:
    """A bucket crossing ``to`` is clipped by the request, so it is not complete.

    The window ended on 2026-11-15 at 13:00, long before ``observed_at``, so the
    12:00–18:00 bar has elapsed but only 12:00–13:00 of it was queried. Filing it
    as complete would claim coverage the statement never counted.
    """
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 11, 15, 0, 0, tzinfo=UTC),
            date_to=datetime(2026, 11, 15, 13, 0, tzinfo=UTC),
            bucket="6h",
        ),
        now=_NOW,
    )
    assert window.grid_end == datetime(2026, 11, 15, 13, 0, tzinfo=UTC)
    assert window.grid_end < window.observed_at
    assert ts.grid_starts(window)[-1] == datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.at for point in runs.points] == [
        datetime(2026, 11, 15, 0, 0, tzinfo=UTC),
        datetime(2026, 11, 15, 6, 0, tzinfo=UTC),
        datetime(2026, 11, 15, 12, 0, tzinfo=UTC),
    ]
    assert [point.complete for point in runs.points] == [True, True, False]


def test_historical_window_ending_on_a_boundary_keeps_the_last_bucket_complete() -> None:
    """A trailing bucket that ends exactly at ``to`` was counted in full."""
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 11, 15, 0, 0, tzinfo=UTC),
            date_to=datetime(2026, 11, 15, 12, 0, tzinfo=UTC),
            bucket="6h",
        ),
        now=_NOW,
    )
    assert window.grid_end == datetime(2026, 11, 15, 12, 0, tzinfo=UTC)
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.at for point in runs.points] == [
        datetime(2026, 11, 15, 0, 0, tzinfo=UTC),
        datetime(2026, 11, 15, 6, 0, tzinfo=UTC),
    ]
    assert [point.complete for point in runs.points] == [True, True]


def test_malformed_clickhouse_row_is_a_503() -> None:
    window = _window(span=timedelta(hours=2), bucket="1h")
    row = _row_at(window.covers_from, runs="1")
    with pytest.raises(ApiError) as exc:
        ts.build_series("runs", window, [row])
    assert exc.value.code == SERVICE_DEGRADED


def test_malformed_percentile_value_is_a_503() -> None:
    window = _window(metric="latency", span=timedelta(hours=2), bucket="1h")
    row = _row_at(
        window.covers_from, latency_p50="not-a-number", latency_p95=1.0, n="1"
    )
    with pytest.raises(ApiError) as exc:
        ts.build_series("latency", window, [row])
    assert exc.value.code == SERVICE_DEGRADED


@pytest.mark.asyncio
async def test_successful_read_returns_the_frozen_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    window = _window(span=timedelta(hours=2), bucket="1h")
    rows = [_row_at(window.covers_from, runs="3", errors="1", n="3")]
    payload = "\n".join(
        f'{{"bucket_epoch":"{row["bucket_epoch"]}","runs":"{row["runs"]}",'
        f'"errors":"{row["errors"]}","n":"{row["n"]}"}}'
        for row in rows
    )

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _fake_clickhouse(200, payload))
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
