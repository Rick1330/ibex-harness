"""IBEX HTTP error envelope response models for OpenAPI and generated clients."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, HttpUrl

from app.schemas.response_base import ClosedResponseModel


class ErrorField(ClosedResponseModel):
    field: str = Field(min_length=1)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ErrorBody(ClosedResponseModel):
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    timestamp: datetime
    detail: str | None = None
    docs_url: HttpUrl | None = None
    field_errors: list[ErrorField] | None = None


class ErrorEnvelope(ClosedResponseModel):
    error: ErrorBody


OPERATOR_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    "default": {
        "model": ErrorEnvelope,
        "description": "IBEX error envelope",
    }
}
