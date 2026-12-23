"""AuthService-issued ``policy-snapshot.v1`` envelope verification.

The gRPC caller token authenticates *who* called the context service. The
signed policy snapshot additionally binds the verified ``PrincipalContext`` to
AuthService-attested claims: org, agent, subject, permissions, snapshot id,
digest, and policy epoch. Verification is fail-closed and runs before parsing
the domain request or touching Redis / memory.

The wire contract mirrors ``packages/policysnapshot``:

* exact canonical JCS payload bytes (rejecting non-canonical encodings);
* exact schema keys/values and prefix-free digest check;
* RS256 (PKCS#1 v1.5 / SHA-256) signature over the exact raw payload bytes;
* explicit revoked key ids checked before key lookup;
* freshness bounds for the read class (60s max age + 5s clock skew) with
  expiry always authoritative;
* minimum policy epoch and exact org / agent binding.

Error reasons are bounded strings. Messages never carry payloads, signatures,
key material, or raw claim values.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.policy_claims import (
    CONTRACT_VERSION,
    PolicySnapshotClaims,
    _verify_claim_digest,
    _verify_claims_payload,
)
from app.policy_errors import (
    REASON_AGENT_MISMATCH,
    REASON_EPOCH_BELOW_MIN,
    REASON_EXPIRED,
    REASON_KEY_REVOKED,
    REASON_KEY_UNKNOWN,
    REASON_MALFORMED,
    REASON_MISSING,
    REASON_ORG_MISMATCH,
    REASON_SIGNATURE_INVALID,
    PolicySnapshotError,
    fail_policy_snapshot,
)
from app.policy_jcs import MAX_SAFE_INTEGER
from app.policy_keys import MAX_KEY_ID_BYTES, _normalize_keys, _normalize_revoked

ALGORITHM_RS256: Final[str] = "RS256"
MAX_PAYLOAD_BYTES: Final[int] = 16 * 1024
MAX_SIGNATURE_BYTES: Final[int] = 1024
READ_MAX_AGE_SECONDS: Final[float] = 60.0
CLOCK_SKEW_SECONDS: Final[float] = 5.0


@dataclass(frozen=True, slots=True)
class PolicySnapshotVerifierConfig:
    """Immutable verification policy options (rotation/freshness/epoch)."""

    min_epoch: int = 0
    revoked_key_ids: object = ()
    max_age_seconds: float = READ_MAX_AGE_SECONDS
    clock_skew_seconds: float = CLOCK_SKEW_SECONDS


def _require_int_not_bool(value: object, message: str) -> int:
    if isinstance(value, bool):
        raise ValueError(message)  # noqa: TRY004
    if not isinstance(value, int):
        raise ValueError(message)  # noqa: TRY004
    return value


def _validate_non_negative_int(value: object, label: str) -> int:
    message = f"{label} must be a non-negative integer"
    parsed = _require_int_not_bool(value, message)
    if parsed < 0:
        raise ValueError(message)
    if parsed > MAX_SAFE_INTEGER:
        raise ValueError(f"{label} is out of range")
    return parsed


def _require_number_not_bool(value: object, message: str) -> None:
    if isinstance(value, bool):
        raise ValueError(message)  # noqa: TRY004
    if not isinstance(value, (int, float)):
        raise ValueError(message)  # noqa: TRY004


def _validate_non_negative_finite(value: object, label: str) -> float:
    message = f"{label} must be a non-negative number"
    _require_number_not_bool(value, message)
    parsed = float(cast(float, value))
    if not math.isfinite(parsed):
        raise ValueError(f"{label} must be a non-negative finite number")
    if parsed < 0:
        raise ValueError(f"{label} must be a non-negative finite number")
    return parsed


def _envelope_field(envelope: object, name: str) -> object:
    if isinstance(envelope, Mapping):
        return envelope.get(name)
    return getattr(envelope, name, None)


def _envelope_bytes(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    raise fail_policy_snapshot(REASON_MALFORMED)


def _extract_envelope(envelope: object) -> tuple[object, object, bytes, bytes]:
    if envelope is None:
        raise fail_policy_snapshot(REASON_MISSING)
    algorithm = _envelope_field(envelope, "algorithm")
    key_id = _envelope_field(envelope, "key_id")
    payload = _envelope_bytes(_envelope_field(envelope, "payload"))
    signature = _envelope_bytes(_envelope_field(envelope, "signature"))
    return algorithm, key_id, payload, signature


def _require_algorithm_and_key_id(algorithm: object, key_id: object) -> None:
    if algorithm != ALGORITHM_RS256:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if not isinstance(key_id, str):
        raise fail_policy_snapshot(REASON_MALFORMED)
    if not key_id or len(key_id.encode("utf-8")) > MAX_KEY_ID_BYTES:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _require_payload_bounds(payload: bytes) -> None:
    if not payload:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _require_signature_bounds(signature: bytes) -> None:
    if not signature:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if len(signature) > MAX_SIGNATURE_BYTES:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _require_payload_and_signature(payload: bytes, signature: bytes) -> None:
    _require_payload_bounds(payload)
    _require_signature_bounds(signature)


def _require_envelope_shape(
    algorithm: object,
    key_id: object,
    payload: bytes,
    signature: bytes,
) -> None:
    _require_algorithm_and_key_id(algorithm, key_id)
    _require_payload_and_signature(payload, signature)


def _require_claim_org(claims: PolicySnapshotClaims, expected_org_id: object) -> None:
    if not isinstance(expected_org_id, str):
        raise fail_policy_snapshot(REASON_ORG_MISMATCH)
    if claims.org_id != expected_org_id:
        raise fail_policy_snapshot(REASON_ORG_MISMATCH)


def _require_claim_agent(
    claims: PolicySnapshotClaims,
    expected_agent_id: object,
) -> None:
    if not isinstance(expected_agent_id, str):
        raise fail_policy_snapshot(REASON_AGENT_MISMATCH)
    if not expected_agent_id:
        raise fail_policy_snapshot(REASON_AGENT_MISMATCH)
    if claims.agent_id != expected_agent_id:
        raise fail_policy_snapshot(REASON_AGENT_MISMATCH)


def _require_claim_scope(
    claims: PolicySnapshotClaims,
    expected_org_id: object,
    expected_agent_id: object,
) -> None:
    _require_claim_org(claims, expected_org_id)
    _require_claim_agent(claims, expected_agent_id)


def _verify_signature(key: rsa.RSAPublicKey, payload: bytes, signature: bytes) -> None:
    # RS256 pins PKCS#1 v1.5 signature padding with SHA-256. The signature is
    # verified over the exact raw payload bytes, never a re-canonicalized copy.
    try:
        key.verify(signature, payload, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError):
        raise fail_policy_snapshot(REASON_SIGNATURE_INVALID) from None


def _require_callable_or_none(clock: object) -> None:
    if clock is not None and not callable(clock):
        raise ValueError("policy snapshot clock must be callable")


class PolicySnapshotVerifier:
    """Verify AuthService-issued RS256 policy-snapshot envelopes."""

    def __init__(
        self,
        keys: object,
        *,
        config: PolicySnapshotVerifierConfig | None = None,
        clock: Callable[[], object] | None = None,
    ) -> None:
        options = config if config is not None else PolicySnapshotVerifierConfig()
        self._keys = _normalize_keys(keys)
        self._min_epoch = _validate_non_negative_int(
            options.min_epoch, "policy minimum epoch"
        )
        self._revoked = _normalize_revoked(options.revoked_key_ids)
        self._max_age = _validate_non_negative_finite(
            options.max_age_seconds, "policy max age"
        )
        self._clock_skew = _validate_non_negative_finite(
            options.clock_skew_seconds, "policy clock skew"
        )
        _require_callable_or_none(clock)
        self._clock = time.time if clock is None else clock

    def verify(
        self,
        envelope: object,
        *,
        expected_org_id: str,
        expected_agent_id: str,
        now: float | None = None,
    ) -> PolicySnapshotClaims:
        """Verify one envelope and return its validated claims."""
        algorithm, key_id, payload, signature = _extract_envelope(envelope)
        _require_envelope_shape(algorithm, key_id, payload, signature)
        key = self._resolve_key(cast(str, key_id))
        # Authenticate the raw bytes before parsing them into claims; the
        # canonical/schema checks below then only run on signed payloads.
        _verify_signature(key, payload, signature)
        claims = _verify_claims_payload(payload)
        _require_claim_scope(claims, expected_org_id, expected_agent_id)
        _verify_claim_digest(claims)
        self._require_min_epoch(claims)
        self._verify_freshness(claims, now)
        return claims

    def _resolve_key(self, key_id: str) -> rsa.RSAPublicKey:
        if key_id in self._revoked:
            raise fail_policy_snapshot(REASON_KEY_REVOKED)
        key = self._keys.get(key_id)
        if key is None:
            raise fail_policy_snapshot(REASON_KEY_UNKNOWN)
        return key

    def _require_min_epoch(self, claims: PolicySnapshotClaims) -> None:
        if claims.epoch < self._min_epoch:
            raise fail_policy_snapshot(REASON_EPOCH_BELOW_MIN)

    def _verify_freshness(
        self,
        claims: PolicySnapshotClaims,
        now: float | None,
    ) -> None:
        current = self._now_seconds(now)
        if claims.issued_at > current + self._clock_skew:
            raise fail_policy_snapshot(REASON_EXPIRED)
        if current - claims.issued_at > self._max_age + self._clock_skew:
            raise fail_policy_snapshot(REASON_EXPIRED)
        if current > claims.expires_at + self._clock_skew:
            raise fail_policy_snapshot(REASON_EXPIRED)

    def _now_seconds(self, now: float | None) -> float:
        raw = self._clock() if now is None else now
        if isinstance(raw, datetime):
            return raw.timestamp()
        _require_number_not_bool(raw, "policy snapshot clock must return seconds")
        value = float(cast(float, raw))
        if not math.isfinite(value):
            raise ValueError("policy snapshot clock must be finite")
        return value


__all__ = [
    "ALGORITHM_RS256",
    "CLOCK_SKEW_SECONDS",
    "CONTRACT_VERSION",
    "MAX_KEY_ID_BYTES",
    "MAX_PAYLOAD_BYTES",
    "READ_MAX_AGE_SECONDS",
    "PolicySnapshotClaims",
    "PolicySnapshotError",
    "PolicySnapshotVerifier",
    "PolicySnapshotVerifierConfig",
]
