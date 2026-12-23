"""Signed policy-snapshot principal verification and server boundary tests."""

from __future__ import annotations

import logging
import time
from uuid import uuid4

import grpc
import pytest
from policy_fixture_support import (
    KEY_ID,
    cached_signing_key,
    generate_signing_key,
    key_set_json,
    make_claims,
    make_envelope,
    make_envelope_for_payload,
    public_pem,
)
from server_test_support import (
    AGENT,
    MODEL,
    ORG,
    SERVICE_TOKEN,
    StubDirective,
    StubMemory,
    principal_message,
)
from server_test_support import (
    assembler as support_assembler,
)
from server_test_support import (
    settings as support_settings,
)

from app import server as server_mod
from app.assemble import ContextAssembler
from app.grpc_auth import CALLER_AUTH_HEADER
from app.policy_snapshot import PolicySnapshotVerifier, canonicalize
from app.principal import (
    PrincipalProofInvalid,
    PrincipalProofMissing,
    VerifiedPrincipal,
    verify_principal,
)
from app.retrieval import ParallelRetriever
from app.server import (
    PRINCIPAL_PROOF_INVALID_DETAILS,
    PRINCIPAL_REQUIRED_DETAILS,
    SELECTOR_MISMATCH_DETAILS,
    ContextAssemblyServicer,
    _request_from_proto,
    build_server,
    serve_forever,
)

ORG_B = uuid4()
AGENT_B = uuid4()


@pytest.fixture
def pb2():
    from ibex.context.v1 import context_pb2

    return context_pb2


def _claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    payload: dict[str, object] = {
        "org_id": str(ORG),
        "agent_id": str(AGENT),
        "issued_at": now - 1,
        "expires_at": now + 120,
    }
    payload.update(overrides)
    return make_claims(**payload)  # type: ignore[arg-type]


def _principal(claims: dict[str, object], *, kind: str = "user", **overrides: object):
    defaults: dict[str, object] = {
        "org_id": str(ORG),
        "agent_id": str(AGENT),
        "principal_id": (
            str(AGENT) if kind == "service" else str(claims["subject_id"])
        ),
        "authority": "AuthService",
        "principal_type": kind,
        "authz_snapshot_id": str(claims["snapshot_id"]),
        "authz_snapshot_digest": str(claims["digest"]),
        "permissions": int(claims["permissions"]),
        "token_id": str(claims["subject_id"]) if kind == "service" else "tok-user",
        "source": "proxy",
    }
    defaults.update(overrides)
    return principal_message(**defaults)


def _envelope_msg(envelope: object):
    from ibex.auth.v1 import auth_pb2

    if isinstance(envelope, auth_pb2.PolicySnapshotEnvelope):
        return envelope
    assert isinstance(envelope, dict)
    return auth_pb2.PolicySnapshotEnvelope(
        algorithm=envelope["algorithm"],
        key_id=envelope["key_id"],
        payload=envelope["payload"],
        signature=envelope["signature"],
    )


def _request(
    pb2,  # type: ignore[no-untyped-def]
    *,
    envelope: object | None,
    principal: object,
    selectors: tuple[str, str] | None = None,
    **fields: object,
):
    org_id, agent_id = selectors or (str(ORG), str(AGENT))
    payload: dict[str, object] = {
        "org_id": org_id,
        "agent_id": agent_id,
        "model": MODEL,
        "principal_context": principal,
    }
    if envelope is not None:
        payload["policy_snapshot"] = _envelope_msg(envelope)
    payload.update(fields)
    return pb2.AssembleContextRequest(**payload)


class _AbortCtx:
    def __init__(self) -> None:
        self._metadata = ((CALLER_AUTH_HEADER, SERVICE_TOKEN),)
        self.aborts: list[tuple[object, str]] = []

    def invocation_metadata(self):  # type: ignore[no-untyped-def]
        return self._metadata

    def cancelled(self) -> bool:
        return False

    async def abort(self, code, details):  # type: ignore[no-untyped-def]
        self.aborts.append((code, details))
        raise grpc.aio.AioRpcError(code, details=details)


