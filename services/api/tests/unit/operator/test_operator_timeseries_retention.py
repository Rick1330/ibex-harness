"""Retention floor, coverage start, and uncovered-window tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.services import operator_timeseries as ts
from tests.unit.operator._timeseries_support import _NOW, _query, _window


def test_covers_from_is_max_of_from_and_the_observed_at_floor() -> None:
    recent = _NOW - timedelta(days=10)
    assert ts._covers_from(recent, _NOW) == recent
    assert ts._covers_from(_NOW - timedelta(days=120), _NOW) == _NOW - timedelta(days=89)


def test_retention_floor_is_the_day_strictly_after_the_ttl_boundary() -> None:
    """The TTL is ``event_date + 90 days``, so the boundary day is already expiring.

    At ``2026-12-02T12:05Z`` the day ``D = 2026-09-03`` satisfies
    ``D + 90 days == 2026-12-02``, so it is already eligible for deletion. The
    guaranteed floor is the next day, not September 3.
    """
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    assert ts._retention_floor(observed) == datetime(2026, 9, 4, tzinfo=UTC)
    assert ts._retention_floor(observed) != datetime(2026, 9, 3, tzinfo=UTC)
    # The naive timestamp floor is still nearly half a day later, into expiring rows.
    assert observed - timedelta(days=90) == datetime(2026, 9, 3, 12, 5, tzinfo=UTC)


def test_observed_at_exactly_at_midnight_still_yields_the_next_day() -> None:
    """At ``now == D + 90 days`` exactly, ``D`` is deletable, so the floor is ``D + 1``."""
    observed = datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
    assert ts._retention_floor(observed) == datetime(2026, 9, 4, tzinfo=UTC)
    assert ts._retention_floor(observed) != datetime(2026, 9, 3, tzinfo=UTC)


def test_window_starting_on_the_old_floor_day_is_uncovered() -> None:
    """September 3's rows expire at ``2026-12-02T00:00Z``, already passed."""
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    query = _query(
        date_from=datetime(2026, 9, 3, 0, 0, tzinfo=UTC),
        date_to=datetime(2026, 9, 3, 12, 0, tzinfo=UTC),
        bucket="1h",
    )
    window = ts.resolve_window(query, now=observed)
    assert window.covers_from == datetime(2026, 9, 4, tzinfo=UTC)
    assert window.covers_from > window.grid_end
    assert ts.grid_starts(window) == []
    runs, errors = ts.build_series("runs", window, [])
    assert runs.points == []
    assert errors.points == []


def test_window_inside_retention_is_unchanged() -> None:
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    range_from = datetime(2026, 11, 15, 0, 0, tzinfo=UTC)
    range_to = datetime(2026, 11, 16, 0, 0, tzinfo=UTC)
    window = ts.resolve_window(
        _query(date_from=range_from, date_to=range_to, bucket="1h"), now=observed
    )
    assert window.covers_from == range_from
    assert window.statement_from == range_from
    assert ts.sql_params(uuid4(), window)["from"] == "2026-11-15 00:00:00.000"


def test_recent_window_coverage_is_unchanged_by_the_day_floor() -> None:
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    range_from = observed - timedelta(hours=6)  # 06:05, wholly inside retention
    window = ts.resolve_window(
        _query(date_from=range_from, date_to=observed, bucket="1h"), now=observed
    )
    # Grid alignment is unchanged; only the statement bound is now exact.
    assert window.covers_from == datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
    assert window.statement_from == range_from


def test_current_window_is_covered_from_the_requested_start() -> None:
    """Inside retention, coverage starts at ``from`` — floored onto the grid."""
    window = _window(span=timedelta(hours=6), bucket="1h")
    assert window.covers_from == _NOW - timedelta(hours=6)
    assert window.covers_from == window.range_from
    assert ts.grid_starts(window)[0] == window.range_from


