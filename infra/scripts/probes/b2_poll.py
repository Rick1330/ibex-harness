"""Bounded polling of the trace list and detail surfaces.

The poll loops share one deadline rule: the first attempt always runs, every
later request starts only while the window remains, and each request is bounded
by the remaining budget so a slow response cannot extend the wait.
"""

from __future__ import annotations

import urllib.parse
from datetime import timedelta, timezone
from typing import Any

import b2_constants as const
import b2_trace as trace
from b2_errors import ProbeFailure


def _iso(moment) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _trace_query(probe, request_id: str) -> dict[str, str]:
    return {
        "request_id": request_id,
        "started_after": _iso(probe.started_at - timedelta(seconds=60)),
        "started_before": _iso(probe.utcnow() + timedelta(seconds=60)),
        "limit": "100",
    }


def _with_cursor(query: dict[str, str], cursor: str | None) -> dict[str, str]:
    if cursor is None:
        return query
    return {**query, "cursor": cursor}


def _list_page(probe, step: str, query: dict[str, str], timeout: float | None):
    url = f"/api/operator/traces?{urllib.parse.urlencode(query)}"
    if timeout is None:
        response = probe.edge("a").call("GET", url)
    else:
        response = probe.edge("a").call_bounded("GET", url, timeout)
    if response.status == 503:
        raise trace.TraceListUnavailable()
    if response.status != 200:
        raise ProbeFailure(step, f"trace list returned {response.status}")
    return response.json


def _poll_trace(probe, step: str, query: dict[str, str], timeout: float | None):
    try:
        item = trace.scan_pages(
            lambda cursor: _list_page(probe, step, _with_cursor(query, cursor), timeout),
            query["request_id"],
            probe.org("a").agent_id,
            step,
        )
    except trace.TraceListUnavailable:
        return None, 1
    return item, 0


def _backoff_delay(probe, retries: int) -> float:
    """Bounded exponential backoff with jitter for a 503 retry."""
    exponent = min(max(retries - 1, 0), 5)
    capped = min(const.POLL_INTERVAL_SECONDS * (2 ** exponent), const.MAX_BACKOFF_SECONDS)
    return capped * (0.5 + 0.5 * probe.jitter())


def _poll_expired(step: str, retries_503: int) -> None:
    if retries_503:
        raise ProbeFailure(step, "trace list kept returning 503 until the poll window elapsed")
    raise ProbeFailure(step, "the trace was not observable before the poll window elapsed")


def _wait_for_next_attempt(probe, step: str, deadline: float, retries_503: int) -> None:
    remaining = deadline - probe.monotonic()
    if remaining <= 0:
        _poll_expired(step, retries_503)
    delay = _backoff_delay(probe, retries_503) if retries_503 else const.POLL_INTERVAL_SECONDS
    probe.sleep(min(delay, remaining))


def wait_for_trace(probe, step: str, request_id: str) -> dict[str, Any]:
    """Poll the bounded trace list until exactly one matching item appears."""
    query = _trace_query(probe, request_id)
    deadline = probe.monotonic() + float(probe.config["poll_seconds"])
    attempts = 0
    retries_503 = 0
    while True:
        if attempts and probe.monotonic() >= deadline:
            # The sleep below may consume the rest of the window; never start a
            # request after it has elapsed.
            _poll_expired(step, retries_503)
        timeout = None if attempts == 0 else _remaining_timeout(probe, deadline)
        attempts += 1
        item, retried = _poll_trace(probe, step, query, timeout)
        retries_503 += retried
        if item is not None:
            return {"item": item, "attempts": attempts, "retries_503": retries_503}
        _wait_for_next_attempt(probe, step, deadline, retries_503)
        if probe.monotonic() >= deadline:
            _poll_expired(step, retries_503)


def _remaining_timeout(probe, deadline: float) -> float:
    return max(deadline - probe.monotonic(), 0.001)


