"""Wire-format tests for the operator SSE evidence event."""

from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import pytest

from app.drain import DrainState
from app.sse.operator_events import OPERATOR_EVIDENCE_EVENT, OperatorSSEHub
from tests.unit.operator.conftest import operator_settings


async def _first_id_chunk(hub: OperatorSSEHub, org_id: UUID, last: int | None) -> bytes:
    async for chunk in hub.subscribe(org_id, last):
        if chunk.startswith(b"id:"):
            return chunk
    raise AssertionError("subscription ended before yielding an id chunk")


@pytest.mark.asyncio
async def test_published_event_keeps_the_operator_evidence_wire_name() -> None:
    org_id = uuid4()
    assert OPERATOR_EVIDENCE_EVENT == "operator.evidence"
    hub = OperatorSSEHub(settings=operator_settings(), drain=DrainState())
    await hub.publish({"n": 1}, org_id=org_id)
    chunk = await asyncio.wait_for(_first_id_chunk(hub, org_id, None), timeout=2.0)
    assert chunk == b'id: 1\nevent: operator.evidence\ndata: {"n":1}\n\n'
