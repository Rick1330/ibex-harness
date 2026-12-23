"""Policy key-set parsing, PEM validation, and verifier configuration tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime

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
    generate_signing_key,
    key_set_json,
    make_claims,
    make_envelope,
    public_pem,
)

from app.policy_config import parse_revoked_csv
from app.policy_keys import MAX_KEY_ID_BYTES, parse_key_set_json, parse_public_key_pem
from app.policy_snapshot import (
    PolicySnapshotError,
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
)

ORG_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
AGENT_ID = "12345678-1234-4abc-8def-1234567890ab"


def _config(**overrides: object) -> PolicySnapshotVerifierConfig:
    values: dict[str, object] = {"min_epoch": 0}
    values.update(overrides)
    return PolicySnapshotVerifierConfig(**values)  # type: ignore[arg-type]


def _rejected_verifier(
    keys: object,
    config: object = None,
    **extra: object,
) -> None:
    kwargs: dict[str, object] = {}
    if config is not None:
        kwargs["config"] = config
    kwargs.update(extra)
    with pytest.raises(ValueError):
        PolicySnapshotVerifier(keys, **kwargs)  # type: ignore[arg-type]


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
    ec_key = ec.generate_private_key(ec.SECP384R1())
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
    ec_key = ec.generate_private_key(ec.SECP384R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec")]))
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec")]))
        .public_key(ec_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2020, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2030, 1, 1, tzinfo=UTC))
        .sign(ec_key, hashes.SHA384())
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


def test_parse_key_set_json_rejects_overlong_key_ids() -> None:
    key = cached_signing_key()
    with pytest.raises(ValueError, match="exceeds"):
        parse_key_set_json(key_set_json("k" * (MAX_KEY_ID_BYTES + 1), public_pem(key)))


def test_verifier_rejects_invalid_key_sets_and_config() -> None:
    key = cached_signing_key()
    public = key.public_key()
    ec_public = ec.generate_private_key(ec.SECP384R1()).public_key()
    weak_public = generate_signing_key(1024).public_key()
    for keys in (
        {},
        [("k", public)],
        {" ": public},
        {123: public},
        {"k": public, " k ": public},
        {"k": 123},
        {"k": "not-pem"},
        {"k": key},
        {"k": ec_public},
        {"k": weak_public},
    ):
        _rejected_verifier(keys)
    for bad_config, extra in (
        (_config(min_epoch=-1), {}),
        (_config(min_epoch=True), {}),
        (_config(revoked_key_ids=[" "]), {}),
        (_config(revoked_key_ids=[123]), {}),
        (_config(revoked_key_ids=123), {}),
        (_config(max_age_seconds=-1), {}),
        (_config(max_age_seconds="1"), {}),
        (_config(clock_skew_seconds=float("inf")), {}),
        (None, {"clock": "not-callable"}),
    ):
        _rejected_verifier({"k": public}, bad_config, **extra)


def test_verifier_accepts_pem_string_key_and_string_revoked_id() -> None:
    key = cached_signing_key()
    verifier = PolicySnapshotVerifier(
        {KEY_ID: public_pem(key)},
        config=PolicySnapshotVerifierConfig(
            min_epoch=0,
            revoked_key_ids=f" {KEY_ID} ",
        ),
        clock=lambda: float(FIXED_NOW),
    )
    claims = make_claims(ORG_ID, AGENT_ID)
    with pytest.raises(PolicySnapshotError) as exc_info:
        verifier.verify(
            make_envelope(key, claims),
            expected_org_id=ORG_ID,
            expected_agent_id=AGENT_ID,
        )
    assert exc_info.value.reason == "key_revoked"


def test_parse_revoked_csv_trims_drops_and_dedupes() -> None:
    assert parse_revoked_csv(" a, b ,,a,c ") == ["a", "b", "c"]
    assert parse_revoked_csv("") == []
    assert parse_revoked_csv(" , ") == []
    with pytest.raises(ValueError):
        parse_revoked_csv(123)  # type: ignore[arg-type]
