"""Minimal Prometheus HTTP request counters."""

from __future__ import annotations

import time

from prometheus_client import Counter, Histogram
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

REQUESTS = Counter(
    "ibex_api_http_requests_total",
    "Management API HTTP requests",
    ["method", "path", "status"],
)
LATENCY = Histogram(
    "ibex_api_http_request_duration_seconds",
    "Management API HTTP request latency",
    ["method", "path"],
)
# ClickHouse read paths are not covered by the HTTP middleware above: the request
# can succeed at the API boundary while the upstream read is slow. One label only —
# the outcome — so nothing request-derived (org, SQL, parameters, DSN) is exposed.
CLICKHOUSE_REQUESTS = Counter(
    "ibex_api_clickhouse_requests_total",
    "Management API ClickHouse HTTP requests",
    ["outcome"],
)
CLICKHOUSE_LATENCY = Histogram(
    "ibex_api_clickhouse_request_duration_seconds",
    "Management API ClickHouse HTTP request latency",
    ["outcome"],
)


class HTTPMetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        method = request.method
        started = time.perf_counter()
        response = await call_next(request)
        elapsed = time.perf_counter() - started
        # Bound cardinality: matched route templates only; unmatched → "other".
        route = request.scope.get("route")
        template = getattr(route, "path", None)
        label_path = template if isinstance(template, str) else "other"
        REQUESTS.labels(method=method, path=label_path, status=str(response.status_code)).inc()
        LATENCY.labels(method=method, path=label_path).observe(elapsed)
        return response
