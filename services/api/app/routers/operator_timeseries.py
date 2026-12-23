"""Authenticated, read-only operator timeseries route (operator.timeseries.read.v1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import require_operator_metadata_session
from app.deps import operator_org_session
from app.operator_session_auth import OperatorSessionAuthorization
from app.schemas.errors import OPERATOR_ERROR_RESPONSES
from app.schemas.operator_timeseries import (
    OperatorTimeseriesQuery,
    OperatorTimeseriesResponse,
)
from app.services.operator_timeseries import read_operator_timeseries

router = APIRouter(
    prefix="/v1/operator/timeseries",
    tags=["operator-timeseries"],
    responses=OPERATOR_ERROR_RESPONSES,
)
OperatorSession = Annotated[
    OperatorSessionAuthorization, Depends(require_operator_metadata_session)
]
OperatorSessionDatabase = Annotated[AsyncSession, Depends(operator_org_session)]


@dataclass(frozen=True)
class TimeseriesContext:
    org_id: UUID
    clickhouse_url: str | None


def timeseries_context(
    request: Request,
    operator: OperatorSession,
    _session: OperatorSessionDatabase,
) -> TimeseriesContext:
    settings = request.app.state.settings
    return TimeseriesContext(
        org_id=operator.org_id,
        clickhouse_url=getattr(settings, "clickhouse_http_url", None),
    )


@router.get("")
async def operator_timeseries(
    response: Response,
    context: Annotated[TimeseriesContext, Depends(timeseries_context)],
    query: Annotated[OperatorTimeseriesQuery, Query()],
) -> OperatorTimeseriesResponse:
    result = await read_operator_timeseries(
        context.org_id,
        query,
        clickhouse_url=context.clickhouse_url,
    )
    response.headers["Cache-Control"] = "no-store"
    return result
