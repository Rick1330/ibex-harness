"""Mounted-route contract tests for operator.timeseries.read.v1."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from authclient.permissions import OPERATOR_METADATA_READ

from app.auth.client import StaticTokenValidator, ValidateResult
from app.deps import operator_org_session
from app.main import create_app
from app.route_policy import ROUTE_POLICY, executable_dependency_gaps, policy_keys
from tests.unit.operator.conftest import create_operator_app, operator_settings

_PATH = "/v1/operator/timeseries"
_WINDOW = {
    "from": "2026-11-30T00:00:00Z",
    "to": "2026-12-01T00:00:00Z",
    "bucket": "6h",
}


def _recent_window() -> tuple[dict[str, str], datetime]:
    """A window aligned to 6h buckets that ends at the current 6h boundary."""
    now = datetime.now(UTC)
    to_moment = now.replace(hour=now.hour - now.hour % 6, minute=0, second=0, microsecond=0)
    from_moment = to_moment - timedelta(hours=24)
    params = {
        "from": from_moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": to_moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bucket": "6h",
    }
    return params, from_moment


def _validator(org_id: Any, permissions: int = OPERATOR_METADATA_READ) -> StaticTokenValidator:
    return StaticTokenValidator(
        {
            "ibex_pat_test_secret": ValidateResult(
                org_id=org_id, permissions=permissions, user_id="u1"
            )
        }
    )


def _login(client: Any) -> None:
    response = client.post("/v1/operator/session/login", json={"pat": "ibex_pat_test_secret"})
    assert response.status_code == 200, response.text


def _override_session(app: Any) -> None:
    app.dependency_overrides[operator_org_session] = lambda: None


def _patch_clickhouse(
    monkeypatch: pytest.MonkeyPatch,
    captured: list[str],
    rows: list[dict[str, Any]],
    captured_params: list[dict[str, str]] | None = None,
) -> None:
    async def _post(
        _dsn: str,
        sql: str,
        _call: Any,
        params: dict[str, str] | None = None,
        **_kwargs: Any,
    ) -> tuple[int, str]:
        captured.append(sql)
        if captured_params is not None:
            captured_params.append(dict(params or {}))
        return 200, "\n".join(json.dumps(row) for row in rows)

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr("app.services.operator_timeseries.post_clickhouse_sql", _post)


def _row(epoch: int, runs: str = "12", errors: str = "2", n: str = "12") -> dict[str, Any]:
    return {"bucket_epoch": str(epoch), "runs": runs, "errors": errors, "n": n}


def test_timeseries_requires_a_verified_operator_cookie() -> None:
    with create_operator_app() as (_, client):
        response = client.get(_PATH, params={"metric": "runs"})
    assert response.status_code == 401


def test_timeseries_requires_the_metadata_permission() -> None:
    with create_operator_app(validator=_validator(uuid4(), permissions=0)) as (_, client):
        _login(client)
        response = client.get(_PATH, params={"metric": "runs"})
    assert response.status_code == 403


def test_timeseries_returns_the_frozen_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_id = uuid4()
    captured: list[str] = []
    captured_params: list[dict[str, str]] = []
    window, first_bucket = _recent_window()
    _patch_clickhouse(monkeypatch, captured, [_row(int(first_bucket.timestamp()))], captured_params)
    with create_operator_app(validator=_validator(org_id)) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(_PATH, params={"metric": "runs", **window})
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "schema_version",
        "metric",
        "bucket",
        "sampled",
        "sample_reason",
        "from",
        "to",
        "observed_at",
        "series",
    }
    assert body["schema_version"] == "operator.timeseries.read.v1"
    assert body["metric"] == "runs"
    assert body["bucket"] == "6h"
    assert body["sampled"] is False
    assert body["sample_reason"] is None
    assert body["from"] == window["from"]
    assert body["to"] == window["to"]
    assert [series["key"] for series in body["series"]] == ["runs", "errors"]
    assert body["series"][0]["unit"] == "runs"
    assert body["series"][1]["unit"] == "count"
    assert [point["value"] for point in body["series"][0]["points"]] == [12, 0, 0, 0]
    assert [point["n"] for point in body["series"][0]["points"]] == [12, 0, 0, 0]
    assert [point["value"] for point in body["series"][1]["points"]] == [2, 0, 0, 0]
    assert response.headers["cache-control"] == "no-store"
    assert captured
    assert "org_id = toUUID({org:String})" in captured[0]
    assert captured_params
    assert captured_params[0]["org"] == str(org_id)


def _assert_rejected_before_clickhouse(
    monkeypatch: pytest.MonkeyPatch, params: dict[str, str]
) -> dict[str, Any]:
    """Issue one request the grammar must refuse, with ClickHouse stubbed out.

    Asserts the shared outcome — a 400 validation error and no statement reaching
    ClickHouse — and returns the error envelope so each test can pin its own reason.
    """
    captured: list[str] = []
    _patch_clickhouse(monkeypatch, captured, [])
    with create_operator_app(validator=_validator(uuid4())) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(_PATH, params=params)
    assert response.status_code == 400, response.text
    error: dict[str, Any] = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert captured == []
    return error


@pytest.mark.parametrize(
    "params",
    [
        {"metric": "runs", "org_id": str(uuid4())},
        {"metric": "runs", "tenant": "other"},
    ],
)
def test_unknown_query_parameters_are_rejected(
    monkeypatch: pytest.MonkeyPatch, params: dict[str, str]
) -> None:
    error = _assert_rejected_before_clickhouse(monkeypatch, params)
    (unknown,) = set(params) - {"metric", "from", "to", "bucket"}
    assert error["field_errors"][0]["field"] == f"query.{unknown}"
    assert error["field_errors"][0]["message"] == "Extra inputs are not permitted"


@pytest.mark.parametrize(
    ("params", "expected_field"),
    [
        ({}, "query.metric"),
        ({"metric": "requests"}, "query.metric"),
        ({"metric": "runs", "bucket": "5m"}, "query.bucket"),
        ({"metric": "runs", "from": "2026-11-30T00:00:00"}, "query.from"),
    ],
)
def test_invalid_query_values_are_rejected_before_clickhouse(
    monkeypatch: pytest.MonkeyPatch, params: dict[str, str], expected_field: str
) -> None:
    error = _assert_rejected_before_clickhouse(monkeypatch, params)
    assert [field["field"] for field in error["field_errors"]] == [expected_field]


@pytest.mark.parametrize(
    ("params", "expected_message"),
    [
        (
            {"metric": "runs", "from": "2026-12-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"},
            "Invalid timeseries time range",
        ),
        (
            {"metric": "runs", "from": "2026-08-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"},
            "exceeds maximum of 90 days",
        ),
    ],
)
def test_invalid_window_is_rejected_before_clickhouse(
    monkeypatch: pytest.MonkeyPatch, params: dict[str, str], expected_message: str
) -> None:
    error = _assert_rejected_before_clickhouse(monkeypatch, params)
    assert expected_message in error["message"]


def test_clickhouse_failure_returns_503_not_an_empty_series(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _failed(*_args: Any, **_kwargs: Any) -> tuple[int, str]:
        return 500, "boom"

    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://clickhouse.invalid:8123")
    monkeypatch.setattr("app.services.operator_timeseries.post_clickhouse_sql", _failed)
    with create_operator_app(validator=_validator(uuid4())) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(_PATH, params={"metric": "runs", **_WINDOW})
    assert response.status_code == 503, response.text
    body = response.json()
    assert body["error"]["code"] == "SERVICE_DEGRADED"
    assert "series" not in body


def test_unconfigured_clickhouse_returns_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CLICKHOUSE_HTTP_URL", raising=False)
    monkeypatch.delenv("IBEX_CLICKHOUSE_HTTP_URL", raising=False)
    with create_operator_app(validator=_validator(uuid4())) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(_PATH, params={"metric": "runs", **_WINDOW})
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "SERVICE_DEGRADED"


def test_expired_window_returns_a_gap_not_confirmed_zeros(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A window past retention is uncovered; the console reads that from covers_from."""
    captured: list[str] = []
    _patch_clickhouse(monkeypatch, captured, [_row(0)])
    with create_operator_app(validator=_validator(uuid4())) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(
            _PATH,
            params={
                "metric": "runs",
                "from": "2025-01-01T00:00:00Z",
                "to": "2025-01-02T00:00:00Z",
                "bucket": "6h",
            },
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["series"][0]["points"] == []
    assert datetime.fromisoformat(body["series"][0]["covers_from"]) > datetime.fromisoformat(
        body["to"]
    )


def test_timeseries_is_registered_with_its_operator_guard() -> None:
    key = ("GET", _PATH)
    assert key in policy_keys()
    row = next(row for row in ROUTE_POLICY if (row["method"], row["path"]) == key)
    assert row["auth_source"] == "operator_session"
    assert executable_dependency_gaps(create_app()) == ()


def test_settings_without_a_clickhouse_field_still_resolve_the_env_dsn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLICKHOUSE_HTTP_URL", "http://env-clickhouse:8123")
    settings = operator_settings()
    assert getattr(settings, "clickhouse_http_url", None) is None
    from app.services.clickhouse_http import clickhouse_dsn

    assert clickhouse_dsn(getattr(settings, "clickhouse_http_url", None)) == (
        "http://env-clickhouse:8123"
    )


def test_window_defaults_are_applied_when_bounds_are_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[str] = []
    _patch_clickhouse(monkeypatch, captured, [])
    with create_operator_app(validator=_validator(uuid4())) as (app, client):
        _override_session(app)
        _login(client)
        response = client.get(_PATH, params={"metric": "sessions"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bucket"] == "15m"
    assert body["sampled"] is False
    observed = datetime.fromisoformat(body["observed_at"])
    assert datetime.fromisoformat(body["to"]) == observed
    assert datetime.fromisoformat(body["from"]) == (
        observed - timedelta(hours=24)
    )
