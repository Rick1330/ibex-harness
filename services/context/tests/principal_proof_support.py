"""Shared fixtures for signed policy-snapshot principal proof tests."""

from __future__ import annotations

import time
from uuid import uuid4

import grpc
import pytest
from policy_fixture_support import (
    KEY_ID,
    make_claims,
    make_envelope,
    make_envelope_for_payload,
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
from server_test_support import settings as support_settings

from app.assemble import ContextAssembler
from app.grpc_auth import CALLER_AUTH_HEADER
from app.policy_jcs import canonicalize
from app.policy_snapshot import (
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
)
from app.retrieval import ParallelRetriever
from app.server import ContextAssemblyServicer

ORG_B = uuid4()
AGENT_B = uuid4()

_NO_CASE = object()

REJECTION_CASES = [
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

_PRINCIPAL_OVERRIDES: dict[str, dict[str, object]] = {
    "principal_org_mismatch": {"org_id": str(ORG_B)},
    "principal_agent_mismatch": {"agent_id": str(AGENT_B)},
    "snapshot_id_mismatch": {"authz_snapshot_id": "other-snapshot"},
    "digest_principal_mismatch": {"authz_snapshot_digest": "a" * 64},
    "malformed_snapshot_digest": {"authz_snapshot_digest": "not-a-digest"},
    "permissions_mismatch": {"permissions": 8},
    "negative_permissions": {"permissions": -1},
    "principal_type_unknown": {"principal_type": "admin"},
    "principal_type_empty": {"principal_type": ""},
    "user_principal_id_mismatch": {"principal_id": "other-user"},
    "authz_snapshot_id_empty": {"authz_snapshot_id": ""},
    "token_id_too_long": {"token_id": "t" * 129},
    "source_too_long": {"source": "s" * 129},
}

_SERVICE_CASES = frozenset(
    {
        "service_token_id_mismatch",
        "service_token_id_empty",
        "service_principal_id_mismatch",
    }
)


def claims_fixture(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    payload: dict[str, object] = {
        "org_id": str(ORG),
        "agent_id": str(AGENT),
        "issued_at": now - 1,
        "expires_at": now + 120,
    }
    payload.update(overrides)
    return make_claims(**payload)  # type: ignore[arg-type]


def principal_fixture(
    claims: dict[str, object],
    kind: str = "user",
    **overrides: object,
):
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


def envelope_message(envelope: object):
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


def request_fixture(
    pb2,  # type: ignore[no-untyped-def]
    envelope: object | None,
    principal: object,
    **fields: object,
):
    selectors = fields.pop("selectors", None)
    org_id, agent_id = selectors or (str(ORG), str(AGENT))  # type: ignore[misc]
    payload: dict[str, object] = {
        "org_id": org_id,
        "agent_id": agent_id,
        "model": MODEL,
        "principal_context": principal,
    }
    if envelope is not None:
        payload["policy_snapshot"] = envelope_message(envelope)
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


def counting_assembler():
    directive = StubDirective()
    memory = StubMemory()
    cfg = support_settings()
    retriever = ParallelRetriever(
        settings=cfg,
        memory=memory,  # type: ignore[arg-type]
        directive=directive,
    )
    return _CountingAssembler(settings=cfg, retriever=retriever), directive, memory


def verifier_fixture(
    key: object,
    min_epoch: int = 1,
    revoked: object = (),
) -> PolicySnapshotVerifier:
    config = PolicySnapshotVerifierConfig(
        min_epoch=min_epoch,
        revoked_key_ids=revoked,
    )
    return PolicySnapshotVerifier({KEY_ID: key}, config=config, clock=time.time)


def servicer_fixture(
    verifier: PolicySnapshotVerifier,
    asm: _CountingAssembler | None = None,
) -> tuple[ContextAssemblyServicer, _CountingAssembler, StubDirective, StubMemory]:
    created, directive, memory = counting_assembler()
    assembler = asm or created
    servicer = ContextAssemblyServicer(
        assembler,
        service_token=SERVICE_TOKEN,
        policy_verifier=verifier,
        require_policy_proof=True,
    )
    return servicer, assembler, directive, memory


async def rejected_call(servicer: ContextAssemblyServicer, request: object):
    ctx = _AbortCtx()
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await servicer.assemble_context(request, ctx)  # type: ignore[arg-type]
    return exc_info.value, ctx


def _flipped_signature(env: dict[str, object]) -> dict[str, object]:
    sig = bytearray(env["signature"])  # type: ignore[arg-type]
    sig[0] ^= 0xFF
    return {**env, "signature": bytes(sig)}


def _empty_envelope(pb2) -> object:  # type: ignore[no-untyped-def]
    from ibex.auth.v1 import auth_pb2

    return auth_pb2.PolicySnapshotEnvelope()


def _tampered_payload_envelope(env: dict[str, object]) -> dict[str, object]:
    payload = env["payload"]
    assert isinstance(payload, bytes)
    tampered = payload.replace(b'"permissions":7', b'"permissions":8')
    assert tampered != payload
    return {**env, "payload": tampered}


def _noncanonical_envelope(env: dict[str, object]) -> dict[str, object]:
    payload = env["payload"]
    assert isinstance(payload, bytes)
    return {**env, "payload": b" " + payload, "signature": b"x" * 256}


def _digest_mismatch_envelope(
    key,
    claims: dict[str, object],
) -> dict[str, object]:  # type: ignore[no-untyped-def]
    bad_claims = {**claims, "digest": "0" * 64}
    return make_envelope_for_payload(key, canonicalize(bad_claims))


def _struct_envelope_case(
    pb2,  # type: ignore[no-untyped-def]
    key,  # type: ignore[no-untyped-def]
    case: str,
    claims: dict[str, object],
) -> object:
    if case == "missing_snapshot":
        return None
    if case == "empty_snapshot":
        return _empty_envelope(pb2)
    if case == "tampered_signature":
        return _flipped_signature(make_envelope(key, claims))
    if case == "wrong_key_signature":
        from policy_fixture_support import generate_signing_key

        return make_envelope(generate_signing_key(), claims)
    if case == "unknown_key":
        return make_envelope(key, claims, key_id="unknown-key")
    if case == "wrong_algorithm":
        return make_envelope(key, claims, algorithm="HS256")
    if case == "empty_signature":
        return make_envelope(key, claims, signature=b"")
    return _NO_CASE


def _payload_envelope_case(
    key,  # type: ignore[no-untyped-def]
    case: str,
    claims: dict[str, object],
) -> object:
    if case == "noncanonical_payload":
        return _noncanonical_envelope(make_envelope(key, claims))
    if case == "tampered_payload":
        return _tampered_payload_envelope(make_envelope(key, claims))
    if case == "digest_mismatch":
        return _digest_mismatch_envelope(key, claims)
    return _NO_CASE


def _envelope_for_case(
    pb2,  # type: ignore[no-untyped-def]
    key,  # type: ignore[no-untyped-def]
    case: str,
    claims: dict[str, object],
) -> object:
    envelope = _struct_envelope_case(pb2, key, case, claims)
    if envelope is not _NO_CASE:
        return envelope
    envelope = _payload_envelope_case(key, case, claims)
    if envelope is not _NO_CASE:
        return envelope
    return make_envelope(key, claims)


def _claims_for_case(case: str, claims: dict[str, object]) -> dict[str, object]:
    now = int(time.time())
    if case == "stale":
        return claims_fixture(issued_at=now - 66, expires_at=now + 3600)
    if case == "future":
        return claims_fixture(issued_at=now + 10, expires_at=now + 3600)
    if case == "expired":
        return claims_fixture(issued_at=now - 20, expires_at=now - 10)
    if case == "org_mismatch":
        return claims_fixture(org_id=str(ORG_B))
    if case == "agent_mismatch":
        return claims_fixture(agent_id=str(AGENT_B))
    if case == "agent_id_empty_claim":
        return claims_fixture(agent_id="")
    if case == "subject_id_empty_claim":
        return claims_fixture(subject_id="")
    return claims


def _principal_case(
    case: str,
    claims: dict[str, object],
) -> tuple[str, dict[str, object], dict[str, object]]:
    kind = "user"
    overrides = dict(_PRINCIPAL_OVERRIDES.get(case, {}))
    if case == "subject_id_empty_claim":
        overrides["principal_id"] = "user-1"
    elif case in _SERVICE_CASES:
        kind = "service"
        claims = claims_fixture(subject_id="tok-svc-1")
        if case == "service_token_id_mismatch":
            overrides["token_id"] = "other-token"
        elif case == "service_token_id_empty":
            overrides["token_id"] = ""
        elif case == "service_principal_id_mismatch":
            overrides["principal_id"] = "not-the-agent"
    return kind, overrides, claims


def rejection_material(
    pb2,  # type: ignore[no-untyped-def]
    key,  # type: ignore[no-untyped-def]
    case: str,
):
    verifier = verifier_fixture(key.public_key())
    if case == "revoked_key":
        verifier = verifier_fixture(key.public_key(), revoked=[KEY_ID])
    elif case == "epoch_below_min":
        verifier = verifier_fixture(key.public_key(), min_epoch=4)
    claims = _claims_for_case(case, claims_fixture())
    kind, overrides, claims = _principal_case(case, claims)
    envelope = _envelope_for_case(pb2, key, case, claims)
    principal = principal_fixture(claims, kind, **overrides)
    request = request_fixture(
        pb2,
        None if case == "missing_snapshot" else envelope,
        principal,
    )
    return verifier, request
