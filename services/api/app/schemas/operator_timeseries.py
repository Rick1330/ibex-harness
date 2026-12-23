"""Frozen DTOs for ``operator.timeseries.read.v1``.

The field names, enum values, and nullability are the wire contract a console
client codes against; do not rename or narrow them.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.schemas.response_base import OperatorResponseModel

TimeseriesMetric = Literal["runs", "latency", "sessions"]
TimeseriesBucket = Literal["15m", "1h", "6h", "1d"]
TimeseriesUnit = Literal["runs", "ms", "count"]


class OperatorTimeseriesQuery(BaseModel):
    """Allowlisted query grammar; no organization selector exists."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    metric: TimeseriesMetric
    date_from: AwareDatetime | None = Field(default=None, alias="from")
    date_to: AwareDatetime | None = Field(default=None, alias="to")
    bucket: TimeseriesBucket | None = None


class OperatorTimeseriesPoint(OperatorResponseModel):
    at: AwareDatetime
    value: int | float = Field(json_schema_extra={"minimum": 0})
    n: int = Field(ge=0)
    complete: bool

    @field_validator("value")
    @classmethod
    def _non_negative_value(cls, value: float) -> int | float:
        if isinstance(value, float) and math.isnan(value):
            raise ValueError("value must be non-negative")
        if value < 0:
            raise ValueError("value must be non-negative")
        return value


class OperatorTimeseriesSeries(OperatorResponseModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    unit: TimeseriesUnit
    bucket: TimeseriesBucket
    covers_from: AwareDatetime
    # The service grid is capped at 750 points; keep the prior 4096 wire bound.
    points: list[OperatorTimeseriesPoint] = Field(max_length=4096)


class OperatorTimeseriesResponse(OperatorResponseModel):
    schema_version: Literal["operator.timeseries.read.v1"] = "operator.timeseries.read.v1"
    metric: TimeseriesMetric
    bucket: TimeseriesBucket
    sampled: bool
    sample_reason: str | None = Field(default=None, min_length=1, max_length=128)
    from_: AwareDatetime = Field(alias="from")
    to_: AwareDatetime = Field(alias="to")
    observed_at: AwareDatetime
    series: list[OperatorTimeseriesSeries] = Field(min_length=1, max_length=2)
