"""HTTP validation error envelope for memory API routes."""

from __future__ import annotations

from typing import Any

from apierror_py import (
    VALIDATION_ERROR,
    EnvelopeOpts,
    FieldError,
    build_envelope,
    field_error,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.requests import Request

from app.reqid import require_current


def _field_path(loc: tuple[Any, ...]) -> str:
    parts: list[str] = []
    for item in loc:
        if item in ("body", "query", "path", "header"):
            continue
        parts.append(str(item))
    return ".".join(parts) if parts else "request"


def validation_error_response(exc: RequestValidationError) -> JSONResponse:
    field_errors: list[FieldError] = [
        field_error(
            field=_field_path(tuple(err.get("loc", ()))),
            code=f"{err.get('type', 'validation_error')}",
            message=f"{err.get('msg', 'invalid value')}",
        )
        for err in exc.errors()
    ]
    request_id = require_current()
    payload = build_envelope(
        code=VALIDATION_ERROR,
        message="Request validation failed",
        request_id=request_id,
        opts=EnvelopeOpts(
            detail="One or more fields failed validation",
            field_errors=field_errors,
        ),
    )
    return JSONResponse(
        status_code=400,
        content=payload,
        headers={"X-Request-ID": request_id},
    )


def request_validation_error_handler(
    _: Request, exc: RequestValidationError
) -> JSONResponse:
    return validation_error_response(exc)
