"""Unit tests for the shared ClickHouse HTTP helpers."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from apierror_py import SERVICE_DEGRADED
from prometheus_client import REGISTRY

from app.errors import ApiError
from app.services import clickhouse_http as ch


def _client(resp: Any = None, side_effect: Exception | None = None) -> MagicMock:
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=resp, side_effect=side_effect)
    return client


def test_dsn_prefers_explicit_then_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://env-clickhouse:8123")
    assert ch.clickhouse_dsn("http://explicit:8123") == "http://explicit:8123"
    assert ch.clickhouse_dsn(None) == "http://env-clickhouse:8123"
    assert ch.clickhouse_dsn("") == "http://env-clickhouse:8123"


def test_dsn_falls_back_to_the_ibex_prefixed_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CLICKHOUSE_HTTP_URL", raising=False)
    monkeypatch.setenv("IBEX_CLICKHOUSE_HTTP_URL", "http://ibex-env:8123")
    assert ch.clickhouse_dsn(None) == "http://ibex-env:8123"


def test_require_dsn_refuses_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLICKHOUSE_HTTP_URL", raising=False)
    monkeypatch.delenv("IBEX_CLICKHOUSE_HTTP_URL", raising=False)
    with pytest.raises(ApiError) as exc:
        ch.require_clickhouse_dsn(None, failure_message="unavailable")
    assert exc.value.code == SERVICE_DEGRADED


_CALL = ch.ClickHouseCall(
    timeout_seconds=5.0,
    failure_message="unavailable",
    log_context="clickhouse test",
)


@pytest.mark.asyncio
async def test_post_appends_the_json_each_row_format_and_timeout() -> None:
    resp = MagicMock(status_code=200, text='{"x":1}\n')
    client = _client(resp)
    with patch("httpx.AsyncClient", return_value=client) as factory:
        status, body = await ch.post_clickhouse_sql("http://clickhouse:8123/", "SELECT 1", _CALL)
    assert (status, body) == (200, '{"x":1}\n')
    assert factory.call_args.kwargs["timeout"] == 5.0
    kwargs = client.post.call_args.kwargs
    assert kwargs["content"] == "SELECT 1\nFORMAT JSONEachRow\n"
    assert kwargs["headers"] == {"Content-Type": "text/plain"}


@pytest.mark.asyncio
async def test_post_sends_parameters_outside_the_statement() -> None:
    resp = MagicMock(status_code=200, text="")
    client = _client(resp)
    with patch("httpx.AsyncClient", return_value=client):
        await ch.post_clickhouse_sql(
            "http://clickhouse:8123", "SELECT {org:String}", _CALL, {"org": "abc"}
        )
    url = client.post.call_args.args[0]
    assert url == "http://clickhouse:8123/?param_org=abc"
    assert "abc" not in client.post.call_args.kwargs["content"]


def test_endpoint_url_keeps_a_dsn_without_options() -> None:
    assert ch._endpoint_url("http://host:8123", {"org": "abc"}) == (
        "http://host:8123/?param_org=abc"
    )


def test_endpoint_url_preserves_existing_dsn_options() -> None:
    url = ch._endpoint_url("http://host:8123/?database=ibex&compress=1", {"org": "abc"})
    assert url == "http://host:8123/?database=ibex&compress=1&param_org=abc"
    assert url.count("?") == 1


def test_endpoint_url_does_not_double_the_path_slash() -> None:
    assert ch._endpoint_url("http://host:8123/", {"org": "abc"}) == (
        "http://host:8123/?param_org=abc"
    )
    assert ch._endpoint_url("http://host:8123/?database=ibex", None) == (
        "http://host:8123/?database=ibex"
    )


def test_endpoint_url_binding_shadows_only_its_own_parameter_key() -> None:
    url = ch._endpoint_url(
        "http://host:8123/?database=ibex&param_org=dsn", {"org": "session"}
    )
    assert url == "http://host:8123/?database=ibex&param_org=session"


@pytest.mark.asyncio
async def test_transport_failure_is_a_503() -> None:
    client = _client(side_effect=httpx.ConnectError("down"))
    with (
        patch("httpx.AsyncClient", return_value=client),
        pytest.raises(ApiError) as exc,
    ):
        await ch.post_clickhouse_sql("http://clickhouse:8123", "SELECT 1", _CALL)
    assert exc.value.code == SERVICE_DEGRADED


def _counter(outcome: str) -> float:
    value = REGISTRY.get_sample_value(
        "ibex_api_clickhouse_requests_total", {"outcome": outcome}
    )
    return value or 0.0


def _histogram_sample(outcome: str, suffix: str) -> float:
    value = REGISTRY.get_sample_value(
        f"ibex_api_clickhouse_request_duration_seconds_{suffix}", {"outcome": outcome}
    )
    return value or 0.0


def _clickhouse_samples() -> list[Any]:
    return [
        sample
        for metric in REGISTRY.collect()
        if metric.name.startswith("ibex_api_clickhouse_")
        for sample in metric.samples
    ]


@pytest.mark.asyncio
async def test_success_observes_ok_with_a_duration() -> None:
    resp = MagicMock(status_code=200, text='{"x":1}\n')
    client = _client(resp)
    requests_before = _counter("ok")
    count_before = _histogram_sample("ok", "count")
    sum_before = _histogram_sample("ok", "sum")
    with patch("httpx.AsyncClient", return_value=client):
        await ch.post_clickhouse_sql("http://clickhouse:8123", "SELECT 1", _CALL)
    assert _counter("ok") == requests_before + 1
    assert _histogram_sample("ok", "count") == count_before + 1
    assert _histogram_sample("ok", "sum") > sum_before


@pytest.mark.asyncio
async def test_transport_failure_observes_failed() -> None:
    client = _client(side_effect=httpx.ConnectError("down"))
    failed_before = _counter("failed")
    with (
        patch("httpx.AsyncClient", return_value=client),
        pytest.raises(ApiError),
    ):
        await ch.post_clickhouse_sql("http://clickhouse:8123", "SELECT 1", _CALL)
    assert _counter("failed") == failed_before + 1


@pytest.mark.asyncio
async def test_non_2xx_observes_failed_and_still_returns_to_the_caller() -> None:
    resp = MagicMock(status_code=500, text="boom")
    client = _client(resp)
    failed_before = _counter("failed")
    ok_before = _counter("ok")
    with patch("httpx.AsyncClient", return_value=client):
        status, body = await ch.post_clickhouse_sql(
            "http://clickhouse:8123", "SELECT 1", _CALL
        )
    assert (status, body) == (500, "boom")
    assert _counter("failed") == failed_before + 1
    assert _counter("ok") == ok_before


@pytest.mark.asyncio
async def test_clickhouse_metrics_carry_only_the_outcome_label() -> None:
    resp = MagicMock(status_code=200, text="")
    client = _client(resp)
    with patch("httpx.AsyncClient", return_value=client):
        await ch.post_clickhouse_sql(
            "http://clickhouse:8123", "SELECT {org:String}", _CALL, {"org": "tenant-secret"}
        )
    samples = _clickhouse_samples()
    assert samples, "no ClickHouse metric series was recorded"
    for sample in samples:
        # Histogram buckets add ``le``; every other label must be the outcome.
        assert set(sample.labels) - {"le"} == {"outcome"}
        for name, value in sample.labels.items():
            if name != "le":
                assert value in {"ok", "failed"}


@pytest.mark.asyncio
async def test_parse_rows_accepts_blank_lines_and_empty_bodies() -> None:
    assert ch.parse_clickhouse_rows(200, "", failure_message="unavailable") == []
    assert ch.parse_clickhouse_rows(200, '\n{"x":1}\n\n', failure_message="unavailable") == [
        {"x": 1}
    ]


@pytest.mark.parametrize(("status", "body"), [(500, "boom"), (200, "not-json\n")])
def test_parse_rows_failure_is_a_503(status: int, body: str) -> None:
    with pytest.raises(ApiError) as exc:
        ch.parse_clickhouse_rows(status, body, failure_message="unavailable")
    assert exc.value.code == SERVICE_DEGRADED