class _CountingAssembler(ContextAssembler):
    def __init__(self, *, settings, retriever: ParallelRetriever) -> None:
        super().__init__(settings=settings, retriever=retriever)
        self.calls = 0
        self.last_request: object | None = None

    async def assemble(self, request):  # type: ignore[no-untyped-def]
        self.calls += 1
        self.last_request = request
        return await super().assemble(request)


def _counting_assembler():
    directive = StubDirective()
    memory = StubMemory()
    cfg = support_settings()
    retriever = ParallelRetriever(
        settings=cfg,
        memory=memory,  # type: ignore[arg-type]
        directive=directive,
    )
    return (
        _CountingAssembler(settings=cfg, retriever=retriever),
        directive,
        memory,
    )


def _verifier(
    key: object,
    *,
    min_epoch: int = 1,
    revoked: object = (),
) -> PolicySnapshotVerifier:
    return PolicySnapshotVerifier(
        {KEY_ID: key},
        min_epoch=min_epoch,
        revoked_key_ids=revoked,
        clock=time.time,
    )


def _servicer(
    verifier: PolicySnapshotVerifier,
    *,
    asm: _CountingAssembler | None = None,
) -> tuple[ContextAssemblyServicer, _CountingAssembler, StubDirective, StubMemory]:
    created, directive, memory = _counting_assembler()
    assembler = asm or created
    servicer = ContextAssemblyServicer(
        assembler,
        service_token=SERVICE_TOKEN,
        policy_verifier=verifier,
        require_policy_proof=True,
    )
    return servicer, assembler, directive, memory


async def _rejected(servicer: ContextAssemblyServicer, request: object):
    ctx = _AbortCtx()
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    return exc_info.value, ctx


# --------------------------------------------------------- positive paths ---


@pytest.mark.asyncio
async def test_signed_user_principal_succeeds_and_populates_domain_request(pb2) -> None:
    key = cached_signing_key()
    claims = _claims()
    envelope = make_envelope(key, claims=claims)
    request = _request(pb2, envelope=envelope, principal=_principal(claims))
    servicer, assembler, directive, memory = _servicer(_verifier(key.public_key()))
    ctx = _AbortCtx()
    response = await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    assert ctx.aborts == []
    assert response.assembled_context
    assert assembler.calls == 1
    assert directive.calls and memory.hot_calls >= 1
    domain = assembler.last_request
    assert domain.org_id == ORG  # type: ignore[union-attr]
    assert domain.agent_id == AGENT  # type: ignore[union-attr]
    assert domain.authz_snapshot_id == claims["snapshot_id"]  # type: ignore[union-attr]
    assert domain.authz_snapshot_digest == claims["digest"]  # type: ignore[union-attr]
    assert domain.policy_epoch == claims["epoch"]  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_signed_service_principal_succeeds(pb2) -> None:
    key = cached_signing_key()
    claims = _claims(subject_id="tok-svc-1")
    envelope = make_envelope(key, claims=claims)
    principal = _principal(claims, kind="service")
    request = _request(pb2, envelope=envelope, principal=principal)
    servicer, assembler, _directive, _memory = _servicer(_verifier(key.public_key()))
    ctx = _AbortCtx()
    response = await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    assert ctx.aborts == []
    assert response.assembled_context
    assert assembler.calls == 1
    assert assembler.last_request.authz_snapshot_id == claims["snapshot_id"]  # type: ignore[union-attr]


def test_verify_principal_returns_signed_binding_fields(pb2) -> None:
    key = cached_signing_key()
    claims = _claims()
    envelope = make_envelope(key, claims=claims)
    fixed_now = float(time.time())
    principal = _principal(claims, issued_at=fixed_now)
    request = _request(pb2, envelope=envelope, principal=principal)
    verified = verify_principal(
        request,
        now=fixed_now,
        policy_verifier=_verifier(key.public_key()),
    )
    assert verified.org_id == ORG
    assert verified.agent_id == AGENT
    assert verified.authz_snapshot_id == claims["snapshot_id"]
    assert verified.authz_snapshot_digest == claims["digest"]
    assert verified.policy_epoch == claims["epoch"]
    assert verified.permissions == claims["permissions"]


# ------------------------------------------------------ selector mismatch ---