def test_historical_window_inside_the_ttl_is_a_gap_not_zeros() -> None:
    """A window that ended before the retention floor has no covered bucket.

    Retention is measured from the observation instant, so a six-month-old window
    is reported as uncovered instead of as confirmed zeros for deleted rows.
    """
    query = _query(
        date_from=_NOW - timedelta(days=180),
        date_to=_NOW - timedelta(days=150),
        bucket="1d",
    )
    window = ts.resolve_window(query, now=_NOW)
    assert window.covers_from == _NOW - timedelta(days=89)
    assert window.covers_from > window.grid_end
    assert ts.grid_starts(window) == []
    runs, errors = ts.build_series("runs", window, [])
    assert runs.points == []
    assert errors.points == []
    assert runs.covers_from == _NOW - timedelta(days=89)


def test_window_straddling_the_retention_floor_starts_at_the_floor() -> None:
    query = _query(
        date_from=_NOW - timedelta(days=100),
        date_to=_NOW - timedelta(days=80),
        bucket="1d",
    )
    window = ts.resolve_window(query, now=_NOW)
    floor = _NOW - timedelta(days=89)
    assert window.covers_from == floor
    starts = ts.grid_starts(window)
    assert starts[0] == floor
    assert len(starts) == 9
    assert ts.sql_params(uuid4(), window)["from"] == "2026-09-04 00:00:00.000"


def test_grid_does_not_zero_fill_before_covers_from() -> None:
    window = ts.ResolvedWindow(
        range_from=_NOW - timedelta(days=120),
        range_to=_NOW,
        grid_end=_NOW,
        observed_at=_NOW,
        bucket="1d",
        sampled=False,
        sample_reason=None,
        covers_from=_NOW - timedelta(days=89),
        statement_from=_NOW - timedelta(days=89),
    )
    starts = ts.grid_starts(window)
    assert starts[0] == window.covers_from
    assert all(start >= window.covers_from for start in starts)
    assert len(starts) == 89
    series = ts.build_series("runs", window, [])
    assert len(series[0].points) == 89
    assert all(point.at >= window.covers_from for point in series[0].points)


def test_first_bucket_is_floored_to_the_bucket_containing_from() -> None:
    """A 12:05–13:05 window groups 12:05 under 12:00; that bar must survive.

    The bar is partial, so it is marked ``complete: false``, and the statement
    lower bound stays 12:05 so the 12:00–12:05 rows are not counted.
    """
    now = datetime(2026, 12, 2, 13, 5, tzinfo=UTC)
    query = _query(
        date_from=datetime(2026, 12, 2, 12, 5, tzinfo=UTC),
        date_to=now,
        bucket="15m",
    )
    window = ts.resolve_window(query, now=now)
    assert window.covers_from == datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    assert window.statement_from == datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    assert ts.grid_starts(window) == [
        datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 2, 12, 15, tzinfo=UTC),
        datetime(2026, 12, 2, 12, 30, tzinfo=UTC),
        datetime(2026, 12, 2, 12, 45, tzinfo=UTC),
        datetime(2026, 12, 2, 13, 0, tzinfo=UTC),
    ]
    # The statement bound is the requested start, not the bucket start.
    assert ts.sql_params(uuid4(), window)["from"] == "2026-12-02 12:05:00.000"
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.complete for point in runs.points] == [False, True, True, True, False]


def test_first_bucket_never_begins_before_the_retention_floor() -> None:
    """Flooring onto the grid must not reach back into deleted retention."""
    now = datetime(2026, 12, 2, 0, 30, tzinfo=UTC)
    # The TTL boundary day is 2026-09-03; the guaranteed floor is the next day.
    query = _query(
        date_from=datetime(2026, 9, 3, 0, 35, tzinfo=UTC),
        date_to=datetime(2026, 9, 6, tzinfo=UTC),
        bucket="1h",
    )
    window = ts.resolve_window(query, now=now)
    assert window.covers_from == datetime(2026, 9, 4, 0, 0, tzinfo=UTC)
    assert window.covers_from >= ts._retention_floor(now)
    assert ts.grid_starts(window)[0] == window.covers_from


