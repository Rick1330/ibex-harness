"""Shared ClickHouse HTTP transport for API read paths.

One client, one row parser, one DSN rule. Both the usage-query service and the
operator timeseries service render typed literals themselves and hand the
finished SQL to this module; nothing here accepts free text as SQL.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from apierror_py import SERVICE_DEGRADED

from app.errors import ApiError

logger = logging.getLogger(__name__)

_JSON_EACH_ROW_SUFFIX = "\nFORMAT JSONEachRow\n"
_CONTENT_TYPE = "text/plain"


@dataclass(frozen=True, slots=True)
class ClickHouseCall:
    """The per-call knobs every ClickHouse read path needs.

    Grouped into one value so the transport keeps a single, readable signature:
    the HTTP budget, the 503 wording, and the log context for a failed call.
    """

    timeout_seconds: float
    failure_message: str
    log_context: str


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


def _endpoint_url(dsn: str, params: Mapping[str, str] | None) -> str:
    """Build the request URL from the DSN without losing its own query options.

    A DSN may already carry options (``?database=ibex&compress=1``) and may or may
    not end in ``/``. Those are parsed and merged rather than appended blindly: the
    old string concatenation produced a second ``?``, which folded every option into
    the first parameter's value.

    Merge policy: options already in the DSN are preserved, including duplicate-free
    ordering, unless a binding names the same ``param_<key>``. A binding wins there
    because that key is what the statement's ``{key:Type}`` placeholder reads; a DSN
    that could override it would silently query different data than the caller bound.
    """
    parts = urlsplit(dsn)
    path = parts.path if parts.path.endswith("/") else f"{parts.path}/"
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if params:
        # The binding is the authority for its own parameter key.
        query.update({f"param_{key}": value for key, value in params.items()})
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), parts.fragment))


async def post_clickhouse_sql(
    dsn: str,
    sql: str,
    call: ClickHouseCall,
    params: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """POST already-rendered SQL to the ClickHouse HTTP interface.

    ``call.timeout_seconds`` is the transport budget and must exceed any
    ``max_execution_time`` the caller sets on the statement.

    ``params`` become ``?param_<name>=<value>`` query parameters, which ClickHouse
    substitutes into ``{name:Type}`` placeholders in the statement. This is the
    parameterised path: values never reach the SQL text.
    """
    try:
        async with httpx.AsyncClient(timeout=call.timeout_seconds) as client:
            url = _endpoint_url(dsn, params)
            resp = await client.post(
                url,
                content=sql + _JSON_EACH_ROW_SUFFIX,
                headers={"Content-Type": _CONTENT_TYPE},
            )
    except httpx.HTTPError as exc:
        logger.warning("%s transport failed: %s", call.log_context, exc)
        raise ApiError(code=SERVICE_DEGRADED, message=call.failure_message) from exc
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
