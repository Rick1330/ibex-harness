"""Authenticated, read-only operator timeseries route (operator.timeseries.read.v1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from apierror_py import VALIDATION_ERROR
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.authz import require_operator_metadata_session
from app.deps import operator_org_session
from app.errors import ApiError
from app.operator_session_auth import OperatorSessionAuthorization
from app.schemas.operator_timeseries import (
    OperatorTimeseriesQuery,
    OperatorTimeseriesResponse,
)
from app.services.operator_timeseries import read_operator_timeseries

router = APIRouter(prefix="/v1/operator/timeseries", tags=["operator-timeseries"])
OperatorSession = Annotated[
    OperatorSessionAuthorization, Depends(require_operator_metadata_session)
]
OperatorSessionDatabase = Annotated[AsyncSession, Depends(operator_org_session)]
_ALLOWED_QUERY_PARAMS = frozenset({"metric", "from", "to", "bucket"})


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


def reject_unknown_query_params(request: Request) -> None:
    """Only the frozen grammar is accepted; an unknown selector is a 400."""
    unknown = sorted(set(request.query_params.keys()) - _ALLOWED_QUERY_PARAMS)
    if unknown:
        raise ApiError(
            code=VALIDATION_ERROR,
            message=f"Unknown query parameter: {unknown[0]}",
        )


@router.get("")
async def operator_timeseries(
    response: Response,
    request: Request,
    context: Annotated[TimeseriesContext, Depends(timeseries_context)],
    query: Annotated[OperatorTimeseriesQuery, Query()],
) -> OperatorTimeseriesResponse:
    reject_unknown_query_params(request)
    result = await read_operator_timeseries(
        context.org_id,
        query,
        clickhouse_url=context.clickhouse_url,
    )
    response.headers["Cache-Control"] = "no-store"
    return result
