"""Golden-signal HTTP metrics middleware tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from prometheus_client import REGISTRY
from support import (
    call_asgi,
    http_scope,
    response_status,
    unique_metric_prefix,
    unregister_collectors,
)

from mcp_runtime import http_metrics as http_metrics_module
from mcp_runtime.http_metrics import (
    HttpMetricSet,
    HTTPMetricsMiddleware,
    build_http_metrics,
)

_MISSING = object()


@pytest.fixture
def http_metrics() -> Iterator[tuple[str, HttpMetricSet]]:
    prefix = unique_metric_prefix("mcp_runtime_http")
    metrics = build_http_metrics(prefix=prefix, service="mcp runtime test")
    try:
        yield prefix, metrics
    finally:
        unregister_collectors(metrics.process_up, metrics.requests, metrics.duration)


def _requests(prefix: str, method: str, route: str, status: str) -> float:
    value = REGISTRY.get_sample_value(
        f"{prefix}_http_requests_total",
        {"method": method, "route": route, "status": status},
    )
    return float(value) if value is not None else 0.0


def _duration_count(prefix: str, method: str, route: str) -> float:
    value = REGISTRY.get_sample_value(
        f"{prefix}_http_request_duration_seconds_count",
        {"method": method, "route": route},
    )
    return float(value) if value is not None else 0.0


def _duration_sum(prefix: str, method: str, route: str) -> float:
    value = REGISTRY.get_sample_value(
        f"{prefix}_http_request_duration_seconds_sum",
        {"method": method, "route": route},
    )
    return float(value) if value is not None else 0.0


@dataclass(frozen=True, slots=True)
class _HttpCase:
    path: str
    method: str
    status: int
    expected_route: str
    app_route: str | None = None
    respond: bool = True
    recorded: bool = True


def test_build_http_metrics_names_labels_buckets_and_process_up(
    http_metrics: tuple[str, HttpMetricSet],
) -> None:
    prefix, metrics = http_metrics

    assert metrics.process_up.describe()[0].name == "ibex_process_up"
    assert REGISTRY.get_sample_value("ibex_process_up") == 1.0
    requests_metric = metrics.requests.describe()[0]
    assert requests_metric.name == f"{prefix}_http_requests"
    assert requests_metric.documentation == "mcp runtime test HTTP requests"
    duration_metric = metrics.duration.describe()[0]
    assert duration_metric.name == f"{prefix}_http_request_duration_seconds"
    assert duration_metric.documentation == "mcp runtime test HTTP request duration"
    assert metrics.requests._labelnames == ("method", "route", "status")
    assert metrics.duration._labelnames == ("method", "route")
    assert tuple(metrics.duration._upper_bounds) == (
        0.005,
        0.01,
        0.025,
        0.05,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
        5.0,
        float("inf"),
    )


async def test_non_http_scope_passes_through_without_metrics(
    http_metrics: tuple[str, HttpMetricSet],
) -> None:
    prefix, metrics = http_metrics
    called: list[str] = []

    async def app(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        called.append(scope["type"])

    middleware = HTTPMetricsMiddleware(app, metrics)
    await call_asgi(middleware, http_scope("/mcp", scope_type="lifespan"))

    assert called == ["lifespan"]
    assert _requests(prefix, "POST", "/mcp", "200") == 0.0
    assert _duration_count(prefix, "POST", "/mcp") == 0.0


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _HttpCase(
                path="/metrics",
                method="GET",
                status=200,
                expected_route="/metrics",
                app_route="/metrics",
                recorded=False,
            ),
            id="metrics-excluded",
        ),
        pytest.param(
            _HttpCase(
                path="/mcp",
                method="POST",
                status=200,
                expected_route="/mcp",
                app_route="/ignored/{id}",
            ),
            id="mcp-collapse-root",
        ),
        pytest.param(
            _HttpCase(
                path="/mcp/",
                method="POST",
                status=200,
                expected_route="/mcp",
                app_route="/ignored/{id}",
            ),
            id="mcp-collapse-trailing-slash",
        ),
        pytest.param(
            _HttpCase(
                path="/mcp/session/123",
                method="POST",
                status=200,
                expected_route="/mcp",
                app_route="/ignored/{id}",
            ),
            id="mcp-collapse-child",
        ),
        pytest.param(
            _HttpCase(
                path="/items/42",
                method="GET",
                status=201,
                expected_route="/items/{item_id}",
                app_route="/items/{item_id}",
            ),
            id="route-template",
        ),
        pytest.param(
            _HttpCase(
                path="/missing",
                method="GET",
                status=404,
                expected_route="<unmatched>",
            ),
            id="unmatched-fallback",
        ),
        pytest.param(
            _HttpCase(
                path="/silent",
                method="GET",
                status=500,
                expected_route="/silent",
                app_route="/silent",
                respond=False,
            ),
            id="missing-response-default-500",
        ),
    ],
)
async def test_http_metrics_request_labeling(
    http_metrics: tuple[str, HttpMetricSet],
    case: _HttpCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix, metrics = http_metrics
    called: list[str] = []
    ticks = iter([10.0, 10.125])
    monkeypatch.setattr(
        http_metrics_module,
        "time",
        SimpleNamespace(perf_counter=lambda: next(ticks)),
    )

    async def app(scope: dict[str, Any], _receive: Any, send: Any) -> None:
        called.append(scope["path"])
        if case.app_route is not None:
            scope["route"] = SimpleNamespace(path=case.app_route)
        if not case.respond:
            return
        await send({"type": "http.response.start", "status": case.status, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    middleware = HTTPMetricsMiddleware(app, metrics)
    messages = await call_asgi(middleware, http_scope(case.path, method=case.method))

    assert called == [case.path]
    if case.respond:
        assert response_status(messages) == case.status
    else:
        assert messages == []

    expected_requests = 1.0 if case.recorded else 0.0
    expected_duration = 1.0 if case.recorded else 0.0
    expected_duration_sum = 0.125 if case.recorded else 0.0
    assert (
        _requests(prefix, case.method, case.expected_route, str(case.status))
        == expected_requests
    )
    assert _duration_count(prefix, case.method, case.expected_route) == expected_duration
    assert (
        _duration_sum(prefix, case.method, case.expected_route)
        == expected_duration_sum
    )


@pytest.mark.parametrize("method", [_MISSING, None, 42])
async def test_method_fallback_to_get(
    http_metrics: tuple[str, HttpMetricSet],
    method: object,
) -> None:
    prefix, metrics = http_metrics

    async def app(scope: dict[str, Any], _receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok", "more_body": False})

    scope = http_scope("/items")
    scope["route"] = SimpleNamespace(path="/items")
    if method is _MISSING:
        scope.pop("method")
    else:
        scope["method"] = method
    middleware = HTTPMetricsMiddleware(app, metrics)
    await call_asgi(middleware, scope)

    assert _requests(prefix, "GET", "/items", "200") == 1.0
    assert _duration_count(prefix, "GET", "/items") == 1.0


async def test_streaming_chunks_record_once_on_final_body(
    http_metrics: tuple[str, HttpMetricSet],
) -> None:
    prefix, metrics = http_metrics
    checks: list[float] = []
    route = "/stream"

    async def app(scope: dict[str, Any], _receive: Any, send: Any) -> None:
        scope["route"] = SimpleNamespace(path=route)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        for _ in range(2):
            await send(
                {"type": "http.response.body", "body": b"x", "more_body": True}
            )
            checks.append(_duration_count(prefix, "GET", route))
        await send({"type": "http.response.body", "body": b"y", "more_body": False})

    middleware = HTTPMetricsMiddleware(app, metrics)
    messages = await call_asgi(middleware, http_scope(route, method="GET"))

    assert checks == [0.0, 0.0]
    assert len(messages) == 4
    assert _requests(prefix, "GET", route, "200") == 1.0
    assert _duration_count(prefix, "GET", route) == 1.0


async def test_downstream_exception_records_500_and_reraises(
    http_metrics: tuple[str, HttpMetricSet],
) -> None:
    prefix, metrics = http_metrics

    async def app(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        scope["route"] = SimpleNamespace(path="/boom")
        raise RuntimeError("boom")

    middleware = HTTPMetricsMiddleware(app, metrics)

    with pytest.raises(RuntimeError, match="boom"):
        await call_asgi(middleware, http_scope("/boom", method="POST"))

    assert _requests(prefix, "POST", "/boom", "500") == 1.0
    assert _duration_count(prefix, "POST", "/boom") == 1.0