def test_window_shorter_than_one_bucket_keeps_the_bucket_it_lands_in() -> None:
    range_from = _NOW - timedelta(minutes=5)
    window = ts.resolve_window(_query(date_to=_NOW, date_from=range_from), now=_NOW)
    # One bar, aligned to the 15-minute boundary that contains the range; the
    # statement still starts at the requested instant and the bar is partial.
    assert ts.grid_starts(window) == [datetime(2026, 12, 1, 23, 45, tzinfo=UTC)]
    assert window.statement_from == range_from
    assert ts.sql_params(uuid4(), window)["from"] == "2026-12-01 23:55:00.000"
    runs, _errors = ts.build_series("runs", window, [])
    assert runs.points[0].complete is False


def test_window_wholly_in_the_future_has_no_points() -> None:
    """Observed at 12:03, a 12:05–12:10 window has no bucket to draw.

    Flooring its lower bound would put a 12:00 bar on the chart carrying
    confirmed zeros for a stretch that has not happened. Nothing in the window
    has elapsed, so the response is the same uncovered shape as a pre-retention
    window: no grid starts and an empty ``points`` list for every metric.
    """
    observed = datetime(2026, 12, 2, 12, 3, tzinfo=UTC)
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 12, 2, 12, 5, tzinfo=UTC),
            date_to=datetime(2026, 12, 2, 12, 10, tzinfo=UTC),
        ),
        now=observed,
    )
    assert window.grid_end == observed
    assert window.covers_from == window.statement_from
    assert window.covers_from >= window.grid_end
    assert ts.grid_starts(window) == []
    # The statement is still org-scoped and still safe: its upper bound is the
    # observation instant, before the requested lower bound, so it matches no row.
    params = ts.sql_params(uuid4(), window)
    assert params["from"] > params["to"]
    for metric in ("runs", "latency", "sessions"):
        series = ts.build_series(metric, window, [])
        assert series, metric
        assert all(item.points == [] for item in series), metric


def test_window_starting_exactly_at_observed_at_has_no_points() -> None:
    """The boundary is inclusive: a bound at ``observed_at`` has zero elapsed span."""
    observed = datetime(2026, 12, 2, 12, 3, tzinfo=UTC)
    window = ts.resolve_window(
        _query(date_from=observed, date_to=observed + timedelta(minutes=5)),
        now=observed,
    )
    assert ts.grid_starts(window) == []
    runs, errors = ts.build_series("runs", window, [])
    assert runs.points == []
    assert errors.points == []


def test_window_containing_the_present_keeps_its_open_bucket() -> None:
    """A range that reaches past ``observed_at`` still draws the bucket now filling.

    Observed at 12:03 inside a 12:00–12:10 request, the 12:00–12:15 bucket holds
    three minutes of real data, so it stays on the chart flagged
    ``complete: false``. Only a lower bound at or after ``observed_at`` — where
    nothing in the window has elapsed — is point-free.
    """
    observed = datetime(2026, 12, 2, 12, 3, tzinfo=UTC)
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
            date_to=datetime(2026, 12, 2, 12, 10, tzinfo=UTC),
        ),
        now=observed,
    )
    assert ts.grid_starts(window) == [datetime(2026, 12, 2, 12, 0, tzinfo=UTC)]
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.complete for point in runs.points] == [False]


def test_fully_elapsed_window_is_unchanged() -> None:
    """A window that ended before ``observed_at`` keeps its whole complete grid."""
    observed = datetime(2026, 12, 2, 12, 3, tzinfo=UTC)
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
            date_to=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        ),
        now=observed,
    )
    assert window.covers_from == datetime(2026, 12, 2, 11, 0, tzinfo=UTC)
    runs, _errors = ts.build_series("runs", window, [])
    assert [point.at for point in runs.points] == [
        datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
        datetime(2026, 12, 2, 11, 15, tzinfo=UTC),
        datetime(2026, 12, 2, 11, 30, tzinfo=UTC),
        datetime(2026, 12, 2, 11, 45, tzinfo=UTC),
    ]
    assert all(point.complete for point in runs.points)
