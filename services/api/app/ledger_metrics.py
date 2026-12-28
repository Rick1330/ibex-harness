"""Prometheus instruments for shared idempotency-ledger calls.

Both labels are bounded: ``operation`` is claim/heartbeat/finalize/release and
``outcome`` is ok/error. Nothing request-derived (org, key, body, SQL text) is
exposed.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable

from prometheus_client import Counter, Histogram

LEDGER_REQUESTS = Counter(
    "ibex_api_idempotency_ledger_requests_total",
    "Management API idempotency ledger calls",
    ["operation", "outcome"],
)
LEDGER_LATENCY = Histogram(
    "ibex_api_idempotency_ledger_duration_seconds",
    "Management API idempotency ledger call latency",
    ["operation", "outcome"],
)

def _record(operation: str, outcome: str, started: float) -> None:
    LEDGER_LATENCY.labels(operation=operation, outcome=outcome).observe(
        time.perf_counter() - started
    )
    LEDGER_REQUESTS.labels(operation=operation, outcome=outcome).inc()


async def observed_ledger[T](operation: str, call: Awaitable[T]) -> T:
    """Await one ledger call, recording its latency and outcome."""
    started = time.perf_counter()
    try:
        result = await call
    except BaseException:
        _record(operation, "error", started)
        raise
    _record(operation, "ok", started)
    return result


__all__ = ["LEDGER_LATENCY", "LEDGER_REQUESTS", "observed_ledger"]
