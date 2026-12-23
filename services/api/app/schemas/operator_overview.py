"""Strict read-only response contracts for the D1 operator shell."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.schemas.response_base import OperatorResponseModel

OperatorRole = Literal["owner", "admin", "member", "viewer"]


class OperatorContextResponse(OperatorResponseModel):
    schema_version: Literal["operator.context.v1"] = "operator.context.v1"
    org_id: UUID
    role: OperatorRole | None
    org_name: str = Field(min_length=1, max_length=200)
    org_slug: str = Field(min_length=1, max_length=100)
    org_status: str = Field(min_length=1, max_length=32)
    observed_at: AwareDatetime


class OperatorOverviewCounts(OperatorResponseModel):
    active_users: int = Field(ge=0)
    agents: int = Field(ge=0)
    active_agents: int = Field(ge=0)


class OperatorOverviewResponse(OperatorResponseModel):
    schema_version: Literal["operator.overview.v1"] = "operator.overview.v1"
    org_id: UUID
    org_name: str = Field(min_length=1, max_length=200)
    org_slug: str = Field(min_length=1, max_length=100)
    org_status: str = Field(min_length=1, max_length=32)
    counts: OperatorOverviewCounts
    observed_at: AwareDatetime
    completeness: Literal["complete"] = "complete"


class OperatorD1ReadModel(OperatorResponseModel):
    """Internal composition model; never exposes organization settings or secrets."""

    context: OperatorContextResponse
    overview: OperatorOverviewResponse
    observed_at: datetime
