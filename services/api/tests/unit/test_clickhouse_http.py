"""Unit tests for the shared ClickHouse HTTP helpers."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from apierror_py import SERVICE_DEGRADED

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
