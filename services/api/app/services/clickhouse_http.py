"""Shared ClickHouse HTTP transport for API read paths.

One client, one row parser, one DSN rule. Both the usage-query service and the
operator timeseries service render typed literals themselves and hand the
finished SQL to this module; nothing here accepts free text as SQL.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx
from apierror_py import SERVICE_DEGRADED

from app.errors import ApiError

logger = logging.getLogger(__name__)

_JSON_EACH_ROW_SUFFIX = "\nFORMAT JSONEachRow\n"
_CONTENT_TYPE = "text/plain"


def clickhouse_dsn(explicit: str | None = None) -> str | None:
    """Return the ClickHouse HTTP endpoint: explicit first, then the shared env."""
    return (
        explicit
        or os.environ.get("CLICKHOUSE_HTTP_URL")
        or os.environ.get("IBEX_CLICKHOUSE_HTTP_URL")
    )


def require_clickhouse_dsn(explicit: str | None, *, failure_message: str) -> str:
    dsn = clickhouse_dsn(explicit)
    if not dsn:
        raise ApiError(code=SERVICE_DEGRADED, message=failure_message)
    return dsn


async def post_clickhouse_sql(
    dsn: str,
    safe_sql: str,
    *,
    timeout_seconds: float,
    failure_message: str,
    log_context: str,
) -> tuple[int, str]:
    """POST already-rendered SQL to the ClickHouse HTTP interface.

    ``timeout_seconds`` is the transport budget and must exceed any
    ``max_execution_time`` the caller sets on the statement.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(
                dsn.rstrip("/") + "/",
                content=safe_sql + _JSON_EACH_ROW_SUFFIX,
                headers={"Content-Type": _CONTENT_TYPE},
            )
    except httpx.HTTPError as exc:
        logger.warning("%s transport failed: %s", log_context, exc)
        raise ApiError(code=SERVICE_DEGRADED, message=failure_message) from exc
    return resp.status_code, resp.text


def parse_clickhouse_rows(
    status_code: int,
    body: str,
    *,
    failure_message: str,
    log_context: str = "clickhouse query",
) -> list[dict[str, Any]]:
    """Parse a JSONEachRow response body; any transport-level failure is a 503."""
    if status_code >= 400:
        logger.warning("%s failed status=%s", log_context, status_code)
        raise ApiError(code=SERVICE_DEGRADED, message=failure_message)
    rows: list[dict[str, Any]] = []
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ApiError(code=SERVICE_DEGRADED, message=failure_message) from exc
    return rows
