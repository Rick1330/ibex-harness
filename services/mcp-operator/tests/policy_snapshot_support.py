"""Test support for policy-snapshot signing, verification, and fetchers.

The RSA key pair is generated once per test process and never committed. Tests
that mint snapshots use the same RFC 8785 claim canonicalization as the Go
issuer so verification exercises the real digest contract; the canonicalizer
itself is pinned against ``engineering/architecture-v2/contracts/jcs-test-vectors.json``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from uuid import uuid4

from authclient.policy_snapshot import (
    PolicySnapshotDeniedError,
    PolicySnapshotEnvelopeWire,
)
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from mcp_gateway import GatewayPrincipal

from app.policy_snapshot import (
    ALGORITHM_RS256,
    AUTHORITY_AUTH_SERVICE,
    CONTRACT_VERSION,
    canonicalize_json,
)

TEST_KEY_ID = "test-policy-v1"


@lru_cache(maxsize=1)
def test_signing_key() -> rsa.RSAPrivateKey:
    # 3072-bit test-only key: above the 2048-bit production floor and the
    # scanner recommendation floor for newly introduced RSA keys.
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


@lru_cache(maxsize=1)
def test_public_key_pem() -> str:
    public_key = test_signing_key().public_key()
    return public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


@lru_cache(maxsize=1)
def public_keys_json(key_id: str = TEST_KEY_ID) -> str:
    return json.dumps({key_id: test_public_key_pem()})


def other_public_key_pem() -> str:
    """A valid but untrusted RSA public key (different key from the signer)."""
    public_key = other_signing_key().public_key()
    return public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


@lru_cache(maxsize=1)
def other_signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=3072)


def signed_claims(**overrides: Any) -> dict[str, Any]:
    """Build a claim mapping with a correct digest unless overridden."""
    now = int(overrides.pop("now", datetime.now(UTC).timestamp()))
    claims: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "authority": AUTHORITY_AUTH_SERVICE,
        "org_id": str(uuid4()),
        "subject_id": "subject-1",
        "agent_id": "",
        "snapshot_id": "snapshot-1",
        "epoch": 1,
        "permissions": 0,
        "issued_at": now,
        "expires_at": now + 60,
        "digest": "",
    }
    claims.update(overrides)
    if not claims.get("digest"):
        unsigned = dict(claims)
        unsigned["digest"] = ""
        claims["digest"] = hashlib.sha256(canonicalize_json(unsigned)).hexdigest()
    return claims


def sign_claims(
    claims: Mapping[str, Any],
    *,
    private_key: rsa.RSAPrivateKey | None = None,
    key_id: str = TEST_KEY_ID,
    algorithm: str = ALGORITHM_RS256,
) -> PolicySnapshotEnvelopeWire:
    """Serialize, sign (RS256 / PKCS#1 v1.5) canonical claims into an envelope."""
    payload = canonicalize_json(dict(claims))
    key = private_key or test_signing_key()
    # NOSONAR python:S5542 - RS256 requires PKCS#1 v1.5 signature padding.
    signature = key.sign(payload, padding.PKCS1v15(), hashes.SHA256())
    return PolicySnapshotEnvelopeWire(
        algorithm=algorithm,
        key_id=key_id,
        payload=payload,
        signature=signature,
    )


def envelope_for_principal(
    principal: GatewayPrincipal,
    agent_id: str,
    **overrides: Any,
) -> PolicySnapshotEnvelopeWire:
    """Mint a snapshot envelope matching the AuthService issuance contract."""
    issued_at = int(overrides.pop("issued_at", datetime.now(UTC).timestamp()))
    ttl_seconds = int(overrides.pop("ttl_seconds", 60))
    snapshot_id = overrides.pop("snapshot_id", f"snap-{uuid4().hex}")
    epoch = overrides.pop("epoch", 1)
    permissions = overrides.pop("permissions", principal.permissions)
    claims = signed_claims(
        org_id=str(principal.org_id),
        subject_id=principal.principal_id or principal.token_id or "",
        agent_id=agent_id,
        snapshot_id=snapshot_id,
        epoch=epoch,
        permissions=permissions,
        issued_at=issued_at,
        expires_at=issued_at + ttl_seconds,
        **overrides,
    )
    return sign_claims(claims)


def resign_envelope(
    envelope: PolicySnapshotEnvelopeWire,
    *,
    claims: Mapping[str, Any],
    key_id: str | None = None,
    algorithm: str | None = None,
) -> PolicySnapshotEnvelopeWire:
    return sign_claims(
        claims,
        key_id=envelope.key_id if key_id is None else key_id,
        algorithm=envelope.algorithm if algorithm is None else algorithm,
    )


def mutate_envelope(
    envelope: PolicySnapshotEnvelopeWire, **overrides: Any
) -> PolicySnapshotEnvelopeWire:
    return replace(envelope, **overrides)


@dataclass
class StaticSnapshotFetcher:
    """In-memory IssuePolicySnapshot client used by unit and HTTP tests."""

    principals: Mapping[str, GatewayPrincipal]
    mint: Callable[[str, str, GatewayPrincipal], PolicySnapshotEnvelopeWire] | None = None
    error: Exception | None = None
    calls: list[tuple[str, str]] | None = None
    closed: bool = False

    def __post_init__(self) -> None:
        if self.calls is None:
            self.calls = []

    async def issue(self, bearer: str, agent_id: str) -> PolicySnapshotEnvelopeWire:
        assert self.calls is not None
        self.calls.append((bearer, agent_id))
        if self.error is not None:
            raise self.error
        principal = self.principals.get(bearer)
        if principal is None:
            raise PolicySnapshotDeniedError()
        if self.mint is not None:
            return self.mint(bearer, agent_id, principal)
        return envelope_for_principal(principal, agent_id)

    async def aclose(self) -> None:
        self.closed = True


def shift_claims(claims: Mapping[str, Any], seconds: int) -> dict[str, Any]:
    """Return claims with the validity window shifted by ``seconds``."""
    shifted = dict(claims)
    shifted["issued_at"] = int(claims["issued_at"]) + seconds
    shifted["expires_at"] = int(claims["expires_at"]) + seconds
    shifted["digest"] = ""
    unsigned = dict(shifted)
    unsigned["digest"] = ""
    shifted["digest"] = hashlib.sha256(canonicalize_json(unsigned)).hexdigest()
    return shifted


def clock_at(epoch_seconds: int) -> Callable[[], datetime]:
    return lambda: datetime.fromtimestamp(epoch_seconds, tz=UTC)


def now_plus(seconds: int) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)


__all__ = [
    "TEST_KEY_ID",
    "StaticSnapshotFetcher",
    "clock_at",
    "envelope_for_principal",
    "mutate_envelope",
    "now_plus",
    "other_public_key_pem",
    "public_keys_json",
    "resign_envelope",
    "shift_claims",
    "sign_claims",
    "signed_claims",
    "test_public_key_pem",
    "test_signing_key",
]