@pytest.mark.asyncio
async def test_verified_proof_but_selector_mismatch_is_permission_denied(pb2) -> None:
    key = cached_signing_key()
    claims = _claims()
    envelope = make_envelope(key, claims=claims)
    request = _request(
        pb2,
        envelope=envelope,
        principal=_principal(claims),
        selectors=(str(ORG_B), str(AGENT)),
    )
    servicer, assembler, directive, memory = _servicer(_verifier(key.public_key()))
    err, ctx = await _rejected(servicer, request)
    assert err.code() == grpc.StatusCode.PERMISSION_DENIED
    assert err.details() == SELECTOR_MISMATCH_DETAILS
    assert ctx.aborts == [
        (grpc.StatusCode.PERMISSION_DENIED, SELECTOR_MISMATCH_DETAILS)
    ]
    assert assembler.calls == 0
    assert directive.calls == []
    assert memory.hot_calls == 0
    assert memory.cold_calls == 0


# ---------------------------------------------------------- proof failures ---

_REJECTION_CASES = [
    "missing_snapshot",
    "empty_snapshot",
    "tampered_signature",
    "wrong_key_signature",
    "unknown_key",
    "revoked_key",
    "wrong_algorithm",
    "empty_signature",
    "noncanonical_payload",
    "tampered_payload",
    "digest_mismatch",
    "stale",
    "future",
    "expired",
    "epoch_below_min",
    "org_mismatch",
    "agent_mismatch",
    "agent_id_empty_claim",
    "subject_id_empty_claim",
    "principal_org_mismatch",
    "principal_agent_mismatch",
    "snapshot_id_mismatch",
    "digest_principal_mismatch",
    "malformed_snapshot_digest",
    "permissions_mismatch",
    "negative_permissions",
    "principal_type_unknown",
    "principal_type_empty",
    "user_principal_id_mismatch",
    "authz_snapshot_id_empty",
    "token_id_too_long",
    "source_too_long",
    "service_token_id_mismatch",
    "service_token_id_empty",
    "service_principal_id_mismatch",
]


