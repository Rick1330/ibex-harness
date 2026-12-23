"""Policy-snapshot verifier acceptance, tamper, freshness, and binding tests."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from policy_fixture_support import (
    FIXED_NOW,
    KEY_ID,
    cached_signing_key,
    decode_fixture_envelope,
    generate_signing_key,
    key_set_json,
    make_claims,
    make_envelope,
    make_envelope_for_payload,
)

from app.policy_jcs import canonicalize
from app.policy_keys import parse_key_set_json
from app.policy_snapshot import (
    CLOCK_SKEW_SECONDS,
    CONTRACT_VERSION,
    MAX_KEY_ID_BYTES,
    MAX_PAYLOAD_BYTES,
    MAX_SIGNATURE_BYTES,
    READ_MAX_AGE_SECONDS,
    PolicySnapshotClaims,
    PolicySnapshotError,
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
)

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "policy_snapshot_envelope.json"
FIXTURE = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
ORG_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
AGENT_ID = "12345678-1234-4abc-8def-1234567890ab"
OTHER_ORG_ID = "00000000-0000-4000-8000-000000000001"
OTHER_AGENT_ID = "00000000-0000-4000-8000-000000000002"


def _claims(**overrides: object) -> dict[str, object]:
    org_id = str(overrides.pop("org_id", ORG_ID))
    agent_id = str(overrides.pop("agent_id", AGENT_ID))
    return make_claims(org_id, agent_id, **overrides)


def _config(
    min_epoch: int = 1,
    revoked: object = (),
    max_age: object = READ_MAX_AGE_SECONDS,
    skew: object = CLOCK_SKEW_SECONDS,
) -> PolicySnapshotVerifierConfig:
    return PolicySnapshotVerifierConfig(
        min_epoch=min_epoch,
        revoked_key_ids=revoked,
        max_age_seconds=max_age,  # type: ignore[arg-type]
        clock_skew_seconds=skew,  # type: ignore[arg-type]
    )


def _verifier(
    key: object,
    *,
    config: PolicySnapshotVerifierConfig | None = None,
    now: object = FIXED_NOW,
) -> PolicySnapshotVerifier:
    clock = None
    if now is not None:
        clock = now if callable(now) else (lambda: float(now))  # type: ignore[arg-type]
    return PolicySnapshotVerifier(
        {KEY_ID: key},
        config=_config() if config is None else config,
        clock=clock,
    )


def _verify_error(
    verifier: PolicySnapshotVerifier,
    envelope: object,
    *,
    expected: tuple[str, str] = (ORG_ID, AGENT_ID),
    now: object = None,
) -> PolicySnapshotError:
    with pytest.raises(PolicySnapshotError) as exc_info:
        verifier.verify(
            envelope,
            expected_org_id=expected[0],
            expected_agent_id=expected[1],
            now=now,  # type: ignore[arg-type]
        )
    return exc_info.value


# --------------------------------------------------------------- golden ----


def _fixture_verifier(*, min_epoch: int | None = None) -> PolicySnapshotVerifier:
    envelope_meta = FIXTURE["envelope"]
    assert isinstance(envelope_meta, dict)
    key_id = str(envelope_meta["key_id"])
    keys = parse_key_set_json(key_set_json(key_id, str(FIXTURE["public_key_pem"])))
    floor = int(FIXTURE["min_epoch"]) if min_epoch is None else min_epoch
    return PolicySnapshotVerifier(
        keys,
        config=PolicySnapshotVerifierConfig(min_epoch=floor),
        clock=lambda: float(FIXTURE["now_unix"]),
    )


def test_go_golden_fixture_verifies_and_matches_claims() -> None:
    envelope = decode_fixture_envelope(FIXTURE)
    claims = FIXTURE["claims"]
    assert isinstance(claims, dict)
    verified = _fixture_verifier().verify(
        envelope,
        expected_org_id=str(claims["org_id"]),
        expected_agent_id=str(claims["agent_id"]),
    )
    assert verified == PolicySnapshotClaims(**claims)  # type: ignore[arg-type]
    assert verified.contract_version == CONTRACT_VERSION
    payload = envelope["payload"]
    assert isinstance(payload, bytes)
    assert canonicalize(payload) == payload
    blank = dict(claims)
    blank["digest"] = ""
    assert hashlib.sha256(canonicalize(blank)).hexdigest() == verified.digest


def test_go_golden_fixture_respects_epoch_floor() -> None:
    envelope = decode_fixture_envelope(FIXTURE)
    claims = FIXTURE["claims"]
    assert isinstance(claims, dict)
    err = _verify_error(
        _fixture_verifier(min_epoch=int(claims["epoch"]) + 1),  # type: ignore[arg-type]
        envelope,
        expected=(str(claims["org_id"]), str(claims["agent_id"])),
    )
    assert err.reason == "epoch_below_min"


# ------------------------------------------------------------- verifier ----


def test_verifier_accepts_valid_envelope_from_dict_and_object() -> None:
    key = cached_signing_key()
    claims = _claims()
    env = make_envelope(key, claims)
    verifier = _verifier(key.public_key())
    verified = verifier.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
    assert verified == PolicySnapshotClaims(**claims)  # type: ignore[arg-type]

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
    env = make_envelope(key, _claims())
    verifier = _verifier(key.public_key())
    assert _verify_error(verifier, None).reason == "missing"
    cases = [
        {**env, "algorithm": "none"},
        {**env, "algorithm": None},
        {**env, "key_id": 123},
        {**env, "key_id": ""},
        {**env, "key_id": "k" * (MAX_KEY_ID_BYTES + 1)},
        {**env, "payload": b""},
        {**env, "payload": b"a" * (MAX_PAYLOAD_BYTES + 1)},
        {**env, "payload": "not-bytes"},
        {**env, "signature": b""},
        {**env, "signature": b"x" * (MAX_SIGNATURE_BYTES + 1)},
        {**env, "signature": "not-bytes"},
        {"algorithm": "RS256"},
    ]
    for bad in cases:
        assert _verify_error(verifier, bad).reason == "malformed"


def test_verifier_unknown_and_revoked_keys() -> None:
    key = cached_signing_key()
    env = make_envelope(key, _claims())
    verifier = _verifier(key.public_key())
    assert _verify_error(verifier, {**env, "key_id": "missing"}).reason == "key_unknown"
    revoked_known = _verifier(key.public_key(), config=_config(revoked=[KEY_ID]))
    assert _verify_error(revoked_known, env).reason == "key_revoked"
    revoked_unknown = _verifier(key.public_key(), config=_config(revoked=["missing"]))
    assert (
        _verify_error(revoked_unknown, {**env, "key_id": "missing"}).reason
        == "key_revoked"
    )


def test_verifier_signature_and_tamper_failures() -> None:
    key = cached_signing_key()
    claims = _claims()
    env = make_envelope(key, claims)
    verifier = _verifier(key.public_key())
    flipped = bytearray(env["signature"])  # type: ignore[arg-type]
    flipped[0] ^= 0xFF
    assert _verify_error(verifier, {**env, "signature": bytes(flipped)}).reason == (
        "signature_invalid"
    )
    other_key = generate_signing_key()
    wrong_key_env = make_envelope(other_key, claims)
    assert _verify_error(verifier, wrong_key_env).reason == "signature_invalid"
    payload = env["payload"]
    assert isinstance(payload, bytes)
    tampered_payload = payload.replace(b'"permissions":7', b'"permissions":8')
    assert tampered_payload != payload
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
    env = make_envelope(key, claims)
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
    env = make_envelope(key, claims)
    ok_config = _config(min_epoch=1, max_age=30, skew=0)
    ok = _verifier(key.public_key(), config=ok_config, now=FIXED_NOW + 30)
    assert ok.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID)
    bad = _verifier(
        key.public_key(),
        config=ok_config,
        now=FIXED_NOW + 31,
    )
    assert _verify_error(bad, env).reason == "expired"


def test_verifier_epoch_org_and_agent_bindings() -> None:
    key = cached_signing_key()
    claims = _claims(epoch=3)
    env = make_envelope(key, claims)
    ok = _verifier(key.public_key(), config=_config(min_epoch=3))
    assert ok.verify(env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID).epoch == 3
    below = _verifier(key.public_key(), config=_config(min_epoch=4))
    assert _verify_error(below, env).reason == "epoch_below_min"
    assert _verify_error(
        ok, env, expected=(OTHER_ORG_ID, AGENT_ID)
    ).reason == "org_mismatch"
    assert _verify_error(ok, env, expected=("", AGENT_ID)).reason == "org_mismatch"
    assert _verify_error(
        ok, env, expected=(ORG_ID, OTHER_AGENT_ID)
    ).reason == "agent_mismatch"
    assert _verify_error(ok, env, expected=(ORG_ID, "")).reason == "agent_mismatch"
    other_org_env = make_envelope(key, _claims(org_id=OTHER_ORG_ID))
    assert _verify_error(ok, other_org_env).reason == "org_mismatch"
    other_agent_env = make_envelope(key, _claims(agent_id=OTHER_AGENT_ID))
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


def test_verifier_rejects_out_of_safe_range_integer_claims() -> None:
    key = cached_signing_key()
    verifier = _verifier(key.public_key())
    for epoch in (1 << 53, 1 << 63):
        claims = _claims()
        claims["epoch"] = epoch
        payload = json.dumps(claims, separators=(",", ":")).encode("utf-8")
        env = make_envelope_for_payload(key, payload)
        assert _verify_error(verifier, env).reason == "malformed"


def test_verifier_clock_validation_and_datetime_clock() -> None:
    key = cached_signing_key()
    env = make_envelope(key, _claims())
    dt_clock = _verifier(
        key.public_key(),
        now=lambda: datetime.fromtimestamp(FIXED_NOW, tz=UTC),
    )
    assert dt_clock.verify(
        env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID
    ).org_id == ORG_ID
    for bad_clock in [lambda: "soon", lambda: True, lambda: float("nan")]:
        bad_verifier = _verifier(key.public_key(), now=bad_clock)
        with pytest.raises(ValueError):
            bad_verifier.verify(
                env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID
            )
    assert _verifier(key.public_key(), now=None).verify(
        env, expected_org_id=ORG_ID, expected_agent_id=AGENT_ID, now=FIXED_NOW
    ).org_id == ORG_ID


def test_verifier_accepts_duck_typed_envelope_mapping() -> None:
    key = cached_signing_key()
    env = make_envelope(key, _claims())
    verifier = _verifier(key.public_key())
    assert verifier.verify(
        dict(env),
        expected_org_id=ORG_ID,
        expected_agent_id=AGENT_ID,
    ).org_id == ORG_ID
