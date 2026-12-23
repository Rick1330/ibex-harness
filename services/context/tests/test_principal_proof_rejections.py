"""Signed policy-snapshot proof rejection matrix and zero-downstream checks."""

from __future__ import annotations

import logging

import grpc
import pytest
from policy_fixture_support import cached_signing_key
from principal_proof_support import (
    REJECTION_CASES,
    rejected_call,
    rejection_material,
    servicer_fixture,
)
from server_test_support import AGENT, ORG

from app.server import PRINCIPAL_PROOF_INVALID_DETAILS


@pytest.fixture
def pb2():
    from ibex.context.v1 import context_pb2

    return context_pb2


@pytest.mark.asyncio
@pytest.mark.parametrize("case", REJECTION_CASES)
async def test_proof_rejections_are_unauthenticated_with_no_downstream_calls(
    pb2,
    case: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = cached_signing_key()
    verifier, request = rejection_material(pb2, key, case)
    servicer, assembler, directive, memory = servicer_fixture(verifier)
    with caplog.at_level(logging.WARNING, logger="app.server"):
        err, ctx = await rejected_call(servicer, request)
    assert err.code() == grpc.StatusCode.UNAUTHENTICATED
    assert err.details() == PRINCIPAL_PROOF_INVALID_DETAILS
    assert ctx.aborts == [
        (grpc.StatusCode.UNAUTHENTICATED, PRINCIPAL_PROOF_INVALID_DETAILS)
    ]
    assert assembler.calls == 0
    assert directive.calls == []
    assert memory.hot_calls == 0
    assert memory.cold_calls == 0
    expected_reason = "proof_missing" if case == "missing_snapshot" else "proof_invalid"
    assert f"reason={expected_reason}" in caplog.text
    assert PRINCIPAL_PROOF_INVALID_DETAILS in caplog.text
    assert str(ORG) not in caplog.text
    assert str(AGENT) not in caplog.text
    snapshot = getattr(request, "policy_snapshot", None)
    if snapshot is not None and snapshot.payload:
        assert snapshot.payload.hex() not in caplog.text
    if snapshot is not None and snapshot.signature:
        assert snapshot.signature.hex() not in caplog.text
