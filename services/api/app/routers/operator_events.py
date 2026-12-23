"""Operator-event SSE routes (4.P.0)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from apierror_py import SERVICE_DEGRADED
from authclient.permissions import OPERATOR_METADATA_READ
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.responses import JSONResponse, Response

from app.authz import assert_operator_permission
from app.config import Settings
from app.drain import DrainState
from app.errors import ApiError, ResponseOpts, envelope_response
from app.operator_session_auth import OperatorSessionAuthorization, require_operator_session
from app.schemas.errors import OPERATOR_ERROR_RESPONSES
from app.sse.operator_events import SSE_SLOW_WRITES, SSE_WRITE_SECONDS, OperatorSSEHub

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/operator/events", tags=["operator-events"], responses=OPERATOR_ERROR_RESPONSES
)


class OperatorEventStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


@dataclass(frozen=True, slots=True)
class _StreamCtx:
    request: Request
    hub: OperatorSSEHub
    drain: DrainState
    settings: Settings
    org_id: UUID
    last_id: int | None


def _settings(request: Request) -> Settings:
    return request.app.state.settings


async def require_operator_event_session(request: Request) -> OperatorSessionAuthorization:
    """Require a verified operator session and the explicit event-stream permission."""
    claims = await require_operator_session(request)
    assert_operator_permission(_settings(request), claims.permissions, OPERATOR_METADATA_READ)
    return claims


def _parse_last_event_id(request: Request) -> int | None:
    last_raw = request.headers.get("Last-Event-ID")
    if last_raw and last_raw.strip().isdigit():
        return int(last_raw.strip())
    return None


def _draining_response(settings: Settings) -> JSONResponse:
    return envelope_response(
        code=SERVICE_DEGRADED,
        message="api is draining",
        opts=ResponseOpts(
            settings=settings,
            status_code=503,
            headers=(("X-IBEX-Drain", "1"),),
        ),
    )


def _observe_write(elapsed: float, settings: Settings) -> None:
    SSE_WRITE_SECONDS.observe(elapsed)
    if elapsed * 1000 >= settings.sse_slow_write_ms:
        SSE_SLOW_WRITES.inc()


async def _register_stream_task(ctx: _StreamCtx) -> None:
    task = asyncio.current_task()
    if task is not None:
        await ctx.drain.register_sse(task)


async def _hub_chunks(ctx: _StreamCtx) -> AsyncIterator[bytes]:
    async for chunk in ctx.hub.subscribe(ctx.org_id, ctx.last_id):
        if await ctx.request.is_disconnected():
            return
        yield chunk


async def _event_stream(ctx: _StreamCtx) -> AsyncIterator[bytes]:
    await _register_stream_task(ctx)
    try:
        async for chunk in _hub_chunks(ctx):
            t0 = time.perf_counter()
            try:
                async with asyncio.timeout(ctx.settings.sse_write_deadline_seconds):
                    yield chunk
            except TimeoutError:
                logger.warning("operator sse write deadline exceeded; closing stream")
                return
            _observe_write(time.perf_counter() - t0, ctx.settings)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("operator sse stream failed")
        raise


def _hub_or_503(request: Request) -> OperatorSSEHub:
    hub: OperatorSSEHub | None = getattr(request.app.state, "operator_sse_hub", None)
    if hub is None:
        raise ApiError(code=SERVICE_DEGRADED, message="operator SSE hub not initialized")
    return hub


# The handler returns OperatorEventStreamResponse directly for successful streams.
# Omitting response_class keeps the inherited router-level error responses (401/403/503)
# documented as application/json; responses[200] below documents the SSE stream itself.
@router.get(
    "/stream",
    response_model=None,
    responses={
        200: {
            "description": (
                "Operator event stream (text/event-stream); application/json is "
                "retained as the legacy additive OpenAPI shape until its deprecation window closes"
            ),
            "content": {
                "text/event-stream": {
                    "schema": {
                        "type": "object",
                        "additionalProperties": True,
                        "description": "JSON object carried by each SSE data field",
                    }
                },
                "application/json": {"schema": {}},
            },
        }
    },
)
async def stream_events(
    request: Request,
    claims: Annotated[OperatorSessionAuthorization, Depends(require_operator_event_session)],
) -> Response:
    settings = _settings(request)
    hub = _hub_or_503(request)
    drain = request.app.state.api.drain
    if drain.draining:
        return _draining_response(settings)
    ctx = _StreamCtx(
        request=request,
        hub=hub,
        drain=drain,
        settings=settings,
        org_id=claims.org_id,
        last_id=_parse_last_event_id(request),
    )
    return OperatorEventStreamResponse(
        _event_stream(ctx),
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Connection": "keep-alive",
            "Pragma": "no-cache",
            "Expires": "0",
            "X-Accel-Buffering": "no",
        },
    )
