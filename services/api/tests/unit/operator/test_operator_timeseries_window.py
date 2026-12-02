"""Window parsing, defaults, validation, and bucket derivation tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from apierror_py import VALIDATION_ERROR
from pydantic import ValidationError

from app.errors import ApiError
from app.schemas.operator_timeseries import OperatorTimeseriesQuery
from app.services import operator_timeseries as ts
from tests.unit.operator._timeseries_support import _NOW, _query, _window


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


def test_span_wider_than_the_widest_bucket_returns_it_sampled() -> None:
    """Beyond the widest bucket the response is marked sampled, never truncated."""
    covers_floor = datetime(2026, 1, 1, tzinfo=UTC)
    grid_end = covers_floor + timedelta(days=800)  # 1d buckets would need 800 > 750 points
    bucket, sampled, reason = ts._widen_bucket("1d", covers_floor, grid_end)
    assert bucket == "1d"
    assert sampled is True
    assert reason == "bucket widened 1d to 1d"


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
