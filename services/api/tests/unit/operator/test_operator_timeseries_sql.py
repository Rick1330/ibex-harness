"""SQL template, parameter binding, millisecond snapping, and refusal tests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from apierror_py import SERVICE_DEGRADED, VALIDATION_ERROR

from app.errors import ApiError
from app.schemas.operator_timeseries import OperatorTimeseriesQuery
from app.services import operator_timeseries as ts
from tests.unit.operator._timeseries_support import (
    _NOW,
    _fake_clickhouse,
    _query,
    _window,
)

_ALIGNED_NOW = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)


@dataclass(frozen=True)
class _AlignedBoundCase:
    """One aligned bound: the query, the bound, the snapper that keeps it, and its parameter."""

    query: OperatorTimeseriesQuery
    bound: datetime
    snap: Callable[[datetime], datetime]
    key: str
    expected: str


def test_sql_binds_org_and_every_metric_expression() -> None:
    """The statement carries placeholders only; the values travel as parameters."""
    org_id = uuid4()
    window = _window(bucket="1h")
    runs_sql = ts.sql_for("runs")
    assert "org_id = toUUID({org:String})" in runs_sql
    assert "count() AS runs" in runs_sql
    assert "countIf(status_code >= 400 OR error_code != '') AS errors" in runs_sql
    assert "is_complete" not in runs_sql
    assert "SETTINGS max_execution_time = {max_execution_seconds:UInt32}" in runs_sql
    assert "FROM ibex.llm_traces" in runs_sql
    assert "toDateTime64({from:String}, 3, 'UTC')" in runs_sql
    assert "toDateTime64({to:String}, 3, 'UTC')" in runs_sql
    assert "toIntervalSecond({sec:UInt32})" in runs_sql

    params = ts.sql_params(org_id, window)
    assert params["org"] == str(org_id)
    assert params["sec"] == "3600"
    assert params["from"] == "2026-12-01 00:00:00.000"
    # No value is ever formatted into the statement itself.
    assert str(org_id) not in runs_sql
    assert "2026-12-01" not in runs_sql

    latency_sql = ts.sql_for("latency")
    assert "quantileTDigest(0.5)(total_latency_ms) AS latency_p50" in latency_sql
    assert "quantileTDigest(0.95)(total_latency_ms) AS latency_p95" in latency_sql
    assert "count() AS n" in latency_sql

    sessions_sql = ts.sql_for("sessions")
    assert "uniqExact(session_id) AS sessions" in sessions_sql

    assert ts.sql_params(org_id, _window(bucket="15m"))["sec"] == "900"
    assert ts.sql_params(org_id, _window(bucket="6h"))["sec"] == "21600"
    assert ts.sql_params(org_id, _window(bucket="1d"))["sec"] == "86400"


def test_sub_millisecond_from_rounds_up_onto_the_stored_grid() -> None:
    """A 500µs start snaps up to ``.001``; truncating would count ``.000`` rows."""
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    range_from = datetime(2026, 12, 2, 12, 0, 0, 500, tzinfo=UTC)
    window = ts.resolve_window(
        _query(date_from=range_from, date_to=observed, bucket="15m"), now=observed
    )
    assert window.statement_from == range_from
    assert ts.sql_params(uuid4(), window)["from"] == "2026-12-02 12:00:00.001"


@pytest.mark.parametrize(
    "case",
    [
        _AlignedBoundCase(
            query=_query(
                date_from=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
                date_to=_ALIGNED_NOW,
                bucket="15m",
            ),
            bound=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
            snap=ts._ceil_ms,
            key="from",
            expected="2026-12-02 12:00:00.000",
        ),
        _AlignedBoundCase(
            query=_query(
                date_from=datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
                date_to=datetime(2026, 12, 2, 12, 4, tzinfo=UTC),
                bucket="15m",
            ),
            bound=datetime(2026, 12, 2, 12, 4, tzinfo=UTC),
            snap=ts._floor_ms,
            key="to",
            expected="2026-12-02 12:04:00.000",
        ),
    ],
    ids=["from", "to"],
)
def test_aligned_bound_is_byte_identical(case: _AlignedBoundCase) -> None:
    """Snapping an aligned bound is a no-op, so the bound parameter stays byte-identical."""
    window = ts.resolve_window(case.query, now=_ALIGNED_NOW)
    assert case.snap(case.bound) == case.bound
    param = ts.sql_params(uuid4(), window)[case.key]
    assert param == ts._fmt_ts(case.bound)
    assert param == case.expected


def test_sub_millisecond_to_floors_onto_the_stored_grid() -> None:
    """The upper bound is exclusive, so ``.0005`` floors: ``.001`` would pass ``to``."""
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    range_to = datetime(2026, 12, 2, 12, 4, 0, 500, tzinfo=UTC)
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
            date_to=range_to,
            bucket="15m",
        ),
        now=observed,
    )
    assert window.grid_end == range_to
    assert ts.sql_params(uuid4(), window)["to"] == "2026-12-02 12:04:00.000"


def test_microsecond_from_and_aligned_to_keep_both_bounds_ordered() -> None:
    observed = datetime(2026, 12, 2, 12, 5, tzinfo=UTC)
    window = ts.resolve_window(
        _query(
            date_from=datetime(2026, 12, 2, 12, 0, 0, 500, tzinfo=UTC),
            date_to=datetime(2026, 12, 2, 12, 4, tzinfo=UTC),
            bucket="15m",
        ),
        now=observed,
    )
    params = ts.sql_params(uuid4(), window)
    assert params["from"] == "2026-12-02 12:00:00.001"
    assert params["to"] == "2026-12-02 12:04:00.000"
    # ISO-like strings sort chronologically, so the statement window is non-empty.
    assert params["from"] < params["to"]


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


@pytest.mark.asyncio
async def test_missing_org_is_refused() -> None:
    query = _query()
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(None, query)  # type: ignore[arg-type]
    assert exc.value.code == VALIDATION_ERROR


@pytest.mark.asyncio
async def test_unconfigured_clickhouse_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLICKHOUSE_HTTP_URL", raising=False)
    monkeypatch.delenv("IBEX_CLICKHOUSE_HTTP_URL", raising=False)
    query = _query()
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), query, now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED
    assert "ClickHouse" in exc.value.message


@pytest.mark.asyncio
async def test_clickhouse_error_is_a_503_not_an_empty_series(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _fake_clickhouse(500, "boom"))
    query = _query()
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), query, now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED


@pytest.mark.asyncio
async def test_non_json_clickhouse_body_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr(ts, "post_clickhouse_sql", _fake_clickhouse(200, "not-json\n"))
    query = _query()
    with pytest.raises(ApiError) as exc:
        await ts.read_operator_timeseries(uuid4(), query, now=_NOW)
    assert exc.value.code == SERVICE_DEGRADED
