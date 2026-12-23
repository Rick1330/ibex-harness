"""Signed policy-snapshot principal verification and selector binding tests."""

from __future__ import annotations

import time

import grpc
import pytest
from policy_fixture_support import cached_signing_key, make_envelope
from principal_proof_support import (
    AGENT_B,
    ORG_B,
    _AbortCtx,
    claims_fixture,
    principal_fixture,
    rejected_call,
    request_fixture,
    servicer_fixture,
    verifier_fixture,
)
from server_test_support import (
    AGENT,
    MODEL,
    ORG,
    SERVICE_TOKEN,
    principal_message,
)

from app.principal import (
    PrincipalProofInvalid,
    PrincipalProofMissing,
    VerifiedPrincipal,
    verify_principal,
)
from app.server import (
    PRINCIPAL_REQUIRED_DETAILS,
    SELECTOR_MISMATCH_DETAILS,
    ContextAssemblyServicer,
    _request_from_proto,
)


@pytest.fixture
def pb2():
    from ibex.context.v1 import context_pb2

    return context_pb2


@pytest.mark.asyncio
async def test_signed_user_principal_succeeds_and_populates_domain_request(pb2) -> None:
    key = cached_signing_key()
    claims = claims_fixture()
    envelope = make_envelope(key, claims)
    request = request_fixture(
        pb2, envelope, principal_fixture(claims)
    )
    servicer, assembler, directive, memory = servicer_fixture(
        verifier_fixture(key.public_key())
    )
    ctx = _AbortCtx()
    response = await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    assert ctx.aborts == []
    assert response.assembled_context
    assert assembler.calls == 1
    assert directive.calls
    assert memory.hot_calls >= 1
    domain = assembler.last_request
    assert domain.org_id == ORG  # type: ignore[union-attr]
    assert domain.agent_id == AGENT  # type: ignore[union-attr]
    assert domain.authz_snapshot_id == claims["snapshot_id"]  # type: ignore[union-attr]
    assert domain.authz_snapshot_digest == claims["digest"]  # type: ignore[union-attr]
    assert domain.policy_epoch == claims["epoch"]  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_signed_service_principal_succeeds(pb2) -> None:
    key = cached_signing_key()
    claims = claims_fixture(subject_id="tok-svc-1")
    envelope = make_envelope(key, claims)
    request = request_fixture(
        pb2, envelope, principal_fixture(claims, "service")
    )
    servicer, assembler, _directive, _memory = servicer_fixture(
        verifier_fixture(key.public_key())
    )
    ctx = _AbortCtx()
    response = await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    assert ctx.aborts == []
    assert response.assembled_context
    assert assembler.calls == 1
    assert assembler.last_request.authz_snapshot_id == claims["snapshot_id"]  # type: ignore[union-attr]


def test_verify_principal_returns_signed_binding_fields(pb2) -> None:
    key = cached_signing_key()
    claims = claims_fixture()
    envelope = make_envelope(key, claims)
    fixed_now = float(time.time())
    principal = principal_fixture(claims, issued_at=fixed_now)
    request = request_fixture(pb2, envelope, principal)
    verified = verify_principal(
        request,
        now=fixed_now,
        policy_verifier=verifier_fixture(key.public_key()),
    )
    assert verified.org_id == ORG
    assert verified.agent_id == AGENT
    assert verified.authz_snapshot_id == claims["snapshot_id"]
    assert verified.authz_snapshot_digest == claims["digest"]
    assert verified.policy_epoch == claims["epoch"]
    assert verified.permissions == claims["permissions"]


@pytest.mark.asyncio
async def test_verified_proof_but_selector_mismatch_is_permission_denied(pb2) -> None:
    key = cached_signing_key()
    claims = claims_fixture()
    envelope = make_envelope(key, claims)
    request = request_fixture(
        pb2,
        envelope,
        principal_fixture(claims),
        selectors=(str(ORG_B), str(AGENT_B)),
    )
    servicer, assembler, directive, memory = servicer_fixture(
        verifier_fixture(key.public_key())
    )
    err, ctx = await rejected_call(servicer, request)
    assert err.code() == grpc.StatusCode.PERMISSION_DENIED
    assert err.details() == SELECTOR_MISMATCH_DETAILS
    assert ctx.aborts == [
        (grpc.StatusCode.PERMISSION_DENIED, SELECTOR_MISMATCH_DETAILS)
    ]
    assert assembler.calls == 0
    assert directive.calls == []
    assert memory.hot_calls == 0
    assert memory.cold_calls == 0


@pytest.mark.asyncio
async def test_proof_exception_reasons_and_missing_principal_still_legacy(pb2) -> None:
    assert PrincipalProofMissing().reason == "proof_missing"
    assert PrincipalProofInvalid().reason == "proof_invalid"
    request = pb2.AssembleContextRequest(
        org_id=str(ORG),
        agent_id=str(AGENT),
        model=MODEL,
        principal_context=principal_message(),
    )
    servicer, _asm, _directive, _memory = servicer_fixture(
        verifier_fixture(cached_signing_key().public_key())
    )
    # Missing principal_context still maps to the existing legacy detail.
    request.ClearField("principal_context")
    ctx = _AbortCtx()
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await servicer.assemble_context(request, ctx)
    assert exc_info.value.code() == grpc.StatusCode.UNAUTHENTICATED
    assert exc_info.value.details() == PRINCIPAL_REQUIRED_DETAILS


def test_servicer_require_policy_proof_without_verifier_fails_closed() -> None:
    from server_test_support import assembler as support_assembler

    with pytest.raises(ValueError, match="policy snapshot verifier"):
        ContextAssemblyServicer(
            support_assembler(),
            service_token=SERVICE_TOKEN,
            require_policy_proof=True,
        )


def test_domain_request_uses_verified_snapshot_fields_not_unsigned_principal(pb2) -> None:
    request = pb2.AssembleContextRequest(
        org_id=str(ORG),
        agent_id=str(AGENT),
        model=MODEL,
        principal_context=principal_message(
            authz_snapshot_id="unsigned-snapshot",
            authz_snapshot_digest="b" * 64,
        ),
    )
    verified = VerifiedPrincipal(
        org_id=ORG,
        agent_id=AGENT,
        authz_snapshot_id="signed-snapshot",
        authz_snapshot_digest="a" * 64,
        policy_epoch=9,
    )
    domain = _request_from_proto(request, verified)
    assert domain.authz_snapshot_id == "signed-snapshot"
    assert domain.authz_snapshot_digest == "a" * 64
    assert domain.policy_epoch == 9
