"""Policy-snapshot verification, canonicalization, and startup tests."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
from policy_fixture_support import (
    FIXED_NOW,
    KEY_ID,
    cached_signing_key,
    certificate_pem,
    decode_fixture_envelope,
    generate_signing_key,
    key_set_json,
    make_claims,
    make_envelope,
    make_envelope_for_payload,
    public_pem,
)
from server_test_support import settings as support_settings

from app.policy_snapshot import (
    CLOCK_SKEW_SECONDS,
    CONTRACT_VERSION,
    MAX_PAYLOAD_BYTES,
    READ_MAX_AGE_SECONDS,
    PolicySnapshotClaims,
    PolicySnapshotError,
    PolicySnapshotVerifier,
    build_policy_snapshot_verifier,
    canonicalize,
    parse_key_set_json,
    parse_public_key_pem,
    parse_revoked_csv,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "policy_snapshot_envelope.json"
VECTORS_PATH = REPO_ROOT / "engineering/architecture-v2/contracts/jcs-test-vectors.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
VECTORS = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]
ORG_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
AGENT_ID = "12345678-1234-4abc-8def-1234567890ab"
OTHER_ORG_ID = "00000000-0000-4000-8000-000000000001"
OTHER_AGENT_ID = "00000000-0000-4000-8000-000000000002"


def _claims(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "org_id": ORG_ID,
        "agent_id": AGENT_ID,
    }
    payload.update(overrides)
    return make_claims(**payload)  # type: ignore[arg-type]


def _verifier(
    key: object,
    *,
    key_id: str = KEY_ID,
    min_epoch: int = 1,
    revoked: object = (),
    now: object = FIXED_NOW,
    max_age: object = READ_MAX_AGE_SECONDS,
    skew: object = CLOCK_SKEW_SECONDS,
    keys: object = None,
) -> PolicySnapshotVerifier:
    key_map = keys if keys is not None else {key_id: key}  # type: ignore[union-attr]
    clock = None
    if now is not None:
        clock = now if callable(now) else (lambda: float(now))  # type: ignore[arg-type]
    return PolicySnapshotVerifier(
        key_map,
        min_epoch=min_epoch,
        revoked_key_ids=revoked,
        clock=clock,
        max_age_seconds=max_age,
        clock_skew_seconds=skew,
    )


def _verify_error(
    verifier: PolicySnapshotVerifier,
    envelope: object,
    *,
    org_id: str = ORG_ID,
    agent_id: str = AGENT_ID,
    now: object = None,
) -> PolicySnapshotError:
    with pytest.raises(PolicySnapshotError) as exc_info:
        verifier.verify(
            envelope,
            expected_org_id=org_id,
            expected_agent_id=agent_id,
            now=now,  # type: ignore[arg-type]
        )
    return exc_info.value


# ------------------------------------------------------------------ JCS ----


@pytest.mark.parametrize("vector", VECTORS, ids=lambda v: v["name"])
def test_canonicalizer_matches_contract_vectors(vector: dict[str, object]) -> None:
    canonical = canonicalize(vector["input"])
    assert canonical.decode("utf-8") == vector["canonical_utf8"]
    assert hashlib.sha256(canonical).hexdigest() == vector["sha256"]
    assert canonicalize(canonical) == canonical


def test_canonicalizer_roundtrips_bytes_and_normalizes_numbers() -> None:
    assert canonicalize(b'{"b":2,"a":1}') == b'{"a":1,"b":2}'
    assert canonicalize(b'{"n":1.0,"m":-0.0}') == b'{"m":0,"n":1}'
    assert canonicalize({"a": [True, False, None]}) == b'{"a":[true,false,null]}'
    assert canonicalize(b'"a\\/b"') == b'"a/b"'
    assert canonicalize("\u0001é") == b'"\\u0001\xc3\xa9"'


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b'{"a":1,}',
        b'{"a":1,"a":2}',
        b'{"x":1.5}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":-Infinity}',
        b"\xff",
        b'"\\ud800"',
        b'{"x":1e}',
    ],
)
def test_canonicalizer_rejects_malformed_or_non_json_bytes(raw: bytes) -> None:
    with pytest.raises(ValueError):
        canonicalize(raw)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        1.5,
        {1: "a"},
        ("tuple",),
        {"set"},
        object(),
        "\ud800",
    ],
)
def test_canonicalizer_rejects_non_json_python_values(value: object) -> None:
    with pytest.raises(ValueError):
        canonicalize(value)


def test_canonicalizer_rejects_lone_surrogate_object_key() -> None:
    with pytest.raises(ValueError):
        canonicalize({"\ud800": 1})


def test_canonicalizer_rejects_unbounded_numeric_exponents_quickly() -> None:
    started = time.perf_counter()
    payloads = (
        b'{"x":1e999999999}',
        b'{"x":-1e999999999}',
        b'{"x":1e-999999999}',
        b'{"x":' + b"9" * 40 + b"}",
        b'{"x":1e100000}',
    )
    for raw in payloads:
        with pytest.raises(ValueError):
            canonicalize(raw)
    assert time.perf_counter() - started < 0.5


def test_canonicalizer_sorts_utf16_code_units() -> None:
    # U+1F600 encodes as D83D DE00; U+E000 is a single unit E000. UTF-16 order
    # puts the surrogate pair before U+E000, unlike code-point order.
    ordered = canonicalize({"\U0001f600": 1, "\ue000": 2})
    assert ordered == '{"\U0001f600":1,"\ue000":2}'.encode("utf-8")


# --------------------------------------------------------------- golden ----


def _fixture_verifier( *, min_epoch: int | None = None) -> PolicySnapshotVerifier:
    key_id = str(FIXTURE["envelope"]["key_id"])  # type: ignore[index]
    keys = parse_key_set_json(key_set_json(key_id, str(FIXTURE["public_key_pem"])))
    floor = int(FIXTURE["min_epoch"]) if min_epoch is None else min_epoch
    return PolicySnapshotVerifier(
        keys,
        min_epoch=floor,
        clock=lambda: float(FIXTURE["now_unix"]),
    )


def test_go_golden_fixture_verifies_and_matches_claims() -> None:
    envelope = decode_fixture_envelope(FIXTURE)
    claims = FIXTURE["claims"]
    verified = _fixture_verifier().verify(
        envelope,
        expected_org_id=claims["org_id"],
        expected_agent_id=claims["agent_id"],
    )
    assert verified == PolicySnapshotClaims(**claims)
    assert verified.contract_version == CONTRACT_VERSION
    assert canonicalize(envelope["payload"]) == envelope["payload"]
    assert hashlib.sha256(canonicalize(verified_payload(claims))).hexdigest() == verified.digest


def verified_payload(claims: dict[str, object]) -> dict[str, object]:
    blank = dict(claims)
    blank["digest"] = ""
    return blank


def test_go_golden_fixture_respects_epoch_floor() -> None:
    envelope = decode_fixture_envelope(FIXTURE)
    claims = FIXTURE["claims"]
    err = _verify_error(
        _fixture_verifier(min_epoch=int(claims["epoch"]) + 1),
        envelope,
        org_id=claims["org_id"],
        agent_id=claims["agent_id"],
    )
    assert err.reason == "epoch_below_min"


# ------------------------------------------------------------ key parsing ---


def test_parse_public_key_pem_accepts_pkix_and_certificate() -> None:
    key = cached_signing_key()
    pkix = parse_public_key_pem(public_pem(key))
    assert pkix.key_size == 2048
    cert = parse_public_key_pem(certificate_pem(key))
    assert cert.public_numbers() == key.public_key().public_numbers()


def test_parse_public_key_pem_rejects_non_key_material() -> None:
    key = cached_signing_key()
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    ec_key = ec.generate_private_key(ec.SECP256R1())
    ec_pem = ec_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    ed_key = ed25519.Ed25519PrivateKey.generate()
    ed_pem = ed_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    weak_pem = public_pem(generate_signing_key(1024))
    for bad in ["", "   ", "not a pem", private_pem, ec_pem, ed_pem, weak_pem, 123, None]:
        with pytest.raises(ValueError):
            parse_public_key_pem(bad)


def test_parse_public_key_pem_rejects_ec_certificate() -> None:
    ec_key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec")]))
        .public_key(ec_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2020, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2030, 1, 1, tzinfo=UTC))
        .sign(ec_key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    with pytest.raises(ValueError):
        parse_public_key_pem(pem)


def test_parse_key_set_json_accepts_valid_object() -> None:
    key = cached_signing_key()
    parsed = parse_key_set_json(key_set_json(" id ", public_pem(key)))
    assert list(parsed) == ["id"]
    assert parsed["id"].key_size == 2048


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "not-json",
        "[]",
        "{}",
        json.dumps({"k": ""}),
        json.dumps({"k": "not-pem"}),
        json.dumps({" ": public_pem(cached_signing_key())}),
        json.dumps({"k": 123}),
    ],
)
def test_parse_key_set_json_rejects_invalid_inputs(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_key_set_json(raw)


def test_parse_key_set_json_rejects_non_string_and_duplicate_keys() -> None:
    key = cached_signing_key()
    pem_json = json.dumps(public_pem(key))
    with pytest.raises(ValueError):
        parse_key_set_json(123)
    duplicate = f'{{"k":{pem_json},"k":{pem_json}}}'
    with pytest.raises(ValueError):
        parse_key_set_json(duplicate)
    padded_duplicate = f'{{"k":{pem_json}," k ":{pem_json}}}'
    with pytest.raises(ValueError):
        parse_key_set_json(padded_duplicate)


def test_verifier_rejects_invalid_key_sets_and_config() -> None:
    key = cached_signing_key()
    public = key.public_key()
    ec_public = ec.generate_private_key(ec.SECP256R1()).public_key()
    weak_public = generate_signing_key(1024).public_key()
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier([("k", public)])
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({" ": public})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({123: public})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public, " k ": public})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": 123})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": "not-pem"})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": key})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": ec_public})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": weak_public})
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, min_epoch=-1)
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, min_epoch=True)
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, revoked_key_ids=[" "])
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, revoked_key_ids=[123])
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, revoked_key_ids=123)
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, max_age_seconds=-1)
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, max_age_seconds="1")
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, clock_skew_seconds=float("inf"))
    with pytest.raises(ValueError):
        PolicySnapshotVerifier({"k": public}, clock="not-callable")


def test_verifier_accepts_pem_string_key_and_string_revoked_id() -> None:
    key = cached_signing_key()
    verifier = PolicySnapshotVerifier(
        {KEY_ID: public_pem(key)},
        min_epoch=0,
        revoked_key_ids=f" {KEY_ID} ",
        clock=lambda: float(FIXED_NOW),
    )
    env = make_envelope(key, claims=_claims())
    assert _verify_error(verifier, env).reason == "key_revoked"


def test_verifier_clock_validation_and_datetime_clock() -> None:
    key = cached_signing_key()
    env = make_envelope(key, claims=_claims())
    dt_clock = _verifier(
        key.public_key(),
        now=lambda: datetime.fromtimestamp(FIXED_NOW, tz=UTC),
    )
    assert dt_clock.verify(
        env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID
    ).org_id == ORG_ID
    for bad_clock in [lambda: "soon", lambda: True, lambda: float("nan")]:
        with pytest.raises(ValueError):
            _verifier(key.public_key(), now=bad_clock).verify(
                env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID
            )
    assert _verifier(key.public_key(), now=None).verify(
        env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID, now=FIXED_NOW
    ).org_id == ORG_ID


def test_parse_revoked_csv_trims_drops_and_dedupes() -> None:
    assert parse_revoked_csv(" a, b ,,a,c ") == ["a", "b", "c"]
    assert parse_revoked_csv("") == []
    assert parse_revoked_csv(" , ") == []
    with pytest.raises(ValueError):
        parse_revoked_csv(123)  # type: ignore[arg-type]


# ------------------------------------------------------------- verifier ----


def test_verifier_accepts_valid_envelope_from_dict_and_object() -> None:
    key = cached_signing_key()
    claims = _claims()
    env = make_envelope(key, claims=claims)
    verifier = _verifier(key.public_key())
    verified = verifier.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
    assert verified == PolicySnapshotClaims(**claims)

    class _EnvelopeObj:
        algorithm = env["algorithm"]
        key_id = env["key_id"]
        payload = env["payload"]
        signature = env["signature"]

    assert verifier.verify(
        _EnvelopeObj(),
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
    ) == verified
    bytearray_env = {
        **env,
        "payload": bytearray(env["payload"]),  # type: ignore[arg-type]
        "signature": bytearray(env["signature"]),  # type: ignore[arg-type]
    }
    assert verifier.verify(
        bytearray_env,
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
    ) == verified


def test_verifier_envelope_structure_failures() -> None:
    key = cached_signing_key()
    env = make_envelope(key, claims=_claims())
    verifier = _verifier(key.public_key())
    assert _verify_error(verifier, None).reason == "missing"
    cases = [
        {**env, "algorithm": "none"},
        {**env, "algorithm": None},
        {**env, "key_id": 123},
        {**env, "payload": b""},
        {**env, "payload": b"a" * (MAX_PAYLOAD_BYTES + 1)},
        {**env, "payload": "not-bytes"},
        {**env, "signature": b""},
        {**env, "signature": "not-bytes"},
        {"algorithm": "RS256"},
    ]
    for bad in cases:
        assert _verify_error(verifier, bad).reason == "malformed"


def test_verifier_unknown_and_revoked_keys() -> None:
    key = cached_signing_key()
    env = make_envelope(key, claims=_claims())
    verifier = _verifier(key.public_key())
    assert _verify_error(verifier, {**env, "key_id": "missing"}).reason == "key_unknown"
    revoked_known = _verifier(key.public_key(), revoked=[KEY_ID])
    assert _verify_error(revoked_known, env).reason == "key_revoked"
    revoked_unknown = _verifier(key.public_key(), revoked=["missing"])
    assert (
        _verify_error(revoked_unknown, {**env, "key_id": "missing"}).reason
        == "key_revoked"
    )


def test_verifier_signature_and_tamper_failures() -> None:
    key = cached_signing_key()
    claims = _claims()
    env = make_envelope(key, claims=claims)
    verifier = _verifier(key.public_key())
    flipped = bytearray(env["signature"])  # type: ignore[arg-type]
    flipped[0] ^= 0xFF
    assert _verify_error(verifier, {**env, "signature": bytes(flipped)}).reason == (
        "signature_invalid"
    )
    other_key = generate_signing_key()
    wrong_key_env = make_envelope(other_key, claims=claims)
    assert _verify_error(verifier, wrong_key_env).reason == "signature_invalid"
    tampered_payload = env["payload"].replace(b'"permissions":7', b'"permissions":8')  # type: ignore[union-attr]
    assert tampered_payload != env["payload"]
    assert _verify_error(verifier, {**env, "payload": tampered_payload}).reason == (
        "signature_invalid"
    )
    no_digest_claims = {**claims, "digest": "0" * 64}
    payload = canonicalize(no_digest_claims)
    digest_env = make_envelope_for_payload(key, payload)
    assert _verify_error(verifier, digest_env).reason == "signature_invalid"


def test_verifier_rejects_huge_exponent_payload_without_giant_conversion() -> None:
    key = cached_signing_key()
    payload = b'{"x":1e999999999}'
    verifier = _verifier(key.public_key())
    started = time.perf_counter()
    signed = make_envelope_for_payload(key, payload)
    assert _verify_error(verifier, signed).reason == "malformed"
    unsigned = {**signed, "signature": b"x" * 256}
    assert _verify_error(verifier, unsigned).reason == "signature_invalid"
    assert time.perf_counter() - started < 0.5


def test_verifier_rejects_noncanonical_and_malformed_payloads() -> None:
    key = cached_signing_key()
    claims = _claims()
    canonical_payload = canonicalize(claims)
    verifier = _verifier(key.public_key())
    unsorted = json.dumps(claims, separators=(",", ":")).encode("utf-8")
    assert unsorted != canonical_payload
    duplicate = canonical_payload.replace(
        b'"authority":"AuthService"',
        b'"authority":"AuthService","authority":"AuthService"',
        1,
    )
    payloads = [
        b" " + canonical_payload,
        unsorted,
        duplicate,
        b"{not-json",
        b"123",
        canonicalize([1, 2]),
    ]
    for payload in payloads:
        env = make_envelope_for_payload(key, payload)
        assert _verify_error(verifier, env).reason == "malformed"


@pytest.mark.parametrize(
    ("issued_offset", "expires_offset", "now_offset", "accepted"),
    [
        (0, 3600, 65, True),
        (0, 3600, 66, False),
        (5, 3600, 0, True),
        (6, 3600, 0, False),
        (0, 10, 15, True),
        (0, 10, 16, False),
        (0, 10, 20, False),
    ],
)
def test_verifier_freshness_boundaries(
    issued_offset: int,
    expires_offset: int,
    now_offset: int,
    accepted: bool,
) -> None:
    key = cached_signing_key()
    claims = _claims(
        issued_at=FIXED_NOW + issued_offset,
        expires_at=FIXED_NOW + expires_offset,
    )
    env = make_envelope(key, claims=claims)
    verifier = _verifier(key.public_key(), now=FIXED_NOW + now_offset)
    if accepted:
        assert verifier.verify(
            env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID
        ).issued_at == claims["issued_at"]
    else:
        assert _verify_error(verifier, env).reason == "expired"


def test_verifier_custom_age_and_skew_bounds() -> None:
    key = cached_signing_key()
    claims = _claims(issued_at=FIXED_NOW, expires_at=FIXED_NOW + 3600)
    env = make_envelope(key, claims=claims)
    ok = _verifier(key.public_key(), now=FIXED_NOW + 30, max_age=30, skew=0)
    assert ok.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
    expired = _verifier(key.public_key(), now=FIXED_NOW + 31, max_age=30, skew=0)
    assert _verify_error(expired, env).reason == "expired"


def test_verifier_epoch_org_and_agent_bindings() -> None:
    key = cached_signing_key()
    claims = _claims(epoch=3)
    env = make_envelope(key, claims=claims)
    ok = _verifier(key.public_key(), min_epoch=3)
    assert ok.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID).epoch == 3
    below = _verifier(key.public_key(), min_epoch=4)
    assert _verify_error(below, env).reason == "epoch_below_min"
    assert _verify_error(ok, env, org_id=OTHER_ORG_ID).reason == "org_mismatch"
    assert _verify_error(ok, env, org_id="").reason == "org_mismatch"
    assert _verify_error(ok, env, agent_id=OTHER_AGENT_ID).reason == "agent_mismatch"
    assert _verify_error(ok, env, agent_id="").reason == "agent_mismatch"
    other_org_claims = _claims(org_id=OTHER_ORG_ID)
    other_org_env = make_envelope(key, claims=other_org_claims)
    assert _verify_error(ok, other_org_env).reason == "org_mismatch"
    other_agent_claims = _claims(agent_id=OTHER_AGENT_ID)
    other_agent_env = make_envelope(key, claims=other_agent_claims)
    assert _verify_error(ok, other_agent_env).reason == "agent_mismatch"


_CLAIM_MUTATIONS = [
    ("missing_authority", lambda c: c.pop("authority")),
    ("extra_key", lambda c: c.__setitem__("extra", 1)),
    ("contract_version", lambda c: c.__setitem__("contract_version", "policy-snapshot.v2")),
    ("authority", lambda c: c.__setitem__("authority", "rogue")),
    ("org_empty", lambda c: c.__setitem__("org_id", "")),
    ("org_upper", lambda c: c.__setitem__("org_id", ORG_ID.upper())),
    ("org_not_uuid", lambda c: c.__setitem__("org_id", "not-a-uuid")),
    ("agent_empty", lambda c: c.__setitem__("agent_id", "")),
    ("agent_upper", lambda c: c.__setitem__("agent_id", AGENT_ID.upper())),
    ("subject_empty", lambda c: c.__setitem__("subject_id", "   ")),
    ("subject_too_long", lambda c: c.__setitem__("subject_id", "s" * 257)),
    ("snapshot_empty", lambda c: c.__setitem__("snapshot_id", "")),
    ("snapshot_too_long", lambda c: c.__setitem__("snapshot_id", "s" * 129)),
    ("epoch_zero", lambda c: c.__setitem__("epoch", 0)),
    ("epoch_string", lambda c: c.__setitem__("epoch", "3")),
    ("epoch_bool", lambda c: c.__setitem__("epoch", True)),
    ("epoch_too_large", lambda c: c.__setitem__("epoch", 1 << 63)),
    ("permissions_negative", lambda c: c.__setitem__("permissions", -1)),
    ("permissions_bool", lambda c: c.__setitem__("permissions", True)),
    ("permissions_string", lambda c: c.__setitem__("permissions", "7")),
    ("issued_zero", lambda c: c.__setitem__("issued_at", 0)),
    ("expires_equal", lambda c: c.__setitem__("expires_at", c["issued_at"])),
    ("expires_before", lambda c: c.__setitem__("expires_at", 1)),
    ("digest_missing", lambda c: c.pop("digest")),
    ("digest_short", lambda c: c.__setitem__("digest", "a" * 63)),
    ("digest_upper", lambda c: c.__setitem__("digest", "A" * 64)),
    ("digest_nonhex", lambda c: c.__setitem__("digest", "g" * 64)),
    ("digest_int", lambda c: c.__setitem__("digest", 123)),
]


@pytest.mark.parametrize(
    "mutate",
    [mutation for _, mutation in _CLAIM_MUTATIONS],
    ids=[name for name, _ in _CLAIM_MUTATIONS],
)
def test_verifier_rejects_invalid_claim_schemas(mutate) -> None:  # type: ignore[no-untyped-def]
    key = cached_signing_key()
    claims = _claims()
    mutate(claims)
    payload = canonicalize(claims)
    env = make_envelope_for_payload(key, payload)
    err = _verify_error(_verifier(key.public_key()), env)
    assert err.reason == "malformed"


def test_verifier_accepts_duck_typed_envelope_mapping() -> None:
    key = cached_signing_key()
    env = make_envelope(key, claims=_claims())
    verifier = _verifier(key.public_key())
    envelope = dict(env)
    assert verifier.verify(
        envelope,
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
    ).org_id == ORG_ID


# --------------------------------------------------------- startup config ---


def _cfg(**overrides: object):
    return support_settings(**overrides)


def test_config_development_unconfigured_allows_legacy() -> None:
    assert build_policy_snapshot_verifier(_cfg()) is None


def test_config_development_configured_builds_verifier() -> None:
    key = cached_signing_key()
    cfg = _cfg(policy_public_keys=key_set_json(KEY_ID, public_pem(key)))
    verifier = build_policy_snapshot_verifier(cfg)
    assert isinstance(verifier, PolicySnapshotVerifier)
    env = make_envelope(key, claims=_claims())
    assert verifier.verify(
        env,
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
        now=FIXED_NOW,
    ).org_id == ORG_ID


def test_config_inline_keys_win_over_file(tmp_path: Path) -> None:
    key = cached_signing_key()
    missing_file = tmp_path / "missing.json"
    cfg = _cfg(
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_public_keys_file=str(missing_file),
    )
    assert build_policy_snapshot_verifier(cfg) is not None
    bad_inline = _cfg(
        policy_public_keys="not-json",
        policy_public_keys_file=str(tmp_path / "valid.json"),
    )
    (tmp_path / "valid.json").write_text(
        key_set_json(KEY_ID, public_pem(key)), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS is invalid"):
        build_policy_snapshot_verifier(bad_inline)


def test_config_file_keys_load_and_validate(tmp_path: Path) -> None:
    key = cached_signing_key()
    valid_path = tmp_path / "keys.json"
    valid_path.write_text(key_set_json(KEY_ID, public_pem(key)), encoding="utf-8")
    cfg = _cfg(policy_public_keys_file=str(valid_path))
    verifier = build_policy_snapshot_verifier(cfg)
    assert isinstance(verifier, PolicySnapshotVerifier)

    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE") as exc:
        build_policy_snapshot_verifier(_cfg(policy_public_keys_file=str(tmp_path / "no")))
    assert str(tmp_path / "no") not in str(exc.value)
    empty_path = tmp_path / "empty.json"
    empty_path.write_text("  \n", encoding="utf-8")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE is empty"):
        build_policy_snapshot_verifier(_cfg(policy_public_keys_file=str(empty_path)))
    marker_path = tmp_path / "bad.json"
    marker = "SECRET-PEM-marker"
    marker_path.write_text(f'{{"k":"{marker}"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE") as exc:
        build_policy_snapshot_verifier(_cfg(policy_public_keys_file=str(marker_path)))
    assert marker not in str(exc.value)
    assert "BEGIN" not in str(exc.value)


def test_config_invalid_inline_key_material_never_echoes_content() -> None:
    marker = "SECRET-INLINE-marker"
    cfg = _cfg(policy_public_keys=json.dumps({KEY_ID: marker}))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS is invalid") as exc:
        build_policy_snapshot_verifier(cfg)
    assert marker not in str(exc.value)
    assert KEY_ID not in str(exc.value)


def test_config_revoked_or_epoch_floor_requires_keys_in_development() -> None:
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS") as exc:
        build_policy_snapshot_verifier(_cfg(policy_revoked_key_ids="old-key"))
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS" in str(exc.value)
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH") as exc:
        build_policy_snapshot_verifier(_cfg(policy_min_epoch=2))
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS" in str(exc.value)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_config_protected_profiles_require_keys_and_epoch_floor(environment: str) -> None:
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS") as exc:
        build_policy_snapshot_verifier(_cfg(environment=environment))
    assert "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE" in str(exc.value)
    key = cached_signing_key()
    cfg_with_keys = _cfg(
        environment=environment,
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=0,
    )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH") as exc:
        build_policy_snapshot_verifier(cfg_with_keys)
    assert "IBEX_CONTEXT_POLICY_MIN_EPOCH" in str(exc.value)
    cfg_ok = _cfg(
        environment=environment,
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_min_epoch=1,
    )
    assert isinstance(build_policy_snapshot_verifier(cfg_ok), PolicySnapshotVerifier)


def test_config_rejects_invalid_environment_and_epoch_values() -> None:
    for environment in ["prod", "DEVELOPMENT", "", None, 1]:
        with pytest.raises(ValueError, match="IBEX_ENV"):
            build_policy_snapshot_verifier(_cfg(environment=environment))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
        build_policy_snapshot_verifier(_cfg(policy_min_epoch=-1))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
        build_policy_snapshot_verifier(_cfg(policy_min_epoch=True))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_MIN_EPOCH"):
        build_policy_snapshot_verifier(_cfg(policy_min_epoch=1 << 63))
    key = cached_signing_key()
    # Whitespace-only revoked CSV normalizes to no revoked ids.
    verifier = build_policy_snapshot_verifier(
        _cfg(
            policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
            policy_revoked_key_ids=" , ",
        )
    )
    assert verifier is not None


def test_config_rejects_non_string_policy_settings() -> None:
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS"):
        build_policy_snapshot_verifier(_cfg(policy_public_keys=123))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE"):
        build_policy_snapshot_verifier(_cfg(policy_public_keys_file=123))
    with pytest.raises(ValueError, match="IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS"):
        build_policy_snapshot_verifier(_cfg(policy_revoked_key_ids=123))


def test_config_revoked_key_id_is_enforced_by_built_verifier() -> None:
    key = cached_signing_key()
    cfg = _cfg(
        environment="development",
        policy_public_keys=key_set_json(KEY_ID, public_pem(key)),
        policy_revoked_key_ids=f" old , {KEY_ID} ",
    )
    verifier = build_policy_snapshot_verifier(cfg)
    assert verifier is not None
    env = make_envelope(key, claims=_claims())
    assert (
        _verify_error(verifier, env, now=FIXED_NOW).reason == "key_revoked"
    )
