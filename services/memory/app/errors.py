"""HTTP error handlers -> stable IBEX error envelope.

The response body is ``{"error": {...}}`` matching
``packages/apierror_py/src/apierror_py/envelope.py`` and the management API.
409 responses also carry a legacy ``detail`` mirror of the sanitized error
fields for pre-envelope extraction workers.

This module also guarantees two things about exceptions the memory HTTP surface
does not handle:

* The **response** never carries exception text, type, or stack detail. Either
  can echo memory content or SQL with bound parameters.
* This handler's own log record carries the exception type, the request method,
  the route path and the request id. The request body, query and headers are
  never logged, and ``exc_info`` is not passed, so that record holds no
  traceback.

It does **not** keep exception text out of the process log. FastAPI registers this
handler for ``Exception``, so it runs inside Starlette's ``ServerErrorMiddleware``,
which re-raises the exception after the response has been sent
(``starlette/middleware/errors.py``:186 in Starlette 1.6.0) so the ASGI server can
log it. Uvicorn then logs ``Exception in ASGI application`` with the full
traceback, whose final line is ``RuntimeError: <message>``.

That is a rule for raise sites rather than a suppression: an exception **message**
must not embed memory content, SQL with bound parameters, or any other tenant data,
because the message can reach the ASGI server's log. Log the identifier, not the
content. ``TestClient(raise_server_exceptions=False)`` never observes that path,
so a test that only asserts on this handler cannot prove the log is clean.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from apierror_py import (
    INSUFFICIENT_PERMISSIONS,
    INTERNAL_ERROR,
    INVALID_TOKEN,
    METHOD_NOT_ALLOWED,
    NOT_FOUND,
    SERVICE_DEGRADED,
    VALIDATION_ERROR,
    EnvelopeOpts,
    FieldError,
    build_envelope,
)
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.reqid import require_current, set_current

logger = logging.getLogger(__name__)

_INTERNAL_MESSAGE = "An unexpected error occurred"


@dataclass(frozen=True, slots=True)
class ErrorResponseOpts:
    """Optional error response fields (keeps envelope_response arity small)."""

    status_code: int
    detail: str | None = None
    field_errors: list[FieldError] | None = None
    extra: Mapping[str, Any] | None = None
    headers: Mapping[str, str] | None = None


def _legacy_conflict_detail(error: Mapping[str, Any]) -> dict[str, Any]:
    """Return the pre-envelope 409 ``detail`` mirror without request metadata."""
    return {
        key: value
        for key, value in error.items()
        if key not in ("request_id", "timestamp")
    }


def envelope_response(
    *,
    code: str,
    message: str,
    opts: ErrorResponseOpts,
) -> JSONResponse:
    """Build a JSON error response with the current request id and header."""
    request_id = require_current()
    payload = build_envelope(
        code=code,
        message=message,
        request_id=request_id,
        opts=EnvelopeOpts(
            detail=None if opts.detail is None else f"{opts.detail}",
            field_errors=opts.field_errors,
        ),
    )
    error = payload["error"]
    for key, value in (opts.extra or {}).items():
        error.setdefault(key, value)
    if opts.status_code == 409:
        # Rolling-upgrade compatibility: old extraction workers read only
        # payload["detail"]["code"], so mirror the sanitized error fields.
        payload = {**payload, "detail": _legacy_conflict_detail(error)}
    response_headers = {
        name: value
        for name, value in (opts.headers or {}).items()
        if name.lower() != "x-request-id"
    }
    response_headers["X-Request-ID"] = request_id
    return JSONResponse(
        status_code=opts.status_code,
        content=payload,
        headers=response_headers,
    )


def _code_for_http_status(status_code: int) -> str:
    if status_code == 401:
        return INVALID_TOKEN
    if status_code == 403:
        return INSUFFICIENT_PERMISSIONS
    if status_code == 404:
        return NOT_FOUND
    if status_code == 405:
        return METHOD_NOT_ALLOWED
    if status_code == 503:
        return SERVICE_DEGRADED
    if status_code >= 500:
        return INTERNAL_ERROR
    return VALIDATION_ERROR


def _mapped_http_detail(
    exc: StarletteHTTPException,
) -> tuple[str, str, dict[str, Any]] | None:
    """Return ``(code, message, extra)`` for a mapping detail with both keys."""
    # Mapping class pattern is equivalent to isinstance(detail, Mapping) and
    # accepts dict subclasses (e.g. OrderedDict) as well as plain dict.
    match exc.detail:
        case Mapping() as raw_detail:
            detail = dict(raw_detail)
        case _:
            return None
    if "code" not in detail or "message" not in detail:
        return None
    code = f"{detail['code']}"
    message = f"{detail['message']}"
    extra = {
        key: value
        for key, value in detail.items()
        if key not in ("code", "message")
    }
    return code, message, extra


def http_exception_handler(
    _request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Map Starlette/FastAPI HTTPException into the IBEX envelope."""
    headers = dict(exc.headers or {})
    mapped = _mapped_http_detail(exc)
    if mapped is not None:
        code, message, extra = mapped
        return envelope_response(
            code=code,
            message=message,
            opts=ErrorResponseOpts(
                status_code=exc.status_code,
                extra=extra,
                headers=headers,
            ),
        )
    return envelope_response(
        code=_code_for_http_status(exc.status_code),
        message=f"{exc.detail}",
        opts=ErrorResponseOpts(
            status_code=exc.status_code,
            headers=headers,
        ),
    )


def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render an unexpected exception as the stable 500 JSON envelope."""
    # AGENTS.md §8.1 requires every REST error to use the documented envelope.
    # FastAPI handles ``RequestValidationError`` explicitly (``app.http_validation``),
    # but an unhandled exception falls through to Starlette's
    # ``ServerErrorMiddleware``, which renders a plain-text ``Internal Server Error``
    # body that no client can parse.
    #
    # Only the exception type, method, route path and request id reach *this*
    # record: the request body, query, and headers can carry memory content and
    # are never logged, and ``exc_info`` is omitted so no traceback is attached
    # here. The ASGI server still logs the re-raised exception (see the module
    # docstring), which is why ``str(exc)`` must never carry content.
    request_id = require_current()
    set_current(request_id)
    logger.error(
        "unhandled exception type=%s method=%s path=%s request_id=%s",
        type(exc).__name__,
        request.method,
        request.url.path,
        request_id,
    )
    # The response carries no exception text, type, or stack detail: either can
    # echo memory content or SQL.
    return envelope_response(
        code=INTERNAL_ERROR,
        message=_INTERNAL_MESSAGE,
        opts=ErrorResponseOpts(status_code=500),
    )
