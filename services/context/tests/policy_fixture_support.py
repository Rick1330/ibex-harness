"""Test helpers for signing policy-snapshot envelopes in Python.

These helpers are test-only: they generate ephemeral keys in memory and never
commit private key material. The cross-language golden fixture lives at
``tests/fixtures/policy_snapshot_envelope.json`` and contains only the public
key, envelope, and claims.
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from functools import lru_cache

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from app.policy_snapshot import canonicalize

FIXED_NOW = 1_700_000_000
KEY_ID = "policy-test-key"


@lru_cache(maxsize=1)
def cached_signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def generate_signing_key(key_size: int = 2048) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=key_size)


def public_pem(key: rsa.RSAPrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )


def certificate_pem(key: rsa.RSAPrivateKey) -> str:
    subject = issuer = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "policy-test")]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2020, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2030, 1, 1, tzinfo=UTC))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def key_set_json(key_id: str, pem: str) -> str:
    return json.dumps({key_id: pem})


def make_claims(
    *,
    org_id: str,
    agent_id: str,
    subject_id: str = "user-1",
    snapshot_id: str = "snapshot-1",
    epoch: int = 3,
    permissions: int = 7,
    issued_at: int = FIXED_NOW,
    expires_at: int | None = None,
) -> dict[str, object]:
    claims: dict[str, object] = {
        "contract_version": "policy-snapshot.v1",
        "authority": "AuthService",
        "org_id": org_id,
        "subject_id": subject_id,
        "agent_id": agent_id,
        "snapshot_id": snapshot_id,
        "epoch": epoch,
        "permissions": permissions,
        "issued_at": issued_at,
        "expires_at": (
            issued_at + 60 if expires_at is None else expires_at
        ),
        "digest": "",
    }
    claims["digest"] = digest_for_claims(claims)
    return claims


def canonical_claims_payload(claims: dict[str, object]) -> bytes:
    """Canonicalize claims exactly as given (no digest recomputation)."""
    return canonicalize(claims)


def digest_for_claims(claims: dict[str, object]) -> str:
    blanked = dict(claims)
    blanked["digest"] = ""
    return hashlib.sha256(canonicalize(blanked)).hexdigest()


def sign_payload(key: rsa.RSAPrivateKey, payload: bytes) -> bytes:
    return key.sign(payload, padding.PKCS1v15(), hashes.SHA256())


def make_envelope(
    key: rsa.RSAPrivateKey,
    *,
    claims: dict[str, object],
    key_id: str = KEY_ID,
    algorithm: str = "RS256",
    signature: bytes | None = None,
) -> dict[str, object]:
    payload = canonical_claims_payload(claims)
    return make_envelope_for_payload(
        key,
        payload,
        key_id=key_id,
        algorithm=algorithm,
        signature=signature,
    )


def make_envelope_for_payload(
    key: rsa.RSAPrivateKey,
    payload: bytes,
    *,
    key_id: str = KEY_ID,
    algorithm: str = "RS256",
    signature: bytes | None = None,
) -> dict[str, object]:
    return {
        "algorithm": algorithm,
        "key_id": key_id,
        "payload": payload,
        "signature": sign_payload(key, payload) if signature is None else signature,
    }


def decode_fixture_envelope(fixture: dict[str, object]) -> dict[str, object]:
    raw = fixture["envelope"]
    assert isinstance(raw, dict)
    return {
        "algorithm": raw["algorithm"],
        "key_id": raw["key_id"],
        "payload": base64.b64decode(raw["payload"]),
        "signature": base64.b64decode(raw["signature"]),
    }
