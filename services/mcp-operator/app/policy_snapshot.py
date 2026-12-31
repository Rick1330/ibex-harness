"""Python verifier for AuthService-issued ``policy-snapshot.v1`` envelopes.

Mirrors the Go reference in ``packages/policysnapshot`` (contract version,
authority, RS256 / PKCS#1 v1.5, RFC 8785 JCS claim digest, org/agent/subject
binding, epoch floor, 60 s read-class freshness with 5 s clock skew, revoked and
unknown key rejection). Every failure is typed and fail-closed; error messages
never carry claim values, key material, or the caller's bearer token.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from authclient.codec import MAX_KEY_ID_BYTES
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.policy_jcs import (
    MAX_PAYLOAD_BYTES,
    MAX_SAFE_INTEGER,
    CanonicalizationError,
)
from app.policy_jcs import (
    canonicalize_json as _canonicalize_json,
)
from app.policy_keys import (
    PolicyKeySet,
    parse_policy_key_set_json,
    parse_public_key_pem,
)

CONTRACT_VERSION = "policy-snapshot.v1"
AUTHORITY_AUTH_SERVICE = "AuthService"
ALGORITHM_RS256 = "RS256"
CLASS_READ_MAX_AGE_SECONDS = 60
CLOCK_SKEW_SECONDS = 5
MAX_SIGNATURE_BYTES = 1024
# 9999-12-31T23:59:59Z; larger timestamps make datetime.fromtimestamp overflow.
_MAX_UNIX_SECONDS = 253_402_300_799
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_CLAIM_KEYS = frozenset(
    {
        "contract_version",
        "authority",
        "org_id",
        "subject_id",
        "agent_id",
        "snapshot_id",
        "epoch",
        "permissions",
        "issued_at",
        "expires_at",
        "digest",
    }
)
_TEXT_CLAIM_FIELDS = (
    "contract_version",
    "authority",
    "org_id",
    "subject_id",
    "agent_id",
    "snapshot_id",
    "digest",
)
_NUMERIC_CLAIM_FIELDS = ("epoch", "permissions", "issued_at", "expires_at")
_REQUIRED_TEXT_FIELDS = ("org_id", "subject_id", "snapshot_id")


class PolicySnapshotVerificationError(Exception):
    """Base verification failure; every subclass means deny, never allow."""

    code = "snapshot_invalid"
    reason = "policy snapshot invalid"

    def __init__(self, message: str | None = None) -> None:
        self.reason = message or type(self).reason
        super().__init__(self.reason)


class PolicySnapshotMalformedError(PolicySnapshotVerificationError):
    code = "snapshot_malformed"
    reason = "policy snapshot malformed"


class PolicySnapshotSignatureError(PolicySnapshotVerificationError):
    code = "snapshot_signature_invalid"
    reason = "policy snapshot signature invalid"


class PolicySnapshotKeyUnknownError(PolicySnapshotVerificationError):
    code = "snapshot_key_unknown"
    reason = "policy snapshot key unknown"


class PolicySnapshotKeyRevokedError(PolicySnapshotVerificationError):
    code = "snapshot_key_revoked"
    reason = "policy snapshot key revoked"


class PolicySnapshotExpiredError(PolicySnapshotVerificationError):
    code = "snapshot_expired"
    reason = "policy snapshot expired or stale"


class PolicySnapshotOrgMismatchError(PolicySnapshotVerificationError):
    code = "snapshot_org_mismatch"
    reason = "policy snapshot org mismatch"


class PolicySnapshotAgentMismatchError(PolicySnapshotVerificationError):
    code = "snapshot_agent_mismatch"
    reason = "policy snapshot agent mismatch"


class PolicySnapshotSubjectMismatchError(PolicySnapshotVerificationError):
    code = "snapshot_subject_mismatch"
    reason = "policy snapshot subject mismatch"


def canonicalize_json(value: Any) -> bytes:
    """Canonicalize a claim value, mapping any failure to a malformed snapshot."""
    try:
        return _canonicalize_json(value)
    except CanonicalizationError as exc:
        raise PolicySnapshotMalformedError() from exc


@dataclass(frozen=True, slots=True)
class PolicySnapshotEnvelope:
    algorithm: str
    key_id: str
    payload: bytes
    signature: bytes


@dataclass(frozen=True, slots=True)
class PolicySnapshotClaims:
    contract_version: str
    authority: str
    org_id: str
    subject_id: str
    agent_id: str
    snapshot_id: str
    epoch: int
    permissions: int
    issued_at: int
    expires_at: int
    digest: str

    def as_mapping(self, *, include_digest: bool = True) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "authority": self.authority,
            "org_id": self.org_id,
            "subject_id": self.subject_id,
            "agent_id": self.agent_id,
            "snapshot_id": self.snapshot_id,
            "epoch": self.epoch,
            "permissions": self.permissions,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "digest": self.digest if include_digest else "",
        }

    def expected_digest(self) -> str:
        payload = canonicalize_json(self.as_mapping(include_digest=False))
        return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class PolicySnapshotVerifierConfig:
    keys: PolicyKeySet
    min_epoch: int = 0
    revoked_key_ids: Sequence[str] | str | None = ()
    clock: Callable[[], datetime] | None = None


class PolicySnapshotVerifier:
    """Fail-closed verifier for ``policy-snapshot.v1`` envelopes."""

    def __init__(self, config: PolicySnapshotVerifierConfig) -> None:
        self._keys = _checked_keys(config.keys)
        self._min_epoch = _checked_min_epoch(config.min_epoch)
        self._revoked = _normalize_revoked(config.revoked_key_ids)
        self._clock = _checked_clock(config.clock)

    def verify(
        self,
        envelope: object,
        *,
        expected_org_id: str,
        expected_agent_id: str,
        expected_subject_id: str,
    ) -> PolicySnapshotClaims:
        """Verify bindings, signature, digest, epoch, and 60 s read freshness."""
        if envelope is None:
            raise PolicySnapshotMalformedError()
        algorithm = _envelope_field(envelope, "algorithm")
        key_id = _envelope_field(envelope, "key_id")
        payload = _envelope_bytes(_envelope_field(envelope, "payload"), MAX_PAYLOAD_BYTES)
        signature = _envelope_bytes(_envelope_field(envelope, "signature"), MAX_SIGNATURE_BYTES)
        key = self._verify_envelope_structure(algorithm, key_id, payload, signature)
        claims = _verify_claims_payload(payload)
        _verify_signature(key, payload, signature)
        self._verify_authority_and_time(
            claims, expected_org_id, expected_agent_id, expected_subject_id
        )
        return claims

    @property
    def key_count(self) -> int:
        return len(self._keys.key_ids)

    @property
    def min_epoch(self) -> int:
        return self._min_epoch

    def _verify_envelope_structure(
        self,
        algorithm: object,
        key_id: object,
        payload: bytes,
        signature: bytes,
    ) -> rsa.RSAPublicKey:
        if not _valid_envelope_header(algorithm, key_id, payload, signature):
            raise PolicySnapshotMalformedError()
        return self._resolve_key(cast(str, key_id))

    def _resolve_key(self, key_id: str) -> rsa.RSAPublicKey:
        if key_id in self._revoked:
            raise PolicySnapshotKeyRevokedError()
        key = self._keys.lookup(key_id)
        if key is None:
            raise PolicySnapshotKeyUnknownError()
        return key

    def _verify_authority_and_time(
        self,
        claims: PolicySnapshotClaims,
        expected_org_id: str,
        expected_agent_id: str,
        expected_subject_id: str,
    ) -> None:
        _verify_bindings(claims, expected_org_id, expected_agent_id, expected_subject_id)
        _verify_claim_digest(claims)
        self._verify_epoch(claims)
        self._verify_freshness(claims)

    def _verify_epoch(self, claims: PolicySnapshotClaims) -> None:
        if claims.epoch < self._min_epoch:
            raise PolicySnapshotExpiredError()

    def _verify_freshness(self, claims: PolicySnapshotClaims) -> None:
        issued, expires = _claim_datetimes(claims)
        if not _within_freshness(issued, expires, _checked_clock_now(self._clock)):
            raise PolicySnapshotExpiredError()


def _checked_keys(keys: PolicyKeySet) -> PolicyKeySet:
    if not isinstance(keys, PolicyKeySet):
        raise TypeError("policy snapshot keys are required")
    return keys


def _checked_min_epoch(min_epoch: object) -> int:
    if isinstance(min_epoch, bool) or not isinstance(min_epoch, int):
        raise TypeError("policy snapshot min_epoch must be an integer")
    if min_epoch < 0:
        raise ValueError("policy snapshot min_epoch must be >= 0")
    if min_epoch > MAX_SAFE_INTEGER:
        raise ValueError("policy snapshot min_epoch is out of range")
    return min_epoch


def _normalize_revoked(raw_ids: object) -> frozenset[str]:
    if raw_ids is None:
        return frozenset()
    if isinstance(raw_ids, str):
        entries: Sequence[object] = (raw_ids,)
    elif isinstance(raw_ids, Sequence) and not isinstance(raw_ids, (bytes, bytearray)):
        entries = raw_ids
    else:
        raise TypeError("revoked policy key ids must be a sequence of key ids")
    return frozenset(_checked_revoked_key_id(raw_id) for raw_id in entries)


def _checked_revoked_key_id(raw_id: object) -> str:
    if not isinstance(raw_id, str):
        raise TypeError("revoked policy key id must be text")
    return _normalize_revoked_key_id(raw_id.strip())


def _normalize_revoked_key_id(key_id: str) -> str:
    if not key_id:
        raise ValueError("revoked policy key id must not be empty")
    _require_encodable_revoked_key_id(key_id)
    return key_id


def _require_encodable_revoked_key_id(key_id: str) -> None:
    try:
        encoded = key_id.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("revoked policy key id is not valid text") from exc
    if len(encoded) > MAX_KEY_ID_BYTES:
        raise ValueError("revoked policy key id exceeds decoder limit")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _checked_clock(clock: Callable[[], datetime] | None) -> Callable[[], datetime]:
    if clock is None:
        return _utc_now
    if not callable(clock):
        raise TypeError("policy snapshot clock must be callable")
    return clock


def _checked_clock_now(clock: Callable[[], datetime]) -> datetime:
    value = clock()
    if not isinstance(value, datetime):
        raise ValueError("policy snapshot clock must return a datetime")  # noqa: TRY004
    return _as_utc(value)


def _envelope_field(envelope: object, name: str) -> object:
    if isinstance(envelope, Mapping):
        return envelope.get(name)
    return getattr(envelope, name, None)


def _envelope_bytes(value: object, limit: int) -> bytes:
    if type(value) is bytes:
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return _normalized_buffer_bytes(value, limit)
    raise PolicySnapshotMalformedError()


def _normalized_buffer_bytes(value: object, limit: int) -> bytes:
    try:
        view = memoryview(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, BufferError) as exc:
        raise PolicySnapshotMalformedError() from exc
    try:
        if view.nbytes > limit:
            raise PolicySnapshotMalformedError()
        return view.tobytes()
    except (TypeError, ValueError, BufferError) as exc:
        raise PolicySnapshotMalformedError() from exc
    finally:
        view.release()


def _valid_envelope_header(
    algorithm: object, key_id: object, payload: bytes, signature: bytes
) -> bool:
    if algorithm != ALGORITHM_RS256:
        return False
    if not _valid_key_id(key_id):
        return False
    if not _valid_length(payload, MAX_PAYLOAD_BYTES):
        return False
    return _valid_length(signature, MAX_SIGNATURE_BYTES)


def _valid_key_id(key_id: object) -> bool:
    if not isinstance(key_id, str) or key_id == "":
        return False
    try:
        return len(key_id.encode("utf-8")) <= MAX_KEY_ID_BYTES
    except UnicodeEncodeError:
        return False


def _valid_length(value: bytes, limit: int) -> bool:
    return 0 < len(value) <= limit


def _verify_bindings(
    claims: PolicySnapshotClaims,
    expected_org_id: str,
    expected_agent_id: str,
    expected_subject_id: str,
) -> None:
    _require_binding(
        claims.org_id,
        expected_org_id,
        PolicySnapshotOrgMismatchError,
        require_expected=True,
    )
    _require_binding(
        claims.agent_id,
        expected_agent_id,
        PolicySnapshotAgentMismatchError,
        require_expected=False,
    )
    _require_binding(
        claims.subject_id,
        expected_subject_id,
        PolicySnapshotSubjectMismatchError,
        require_expected=True,
    )


def _require_binding(
    actual: str,
    expected: str,
    error_type: type[PolicySnapshotVerificationError],
    *,
    require_expected: bool,
) -> None:
    if require_expected:
        _require_non_empty_equal(actual, expected, error_type)
        return
    if actual != expected:
        raise error_type()


def _require_non_empty_equal(
    actual: str, expected: str, error_type: type[PolicySnapshotVerificationError]
) -> None:
    if not expected:
        raise error_type()
    if actual != expected:
        raise error_type()


def _verify_claim_digest(claims: PolicySnapshotClaims) -> None:
    if not hmac.compare_digest(claims.digest, claims.expected_digest()):
        raise PolicySnapshotSignatureError()


def _claim_datetimes(claims: PolicySnapshotClaims) -> tuple[datetime, datetime]:
    try:
        return (
            datetime.fromtimestamp(claims.issued_at, tz=UTC),
            datetime.fromtimestamp(claims.expires_at, tz=UTC),
        )
    except (OverflowError, OSError, ValueError) as exc:
        raise PolicySnapshotExpiredError() from exc


def _within_freshness(issued: datetime, expires: datetime, now: datetime) -> bool:
    skew = timedelta(seconds=CLOCK_SKEW_SECONDS)
    max_age = timedelta(seconds=CLASS_READ_MAX_AGE_SECONDS)
    return (
        issued <= now + skew
        and now - issued <= max_age + skew
        and now <= expires + skew
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _verify_claims_payload(payload: bytes) -> PolicySnapshotClaims:
    parsed = _parse_claim_json(payload)
    if not isinstance(parsed, dict):
        raise PolicySnapshotMalformedError()
    if canonicalize_json(parsed) != payload:
        raise PolicySnapshotMalformedError()
    return _claims_from_mapping(parsed)


def _parse_claim_json(payload: bytes) -> Any:
    try:
        text = payload.decode("utf-8")
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise PolicySnapshotMalformedError() from exc


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PolicySnapshotMalformedError()
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> Any:
    raise PolicySnapshotMalformedError()


def _claims_from_mapping(mapping: Mapping[str, Any]) -> PolicySnapshotClaims:
    if set(mapping) != _CLAIM_KEYS:
        raise PolicySnapshotMalformedError()
    texts = _text_claim_fields(mapping)
    numbers = _numeric_claim_fields(mapping)
    _validate_claim_identity(texts)
    _validate_claim_numbers(numbers)
    return PolicySnapshotClaims(
        contract_version=texts["contract_version"],
        authority=texts["authority"],
        org_id=texts["org_id"],
        subject_id=texts["subject_id"],
        agent_id=texts["agent_id"],
        snapshot_id=texts["snapshot_id"],
        epoch=numbers["epoch"],
        permissions=numbers["permissions"],
        issued_at=numbers["issued_at"],
        expires_at=numbers["expires_at"],
        digest=texts["digest"],
    )


def _text_claim_fields(mapping: Mapping[str, Any]) -> dict[str, str]:
    values: dict[str, str] = {}
    for field in _TEXT_CLAIM_FIELDS:
        value = mapping[field]
        if not isinstance(value, str):
            raise PolicySnapshotMalformedError()
        values[field] = value
    return values


def _numeric_claim_fields(mapping: Mapping[str, Any]) -> dict[str, int]:
    values: dict[str, int] = {}
    for field in _NUMERIC_CLAIM_FIELDS:
        value = mapping[field]
        if not _is_claim_integer(value):
            raise PolicySnapshotMalformedError()
        values[field] = value
    return values


def _is_claim_integer(value: Any) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and abs(value) <= MAX_SAFE_INTEGER
    )


def _validate_claim_identity(texts: Mapping[str, str]) -> None:
    if texts["contract_version"] != CONTRACT_VERSION:
        raise PolicySnapshotMalformedError()
    if texts["authority"] != AUTHORITY_AUTH_SERVICE:
        raise PolicySnapshotMalformedError()
    _validate_required_text_fields(texts)


def _validate_required_text_fields(texts: Mapping[str, str]) -> None:
    for field in _REQUIRED_TEXT_FIELDS:
        if not texts[field].strip():
            raise PolicySnapshotMalformedError()
    if not _DIGEST_PATTERN.fullmatch(texts["digest"]):
        raise PolicySnapshotMalformedError()


def _validate_claim_numbers(numbers: Mapping[str, int]) -> None:
    if numbers["epoch"] < 1 or numbers["permissions"] < 0:
        raise PolicySnapshotMalformedError()
    if not _valid_validity_window(numbers):
        raise PolicySnapshotMalformedError()


def _valid_validity_window(numbers: Mapping[str, int]) -> bool:
    issued = numbers["issued_at"]
    expires = numbers["expires_at"]
    return 1 <= issued < expires <= _MAX_UNIX_SECONDS


def _verify_signature(key: rsa.RSAPublicKey, payload: bytes, signature: bytes) -> None:
    try:
        # NOSONAR python:S5542 - RS256 requires PKCS#1 v1.5 signature padding.
        key.verify(signature, payload, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError) as exc:
        raise PolicySnapshotSignatureError() from exc


def build_policy_snapshot_verifier(
    keys_json: str,
    *,
    revoked_key_ids: Sequence[str] | str | None = (),
    min_epoch: int = 0,
    clock: Callable[[], datetime] | None = None,
) -> PolicySnapshotVerifier:
    """Build a verifier from configuration, raising ``ValueError`` on bad input."""
    try:
        keys = parse_policy_key_set_json(keys_json)
        return PolicySnapshotVerifier(
            PolicySnapshotVerifierConfig(
                keys=keys,
                min_epoch=min_epoch,
                revoked_key_ids=revoked_key_ids,
                clock=clock,
            )
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"policy snapshot verifier configuration: {exc}") from exc


__all__ = [
    "ALGORITHM_RS256",
    "AUTHORITY_AUTH_SERVICE",
    "CLASS_READ_MAX_AGE_SECONDS",
    "CLOCK_SKEW_SECONDS",
    "CONTRACT_VERSION",
    "MAX_PAYLOAD_BYTES",
    "PolicyKeySet",
    "PolicySnapshotAgentMismatchError",
    "PolicySnapshotClaims",
    "PolicySnapshotEnvelope",
    "PolicySnapshotExpiredError",
    "PolicySnapshotKeyRevokedError",
    "PolicySnapshotKeyUnknownError",
    "PolicySnapshotMalformedError",
    "PolicySnapshotOrgMismatchError",
    "PolicySnapshotSignatureError",
    "PolicySnapshotSubjectMismatchError",
    "PolicySnapshotVerificationError",
    "PolicySnapshotVerifier",
    "PolicySnapshotVerifierConfig",
    "build_policy_snapshot_verifier",
    "canonicalize_json",
    "parse_policy_key_set_json",
    "parse_public_key_pem",
]