def _rejection_material(pb2, key, case: str):
    from ibex.auth.v1 import auth_pb2

    claims = _claims()
    kind = "user"
    principal_overrides: dict[str, object] = {}
    verifier = _verifier(key.public_key())
    envelope: object | None = make_envelope(key, claims=claims)
    omit_snapshot = False

    if case == "missing_snapshot":
        omit_snapshot = True
    elif case == "empty_snapshot":
        envelope = auth_pb2.PolicySnapshotEnvelope()
    elif case == "tampered_signature":
        assert isinstance(envelope, dict)
        sig = bytearray(envelope["signature"])  # type: ignore[arg-type]
        sig[0] ^= 0xFF
        envelope = {**envelope, "signature": bytes(sig)}
    elif case == "wrong_key_signature":
        other = generate_signing_key()
        envelope = make_envelope(other, claims=claims)
    elif case == "unknown_key":
        envelope = make_envelope(key, claims=claims, key_id="unknown-key")
    elif case == "revoked_key":
        verifier = _verifier(key.public_key(), revoked=[KEY_ID])
    elif case == "wrong_algorithm":
        envelope = make_envelope(key, claims=claims, algorithm="HS256")
    elif case == "empty_signature":
        envelope = make_envelope(key, claims=claims, signature=b"")
    elif case == "noncanonical_payload":
        assert isinstance(envelope, dict)
        envelope = {
            **envelope,
            "payload": b" " + envelope["payload"],  # type: ignore[operator]
            "signature": b"x" * 256,
        }
    elif case == "tampered_payload":
        assert isinstance(envelope, dict)
        tampered = envelope["payload"].replace(  # type: ignore[union-attr]
            b'"permissions":7', b'"permissions":8'
        )
        assert tampered != envelope["payload"]
        envelope = {**envelope, "payload": tampered}
    elif case == "digest_mismatch":
        claims = {**claims, "digest": "0" * 64}
        payload = canonicalize(claims)
        envelope = make_envelope_for_payload(key, payload)
    elif case == "stale":
        now = int(time.time())
        claims = _claims(issued_at=now - 66, expires_at=now + 3600)
        envelope = make_envelope(key, claims=claims)
    elif case == "future":
        now = int(time.time())
        claims = _claims(issued_at=now + 10, expires_at=now + 3600)
        envelope = make_envelope(key, claims=claims)
    elif case == "expired":
        now = int(time.time())
        claims = _claims(issued_at=now - 20, expires_at=now - 10)
        envelope = make_envelope(key, claims=claims)
    elif case == "epoch_below_min":
        verifier = _verifier(key.public_key(), min_epoch=4)
    elif case == "org_mismatch":
        claims = _claims(org_id=str(ORG_B))
        envelope = make_envelope(key, claims=claims)
    elif case == "agent_mismatch":
        claims = _claims(agent_id=str(AGENT_B))
        envelope = make_envelope(key, claims=claims)
    elif case == "agent_id_empty_claim":
        claims = _claims(agent_id="")
        envelope = make_envelope(key, claims=claims)
    elif case == "subject_id_empty_claim":
        claims = _claims(subject_id="")
        envelope = make_envelope(key, claims=claims)
        principal_overrides["principal_id"] = "user-1"
    elif case == "principal_org_mismatch":
        principal_overrides["org_id"] = str(ORG_B)
    elif case == "principal_agent_mismatch":
        principal_overrides["agent_id"] = str(AGENT_B)
    elif case == "snapshot_id_mismatch":
        principal_overrides["authz_snapshot_id"] = "other-snapshot"
    elif case == "digest_principal_mismatch":
        principal_overrides["authz_snapshot_digest"] = "a" * 64
    elif case == "malformed_snapshot_digest":
        principal_overrides["authz_snapshot_digest"] = "not-a-digest"
    elif case == "permissions_mismatch":
        principal_overrides["permissions"] = int(claims["permissions"]) + 1
    elif case == "negative_permissions":
        principal_overrides["permissions"] = -1
    elif case == "principal_type_unknown":
        principal_overrides["principal_type"] = "admin"
    elif case == "principal_type_empty":
        principal_overrides["principal_type"] = ""
    elif case == "user_principal_id_mismatch":
        principal_overrides["principal_id"] = "other-user"
    elif case == "authz_snapshot_id_empty":
        principal_overrides["authz_snapshot_id"] = ""
    elif case == "token_id_too_long":
        principal_overrides["token_id"] = "t" * 129
    elif case == "source_too_long":
        principal_overrides["source"] = "s" * 129
    elif case in (
        "service_token_id_mismatch",
        "service_token_id_empty",
        "service_principal_id_mismatch",
    ):
        kind = "service"
        claims = _claims(subject_id="tok-svc-1")
        envelope = make_envelope(key, claims=claims)
        if case == "service_token_id_mismatch":
            principal_overrides["token_id"] = "other-token"
        elif case == "service_token_id_empty":
            principal_overrides["token_id"] = ""
        else:
            principal_overrides["principal_id"] = "not-the-agent"
    else:  # pragma: no cover - guard for typo in case list
        raise AssertionError(case)

    principal = _principal(claims, kind=kind, **principal_overrides)
    request = _request(
        pb2,
        envelope=None if omit_snapshot else envelope,
        principal=principal,
    )
    return verifier, request


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _REJECTION_CASES)
async def test_proof_rejections_are_unauthenticated_with_no_downstream_calls(
    pb2,
    case: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = cached_signing_key()
    verifier, request = _rejection_material(pb2, key, case)
    servicer, assembler, directive, memory = _servicer(verifier)
    with caplog.at_level(logging.WARNING, logger="app.server"):
        err, ctx = await _rejected(servicer, request)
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


# ------------------------------------------------------- legacy and config ---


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
    servicer, _asm, _directive, _memory = _servicer(
        _verifier(cached_signing_key().public_key())
    )
    # Missing principal_context still maps to the existing legacy detail.
    request.ClearField("principal_context")
    ctx = _AbortCtx()
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await servicer.assemble_context(request, ctx)
    assert exc_info.value.code() == grpc.StatusCode.UNAUTHENTICATED
    assert exc_info.value.details() == PRINCIPAL_REQUIRED_DETAILS


def test_servicer_require_policy_proof_without_verifier_fails_closed() -> None:
    asm = support_assembler()
    with pytest.raises(ValueError, match="policy snapshot verifier"):
        ContextAssemblyServicer(
            asm,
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


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_build_server_protected_profile_without_keys_fails_before_listener(
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
) -> None:
    created: list[int] = []
    monkeypatch.setattr(
        server_mod.grpc_aio,
        "server",
        lambda *args, **kwargs: created.append(1),
    )
    cfg = support_settings(environment=environment)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        build_server(
            support_assembler(),
            listen_addr="127.0.0.1:0",
            settings=cfg,
        )
    assert created == []


def test_build_server_default_settings_requires_explicit_ibex_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    created: list[int] = []
    monkeypatch.setattr(
        server_mod.grpc_aio,
        "server",
        lambda *args, **kwargs: created.append(1),
    )
    with pytest.raises(ValueError, match="IBEX_ENV"):
        build_server(support_assembler())
    assert created == []


def test_build_server_protected_profile_requires_epoch_floor_before_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = cached_signing_key()
    created: list[int] = []
    monkeypatch.setattr(
        server_mod.grpc_aio,
        "server",
        lambda *args, **kwargs: created.append(1),
    )
    cfg = support_settings(
        environment="production",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=0,
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
        build_server(
            support_assembler(),
            listen_addr="127.0.0.1:0",
            settings=cfg,
        )
    assert created == []


@pytest.mark.asyncio
async def test_build_server_production_requires_proof_end_to_end(pb2) -> None:
    key = cached_signing_key()
    claims = _claims()
    envelope = make_envelope(key, claims=claims)
    principal = _principal(claims)
    signed_request = _request(pb2, envelope=envelope, principal=principal)
    unsigned_request = _request(pb2, envelope=None, principal=principal)
    cfg = support_settings(
        environment="production",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=1,
    )
    asm, _directive, _memory = _counting_assembler()
    server, port = build_server(asm, listen_addr="127.0.0.1:0", settings=cfg)
    await server.start()
    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = channel.unary_unary(
                f"/{server_mod._SERVICE_NAME}/AssembleContext",
                request_serializer=pb2.AssembleContextRequest.SerializeToString,
                response_deserializer=pb2.AssembleContextResponse.FromString,
            )
            response = await stub(
                signed_request,
                timeout=5.0,
                metadata=((CALLER_AUTH_HEADER, SERVICE_TOKEN),),
            )
            assert response.assembled_context
            assert asm.calls == 1
            with pytest.raises(grpc.aio.AioRpcError) as exc_info:
                await stub(
                    unsigned_request,
                    timeout=5.0,
                    metadata=((CALLER_AUTH_HEADER, SERVICE_TOKEN),),
                )
            err = exc_info.value
            assert err.code() == grpc.StatusCode.UNAUTHENTICATED
            assert err.details() == PRINCIPAL_PROOF_INVALID_DETAILS
            assert asm.calls == 1
    finally:
        await server.stop(grace=None)


@pytest.mark.asyncio
async def test_serve_forever_requires_explicit_ibex_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()
    monkeypatch.setenv("IBEX_ENV", "   ")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()
    monkeypatch.setenv("IBEX_ENV", "prod")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever()


@pytest.mark.asyncio
async def test_serve_forever_validates_given_settings_environment() -> None:
    cfg = support_settings(environment="not-a-profile")
    with pytest.raises(ValueError, match="IBEX_ENV"):
        await serve_forever(cfg)


@pytest.mark.asyncio
async def test_serve_forever_protected_missing_keys_fails_before_runtime() -> None:
    cfg = support_settings(environment="production")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        await serve_forever(cfg)


@pytest.mark.asyncio
async def test_serve_forever_loads_explicit_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IBEX_ENV", "development")
    for name in (
        "IBEX_CONTEXT_MEMORY_BASE_URL",
        "MEMORY_BASE_URL",
        "IBEX_CONTEXT_POLICY_PUBLIC_KEYS",
        "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE",
        "IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS",
        "IBEX_CONTEXT_POLICY_MIN_EPOCH",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="MEMORY_BASE_URL"):
        await serve_forever()


def test_main_requires_explicit_ibex_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IBEX_ENV", raising=False)
    with pytest.raises(ValueError, match="IBEX_ENV"):
        server_mod.main()
