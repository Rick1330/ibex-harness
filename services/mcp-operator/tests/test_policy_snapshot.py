"""PolicySnapshot verifier, JCS canonicalization, key parsing, and codec tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import grpc
import ibex_jcs
import pytest
from authclient import policy_snapshot as ps_module
from authclient.codec import _WIRE_LEN, AuthCodecError, _tag, encode_varint
from authclient.policy_snapshot import (
    MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES,
    GRPCPolicySnapshotFetcher,
    PolicySnapshotDeniedError,
    PolicySnapshotEnvelopeWire,
    PolicySnapshotUnavailableError,
    decode_issue_policy_snapshot_response,
    encode_issue_policy_snapshot_request,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import app.policy_jcs
from app.policy_snapshot import (
    PolicySnapshotAgentMismatchError,
    PolicySnapshotEnvelope,
    PolicySnapshotExpiredError,
    PolicySnapshotKeyRevokedError,
    PolicySnapshotKeyUnknownError,
    PolicySnapshotMalformedError,
    PolicySnapshotOrgMismatchError,
    PolicySnapshotSignatureError,
    PolicySnapshotSubjectMismatchError,
    PolicySnapshotVerificationError,
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
    build_policy_snapshot_verifier,
    canonicalize_json,
    parse_policy_key_set_json,
)
from tests.policy_snapshot_support import (
    TEST_KEY_ID,
    clock_at,
    mutate_envelope,
    other_public_key_pem,
    other_signing_key,
    public_keys_json,
    sign_claims,
    signed_claims,
)

JCS_VECTORS = (
    Path(__file__).resolve().parents[3]
    / "engineering"
    / "architecture-v2"
    / "contracts"
    / "jcs-test-vectors.json"
)
ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
AGENT_A = "33333333-3333-3333-3333-333333333333"
AGENT_B = "44444444-4444-4444-4444-444444444444"
SUBJECT = "user-a"
NOW = 1_800_000_000


def _config(**overrides: object) -> PolicySnapshotVerifierConfig:
    config_kwargs: dict[str, object] = {
        "keys": parse_policy_key_set_json(public_keys_json()),
        "clock": clock_at(NOW),
    }
    config_kwargs.update(overrides)
    return PolicySnapshotVerifierConfig(**config_kwargs)  # type: ignore[arg-type]


def _verifier(**overrides: object) -> PolicySnapshotVerifier:
    return PolicySnapshotVerifier(_config(**overrides))


def _claims(**overrides: object) -> dict:
    base: dict[str, object] = {
        "org_id": ORG_A,
        "subject_id": SUBJECT,
        "agent_id": AGENT_A,
        "permissions": 7,
        "now": NOW,
    }
    base.update(overrides)
    return signed_claims(**base)


def _envelope(**claim_overrides: object) -> PolicySnapshotEnvelope:
    wire = sign_claims(_claims(**claim_overrides))
    return PolicySnapshotEnvelope(
        algorithm=wire.algorithm,
        key_id=wire.key_id,
        payload=wire.payload,
        signature=wire.signature,
    )


def _verify(envelope: PolicySnapshotEnvelope, **overrides: str):
    params = {
        "expected_org_id": ORG_A,
        "expected_agent_id": AGENT_A,
        "expected_subject_id": SUBJECT,
    }
    params.update(overrides)
    return _verifier().verify(envelope, **params)


def test_policy_jcs_is_a_thin_adapter_over_shared_jcs() -> None:
    assert app.policy_jcs.canonicalize_json is ibex_jcs.canonicalize_json
    assert app.policy_jcs.CanonicalizationError is ibex_jcs.CanonicalizationError
    assert app.policy_jcs.MAX_SAFE_INTEGER == ibex_jcs.MAX_SAFE_INTEGER
    assert app.policy_jcs.MAX_PAYLOAD_BYTES == 16 * 1024


def test_contract_jcs_vectors() -> None:
    vectors = json.loads(JCS_VECTORS.read_text(encoding="utf-8"))["vectors"]
    assert vectors
    for vector in vectors:
        canonical = canonicalize_json(vector["input"])
        assert canonical == vector["canonical_utf8"].encode("utf-8"), vector["name"]
        assert hashlib.sha256(canonical).hexdigest() == vector["sha256"], vector["name"]


def test_canonicalize_rejects_unsafe_values() -> None:
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json({"x": float("nan")})
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json({"x": float("inf")})
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json({"x": (1 << 53)})
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json({1: "non-string-key"})
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json({"\ud800": "lone-surrogate"})
    deeply_nested = json.loads("[" * 3000 + "]" * 3000)
    with pytest.raises(PolicySnapshotMalformedError):
        canonicalize_json(deeply_nested)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1e-5, "0.00001"),
        (1.5e-5, "0.000015"),
        (1e-6, "0.000001"),
        (1e-7, "1e-7"),
        (0.1, "0.1"),
        (123.456, "123.456"),
        (1e20, "100000000000000000000"),
        (1e21, "1e+21"),
        (-2.5, "-2.5"),
        (-0.0, "0"),
    ],
)
def test_canonicalize_es6_number_thresholds(value: float, expected: str) -> None:
    assert canonicalize_json({"n": value}) == ('{"n":' + expected + "}").encode("utf-8")


def test_parse_policy_key_set_json_accepts_valid_keys() -> None:
    key_set = parse_policy_key_set_json(public_keys_json())
    assert key_set.key_ids == (TEST_KEY_ID,)
    assert key_set.lookup(TEST_KEY_ID) is not None
    assert key_set.lookup("missing") is None


def test_parse_policy_key_set_json_rejects_invalid_inputs() -> None:
    for raw in ("", "   ", "{not json", "{}", json.dumps({"v1": "not-a-pem"})):
        with pytest.raises(ValueError):
            parse_policy_key_set_json(raw)
    with pytest.raises(TypeError, match="JSON object"):
        parse_policy_key_set_json("[]")
    with pytest.raises(TypeError, match="entries must be strings"):
        parse_policy_key_set_json('{"v1": 5}')
    duplicate_keys = json.dumps(
        {"v1": other_public_key_pem(), " v1 ": other_public_key_pem()}
    )
    with pytest.raises(ValueError, match="duplicate policy snapshot key id"):
        parse_policy_key_set_json(duplicate_keys)
    ec_key = ec.generate_private_key(ec.SECP384R1())
    ec_pem = ec_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    ec_json = json.dumps({"v1": ec_pem})
    with pytest.raises(ValueError, match="is invalid"):
        parse_policy_key_set_json(ec_json)
    valid_pem = json.loads(public_keys_json())[TEST_KEY_ID]
    too_long = json.dumps({"k" * 129: valid_pem})
    with pytest.raises(ValueError, match="exceeds decoder limit"):
        parse_policy_key_set_json(too_long)
    duplicate_entries = (
        '{"v1":' + json.dumps(valid_pem) + ',"v1":' + json.dumps(valid_pem) + "}"
    )
    with pytest.raises(ValueError, match="duplicate policy snapshot key id"):
        parse_policy_key_set_json(duplicate_entries)
    max_length = parse_policy_key_set_json(json.dumps({"k" * 128: valid_pem}))
    assert max_length.key_ids == ("k" * 128,)


def test_verify_accepts_a_valid_envelope() -> None:
    claims = _verify(_envelope())
    assert claims.org_id == ORG_A
    assert claims.agent_id == AGENT_A
    assert claims.subject_id == SUBJECT
    assert claims.permissions == 7
    assert claims.epoch == 1


def test_verify_rejects_revoked_and_unknown_keys() -> None:
    envelope = _envelope()
    revoked = _verifier(revoked_key_ids=(TEST_KEY_ID,))
    with pytest.raises(PolicySnapshotKeyRevokedError):
        revoked.verify(
            envelope,
            expected_org_id=ORG_A,
            expected_agent_id=AGENT_A,
            expected_subject_id=SUBJECT,
        )
    unknown = _envelope()
    unknown_wire = mutate_envelope(unknown, key_id="other-key")  # type: ignore[arg-type]
    with pytest.raises(PolicySnapshotVerificationError) as exc:
        _verify(unknown_wire)  # type: ignore[arg-type]
    assert isinstance(exc.value, PolicySnapshotKeyUnknownError)


def test_verify_rejects_wrong_signer_and_tampered_signature() -> None:
    claims = _claims()
    wrong_signer = sign_claims(claims, private_key=other_signing_key())
    wrong_signer_envelope = PolicySnapshotEnvelope(
        algorithm=wrong_signer.algorithm,
        key_id=wrong_signer.key_id,
        payload=wrong_signer.payload,
        signature=wrong_signer.signature,
    )
    with pytest.raises(PolicySnapshotSignatureError):
        _verify(wrong_signer_envelope)
    envelope = _envelope()
    bad_signature = bytes([envelope.signature[0] ^ 0xFF]) + envelope.signature[1:]
    tampered = mutate_envelope(envelope, signature=bad_signature)
    with pytest.raises(PolicySnapshotSignatureError):
        _verify(tampered)


def test_verify_rejects_hostile_payload_shapes_as_malformed() -> None:
    envelopes = [
        PolicySnapshotEnvelope(
            algorithm="RS256",
            key_id=TEST_KEY_ID,
            payload=b'{"n":' + b"9" * 5000 + b"}",
            signature=b"sig",
        ),
        PolicySnapshotEnvelope(
            algorithm="RS256",
            key_id=TEST_KEY_ID,
            payload=b"[" * 3000 + b"]" * 3000,
            signature=b"sig",
        ),
        _envelope(expires_at=(1 << 53) - 1),
        _envelope(digest="é" * 64),
    ]
    for envelope in envelopes:
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(envelope)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"{" + b"x" * (16 * 1024) + b"}",
        b'{"a":1, "b":2}',
        b'{"a":1,"a":2}',
        b"\xff\xfe",
        b"[]",
    ],
)
def test_verify_rejects_malformed_payloads(payload: bytes) -> None:
    envelope = PolicySnapshotEnvelope(
        algorithm="RS256", key_id=TEST_KEY_ID, payload=payload, signature=b"sig"
    )
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(envelope)


def test_verify_rejects_bad_envelope_shape() -> None:
    envelope = _envelope()
    bad_algorithm = mutate_envelope(envelope, algorithm="HS256")
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(bad_algorithm)
    empty_signature = mutate_envelope(envelope, signature=b"")
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(empty_signature)
    oversized_signature = mutate_envelope(envelope, signature=b"x" * 1025)
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(oversized_signature)
    for field in ("payload", "signature"):
        for bad_value in ("not-bytes", 123, None, ["not", "bytes"]):
            bad = mutate_envelope(envelope, **{field: bad_value})  # type: ignore[arg-type]
            with pytest.raises(PolicySnapshotMalformedError):
                _verify(bad)  # type: ignore[arg-type]
    for wrapper in (bytearray, memoryview):
        accepted = mutate_envelope(
            envelope,
            payload=wrapper(envelope.payload),
            signature=wrapper(envelope.signature),
        )
        claims = _verify(accepted)  # type: ignore[arg-type]
        assert claims.org_id == ORG_A
        assert claims.agent_id == AGENT_A
        assert claims.subject_id == SUBJECT
    released = memoryview(bytearray(b"x"))
    released.release()

    class _LyingBytes(bytes):
        """A bytes subclass whose len lies; its buffer size remains authoritative."""

        def __len__(self) -> int:
            return 1

        def __ne__(self, other: object) -> bool:
            return False

    for field in ("payload", "signature"):
        bad = mutate_envelope(envelope, **{field: released})  # type: ignore[arg-type]
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(bad)  # type: ignore[arg-type]
        lying = _LyingBytes(b"x" * 20000)
        bad = mutate_envelope(envelope, **{field: lying})  # type: ignore[arg-type]
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(bad)  # type: ignore[arg-type]
    oversized_payload = mutate_envelope(envelope, payload=bytearray(b"x" * 20000))
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(oversized_payload)
    oversized_signature = memoryview(b"x" * 2000)
    try:
        bad_signature = mutate_envelope(envelope, signature=oversized_signature)
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(bad_signature)  # type: ignore[arg-type]
    finally:
        oversized_signature.release()
    wrapped = mutate_envelope(
        envelope,
        payload=_LyingBytes(envelope.payload),
        signature=_LyingBytes(envelope.signature),
    )
    claims = _verify(wrapped)  # type: ignore[arg-type]
    assert claims.org_id == ORG_A
    assert claims.permissions == 7

    class _BufferErrorBytes(bytes):
        def __buffer__(self, flags: int):  # type: ignore[override]
            raise BufferError("boom")

    for field in ("payload", "signature"):
        bad = mutate_envelope(envelope, **{field: _BufferErrorBytes(b"x")})  # type: ignore[arg-type]
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(bad)  # type: ignore[arg-type]


def test_verify_rejects_bad_envelope_key_id_shapes() -> None:
    envelope = _envelope()
    for key_id in ("", "k" * 129, "é" * 65, 123, None, b"v1", "\ud800"):
        bad_key_id = mutate_envelope(envelope, key_id=key_id)
        with pytest.raises(PolicySnapshotMalformedError):
            _verify(bad_key_id)  # type: ignore[arg-type]
    whitespace_key_id = mutate_envelope(envelope, key_id=" ")
    with pytest.raises(PolicySnapshotKeyUnknownError):
        _verify(whitespace_key_id)  # type: ignore[arg-type]


def test_revoked_key_ids_contract() -> None:
    envelope = _envelope()
    accepted: tuple[tuple[object, bool], ...] = (
        (None, False),
        ((), False),
        ([], False),
        ((TEST_KEY_ID,), True),
        ([TEST_KEY_ID], True),
        (TEST_KEY_ID, True),
    )
    for revoked_key_ids, expect_revoked in accepted:
        verifier = _verifier(revoked_key_ids=revoked_key_ids)
        if expect_revoked:
            with pytest.raises(PolicySnapshotKeyRevokedError):
                verifier.verify(
                    envelope,
                    expected_org_id=ORG_A,
                    expected_agent_id=AGENT_A,
                    expected_subject_id=SUBJECT,
                )
        else:
            claims = verifier.verify(
                envelope,
                expected_org_id=ORG_A,
                expected_agent_id=AGENT_A,
                expected_subject_id=SUBJECT,
            )
            assert claims.epoch == 1

    built = build_policy_snapshot_verifier(
        public_keys_json(), revoked_key_ids=TEST_KEY_ID, clock=clock_at(NOW)
    )
    with pytest.raises(PolicySnapshotKeyRevokedError):
        built.verify(
            envelope,
            expected_org_id=ORG_A,
            expected_agent_id=AGENT_A,
            expected_subject_id=SUBJECT,
        )

    rejected: tuple[tuple[object, type[Exception], str], ...] = (
        ({"v1"}, TypeError, "sequence of key ids"),
        ({"v1": "v2"}, TypeError, "sequence of key ids"),
        ((raw for raw in ("v1",)), TypeError, "sequence of key ids"),
        ("", ValueError, "must not be empty"),
        ((123,), TypeError, "must be text"),
        ((" ",), ValueError, "must not be empty"),
        (("",), ValueError, "must not be empty"),
        (("k" * 129,), ValueError, "decoder limit"),
        (("\ud800",), ValueError, "not valid text"),
        (b"v1", TypeError, "sequence of key ids"),
        (bytearray(b"v1"), TypeError, "sequence of key ids"),
    )
    for revoked_key_ids, exc_type, match in rejected:
        with pytest.raises(exc_type, match=match):
            _verifier(revoked_key_ids=revoked_key_ids)


def test_verify_rejects_digest_mismatch() -> None:
    claims = _claims()
    claims["digest"] = "0" * 64
    wire = sign_claims(claims)
    envelope = PolicySnapshotEnvelope(
        algorithm=wire.algorithm,
        key_id=wire.key_id,
        payload=wire.payload,
        signature=wire.signature,
    )
    with pytest.raises(PolicySnapshotSignatureError):
        _verify(envelope)


@pytest.mark.parametrize(
    "override",
    [
        {"contract_version": "policy-snapshot.v2"},
        {"authority": "OtherAuthority"},
        {"org_id": ""},
        {"subject_id": ""},
        {"snapshot_id": ""},
        {"epoch": 0},
        {"permissions": -1},
        {"issued_at": 0},
        {"expires_at": NOW},
    ],
)
def test_verify_rejects_invalid_claim_structure(override: dict) -> None:
    invalid = _envelope(**override)
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(invalid)


def test_verify_rejects_missing_extra_or_noninteger_claims() -> None:
    claims = _claims()
    claims.pop("subject_id")
    wire = sign_claims(claims)
    missing_subject = PolicySnapshotEnvelope(
        algorithm=wire.algorithm,
        key_id=wire.key_id,
        payload=wire.payload,
        signature=wire.signature,
    )
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(missing_subject)
    extra_claim = _envelope(unexpected="field")
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(extra_claim)
    float_epoch = _envelope(epoch=1.5)
    with pytest.raises(PolicySnapshotMalformedError):
        _verify(float_epoch)


def test_verify_enforces_org_agent_and_subject_bindings() -> None:
    envelope = _envelope()
    with pytest.raises(PolicySnapshotOrgMismatchError):
        _verify(envelope, expected_org_id=ORG_B)
    with pytest.raises(PolicySnapshotOrgMismatchError):
        _verify(envelope, expected_org_id="")
    with pytest.raises(PolicySnapshotAgentMismatchError):
        _verify(envelope, expected_agent_id=AGENT_B)
    with pytest.raises(PolicySnapshotSubjectMismatchError):
        _verify(envelope, expected_subject_id="user-b")
    with pytest.raises(PolicySnapshotSubjectMismatchError):
        _verify(envelope, expected_subject_id="")
    org_scoped = _envelope(agent_id="")
    with pytest.raises(PolicySnapshotAgentMismatchError):
        _verify(org_scoped, expected_agent_id=AGENT_A)


def test_verify_enforces_epoch_floor() -> None:
    envelope = _envelope(epoch=1)
    verifier = _verifier(min_epoch=2)
    with pytest.raises(PolicySnapshotExpiredError):
        verifier.verify(
            envelope,
            expected_org_id=ORG_A,
            expected_agent_id=AGENT_A,
            expected_subject_id=SUBJECT,
        )
    current = _envelope(epoch=2)
    verifier.verify(
        current,
        expected_org_id=ORG_A,
        expected_agent_id=AGENT_A,
        expected_subject_id=SUBJECT,
    )


def test_verify_freshness_boundaries_with_skew() -> None:
    envelope = _envelope(now=NOW, expires_at=NOW + 60)
    # Age 65s and expiry+5s are the inclusive clock-skew boundary.
    claims = _verify_at(envelope, NOW + 65)
    assert claims.issued_at == NOW
    with pytest.raises(PolicySnapshotExpiredError):
        _verify_at(envelope, NOW + 66)
    short = _envelope(now=NOW, expires_at=NOW + 10)
    _verify_at(short, NOW + 15)
    with pytest.raises(PolicySnapshotExpiredError):
        _verify_at(short, NOW + 16)


def test_verify_rejects_future_issued_at_beyond_skew() -> None:
    future = _envelope(now=NOW + 6, expires_at=NOW + 60)
    with pytest.raises(PolicySnapshotExpiredError):
        _verify_at(future, NOW)
    within_skew = _envelope(now=NOW + 5, expires_at=NOW + 60)
    _verify_at(within_skew, NOW)


def _verify_at(envelope: PolicySnapshotEnvelope, when: int):
    verifier = _verifier(clock=clock_at(when))
    return verifier.verify(
        envelope,
        expected_org_id=ORG_A,
        expected_agent_id=AGENT_A,
        expected_subject_id=SUBJECT,
    )


@pytest.mark.parametrize(
    ("overrides", "exc_type", "match"),
    [
        ({"min_epoch": -1}, ValueError, "must be >= 0"),
        ({"min_epoch": True}, TypeError, "must be an integer"),
        ({"min_epoch": 1.0}, TypeError, "must be an integer"),
        ({"min_epoch": "1"}, TypeError, "must be an integer"),
        ({"min_epoch": 1 << 60}, ValueError, "out of range"),
        ({"revoked_key_ids": (" ",)}, ValueError, "must not be empty"),
        ({"revoked_key_ids": ("",)}, ValueError, "must not be empty"),
        ({"revoked_key_ids": ""}, ValueError, "must not be empty"),
        ({"revoked_key_ids": ("k" * 129,)}, ValueError, "decoder limit"),
        ({"revoked_key_ids": (123,)}, TypeError, "must be text"),
        ({"revoked_key_ids": b"v1"}, TypeError, "sequence of key ids"),
        ({"revoked_key_ids": bytearray(b"v1")}, TypeError, "sequence of key ids"),
        ({"revoked_key_ids": ("\ud800",)}, ValueError, "not valid text"),
        ({"clock": "not-callable"}, TypeError, "callable"),
    ],
)
def test_verifier_configuration_validation(
    overrides: dict, exc_type: type[Exception], match: str
) -> None:
    with pytest.raises(exc_type, match=match):
        PolicySnapshotVerifier(_config(**overrides))


def test_issue_policy_snapshot_request_codec() -> None:
    assert encode_issue_policy_snapshot_request("") == b""
    encoded = encode_issue_policy_snapshot_request(AGENT_A)
    assert AGENT_A.encode("utf-8") in encoded
    with pytest.raises(AuthCodecError):
        encode_issue_policy_snapshot_request("a" * 129)


def _wire_field(field: int, raw: bytes) -> bytes:
    return _tag(field, _WIRE_LEN) + encode_varint(len(raw)) + raw


def _response_bytes() -> bytes:
    envelope = (
        _wire_field(1, b"RS256")
        + _wire_field(2, b"v1")
        + _wire_field(3, b'{"claims":1}')
        + _wire_field(4, b"signature")
    )
    return _wire_field(1, envelope)


def test_issue_policy_snapshot_response_codec() -> None:
    decoded = decode_issue_policy_snapshot_response(_response_bytes())
    assert decoded == PolicySnapshotEnvelopeWire(
        algorithm="RS256", key_id="v1", payload=b'{"claims":1}', signature=b"signature"
    )
    with pytest.raises(AuthCodecError, match="missing envelope"):
        decode_issue_policy_snapshot_response(b"")
    oversized_response = b"x" * (MAX_POLICY_SNAPSHOT_ENVELOPE_BYTES + 1)
    with pytest.raises(AuthCodecError, match="too large"):
        decode_issue_policy_snapshot_response(oversized_response)
    oversized_envelope_payload = _wire_field(1, _wire_field(3, b"x" * 20000))
    with pytest.raises(AuthCodecError):
        decode_issue_policy_snapshot_response(oversized_envelope_payload)


def test_issue_policy_snapshot_response_roundtrip_signature() -> None:
    envelope = sign_claims(_claims())
    raw = _wire_field(
        1,
        _wire_field(1, envelope.algorithm.encode())
        + _wire_field(2, envelope.key_id.encode())
        + _wire_field(3, envelope.payload)
        + _wire_field(4, envelope.signature),
    )
    decoded = decode_issue_policy_snapshot_response(raw)
    assert decoded.payload == envelope.payload
    assert decoded.signature == envelope.signature


class _FakeChannel:
    def __init__(self, stub: object) -> None:
        self.stub = stub
        self.closed = False
        self.method = ""
        self.request_serializer = None

    def unary_unary(self, method: str, *, request_serializer, response_deserializer):
        del response_deserializer
        self.method = method
        self.request_serializer = request_serializer

        async def call(request: object, *, timeout: float, metadata: object) -> object:
            encoded = self.request_serializer(request)
            return await self.stub(encoded, timeout=timeout, metadata=metadata)

        return call

    async def close(self) -> None:
        self.closed = True


async def test_grpc_policy_snapshot_fetcher_forwards_bearer_metadata(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def stub(request: bytes, *, timeout: float, metadata) -> bytes:
        captured["request"] = request
        captured["timeout"] = timeout
        captured["metadata"] = metadata
        return _response_bytes()

    channel = _FakeChannel(stub)
    monkeypatch.setattr(ps_module, "open_auth_channel", lambda target, ca: channel)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    envelope = await fetcher.issue("tok-secret", AGENT_A)
    await fetcher.aclose()

    assert envelope.key_id == "v1"
    assert channel.method == "/ibex.auth.v1.AuthService/IssuePolicySnapshot"
    assert channel.closed is True
    assert captured["request"] == encode_issue_policy_snapshot_request(AGENT_A)
    assert captured["timeout"] == 0.25
    assert captured["metadata"] == (("authorization", "Bearer tok-secret"),)
    assert "tok-secret" not in repr(envelope)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (grpc.StatusCode.PERMISSION_DENIED, PolicySnapshotDeniedError),
        (grpc.StatusCode.UNAUTHENTICATED, PolicySnapshotDeniedError),
        (grpc.StatusCode.INVALID_ARGUMENT, PolicySnapshotDeniedError),
        (grpc.StatusCode.UNAVAILABLE, PolicySnapshotUnavailableError),
        (grpc.StatusCode.DEADLINE_EXCEEDED, PolicySnapshotUnavailableError),
        (grpc.StatusCode.FAILED_PRECONDITION, PolicySnapshotUnavailableError),
        (grpc.StatusCode.INTERNAL, PolicySnapshotUnavailableError),
    ],
)
async def test_grpc_policy_snapshot_fetcher_maps_rpc_errors(
    monkeypatch, code: grpc.StatusCode, expected: type[Exception]
) -> None:
    async def stub(_request: bytes, *, timeout: float, metadata) -> bytes:
        del timeout, metadata
        raise grpc.aio.AioRpcError(code, None, None, "grpc failure detail", None)

    channel = _FakeChannel(stub)
    monkeypatch.setattr(ps_module, "open_auth_channel", lambda target, ca: channel)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    with pytest.raises(expected) as exc:
        await fetcher.issue("tok-secret", "")
    assert "tok-secret" not in str(exc.value)
    assert exc.value.__cause__ is None
    assert "grpc failure detail" not in str(exc.value)


async def test_grpc_policy_snapshot_fetcher_rejects_incomplete_responses(
    monkeypatch,
) -> None:
    async def stub(_request: bytes, *, timeout: float, metadata) -> bytes:
        del timeout, metadata
        return _wire_field(1, _wire_field(1, b"RS256"))

    channel = _FakeChannel(stub)
    monkeypatch.setattr(ps_module, "open_auth_channel", lambda target, ca: channel)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    with pytest.raises(PolicySnapshotUnavailableError):
        await fetcher.issue("tok-secret", "")
    with pytest.raises(PolicySnapshotDeniedError):
        await fetcher.issue("   ", "")


def test_grpc_policy_snapshot_fetcher_opens_channel_only_inside_running_loop(
    monkeypatch,
) -> None:
    recorded: dict[str, object] = {}

    async def stub(_request: bytes, *, timeout: float, metadata) -> bytes:
        del timeout, metadata
        return _response_bytes()

    channel = _FakeChannel(stub)

    def fake_open(target: str, ca: str | None) -> _FakeChannel:
        del target, ca
        recorded["loop"] = asyncio.get_running_loop()
        return channel

    monkeypatch.setattr(ps_module, "open_auth_channel", fake_open)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    assert recorded == {}

    async def run_in_loop() -> PolicySnapshotEnvelopeWire:
        envelope = await fetcher.issue("tok-secret", AGENT_A)
        await fetcher.aclose()
        return envelope

    envelope = asyncio.run(run_in_loop())
    assert envelope.key_id == "v1"
    assert recorded["loop"] is not None
    assert channel.closed is True


def test_grpc_policy_snapshot_fetcher_prepare_opens_channel_once_in_loop(monkeypatch) -> None:
    opened: list[object] = []

    async def stub(_request: bytes, *, timeout: float, metadata) -> bytes:
        del timeout, metadata
        return _response_bytes()

    channel = _FakeChannel(stub)

    def fake_open(target: str, ca: str | None) -> _FakeChannel:
        del target, ca
        opened.append(asyncio.get_running_loop())
        return channel

    monkeypatch.setattr(ps_module, "open_auth_channel", fake_open)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    assert opened == []

    async def run_in_loop() -> None:
        fetcher.prepare()
        assert len(opened) == 1
        await fetcher.issue("tok-secret", AGENT_A)
        assert len(opened) == 1
        await fetcher.aclose()

    asyncio.run(run_in_loop())
    assert channel.closed is True


async def test_grpc_policy_snapshot_fetcher_rejects_oversized_agent_id(monkeypatch) -> None:
    def fail_open(_target: str, _ca: str | None) -> _FakeChannel:
        raise AssertionError("channel must not open for an invalid request")

    monkeypatch.setattr(ps_module, "open_auth_channel", fail_open)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, None)
    with pytest.raises(PolicySnapshotDeniedError):
        await fetcher.issue("tok-secret", "a" * 129)


async def test_grpc_policy_snapshot_fetcher_maps_channel_open_failures(monkeypatch) -> None:
    def fail_open(_target: str, _ca: str | None) -> _FakeChannel:
        raise ValueError("unreadable policy CA /secret/path")

    monkeypatch.setattr(ps_module, "open_auth_channel", fail_open)
    fetcher = GRPCPolicySnapshotFetcher("127.0.0.1:9091", 0.25, "/secret/path")
    with pytest.raises(PolicySnapshotUnavailableError) as exc:
        await fetcher.issue("tok-secret", "")
    assert exc.value.__cause__ is None
    assert "secret" not in str(exc.value)
    assert "tok-secret" not in str(exc.value)
