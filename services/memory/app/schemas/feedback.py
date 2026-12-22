"""POST /v1/memories/{memory_id}/feedback request and response schemas."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

FeedbackLiteral = Literal["positive", "negative", "neutral"]


class RecordFeedbackRequest(BaseModel):
    feedback: FeedbackLiteral
    session_id: UUID | None = None
    trace_id: UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)


class RecordFeedbackData(BaseModel):
    memory_id: UUID
    feedback: FeedbackLiteral
    new_usefulness_score: float
    total_positive_feedback: int
    total_negative_feedback: int


class RecordFeedbackResponse(BaseModel):
    data: RecordFeedbackData


class FeedbackErrorField(BaseModel):
    field: str
    code: str
    message: str


class FeedbackErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str
    timestamp: str
    detail: str | None = None
    docs_url: str | None = None
    field_errors: list[FeedbackErrorField] | None = None


class FeedbackErrorEnvelope(BaseModel):
    """Stable IBEX error envelope for feedback error responses."""

    error: FeedbackErrorDetail
