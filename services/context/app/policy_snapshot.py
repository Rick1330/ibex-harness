"""AuthService-issued ``policy-snapshot.v1`` verification (context assembly).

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

import hashlib
import hmac
import json
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Final
from uuid import UUID

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.config import ContextSettings, validate_environment

CONTRACT_VERSION: Final[str] = "policy-snapshot.v1"
AUTHORITY_AUTH_SERVICE: Final[str] = "AuthService"
ALGORITHM_RS256: Final[str] = "RS256"
MAX_PAYLOAD_BYTES: Final[int] = 16 * 1024
READ_MAX_AGE_SECONDS: Final[float] = 60.0
CLOCK_SKEW_SECONDS: Final[float] = 5.0
MIN_RSA_KEY_BITS: Final[int] = 2048
_MAX_JSON_NUMBER_CHARS: Final[int] = 32
_INT64_MIN: Final[int] = -(1 << 63)
_INT64_MAX: Final[int] = (1 << 63) - 1
_HEX_LOWER: Final[frozenset[str]] = frozenset("0123456789abcdef")

REASON_MISSING: Final[str] = "missing"
REASON_MALFORMED: Final[str] = "malformed"
REASON_SIGNATURE_INVALID: Final[str] = "signature_invalid"
REASON_KEY_UNKNOWN: Final[str] = "key_unknown"
REASON_KEY_REVOKED: Final[str] = "key_revoked"
REASON_EXPIRED: Final[str] = "expired"
REASON_ORG_MISMATCH: Final[str] = "org_mismatch"
REASON_AGENT_MISMATCH: Final[str] = "agent_mismatch"
REASON_EPOCH_BELOW_MIN: Final[str] = "epoch_below_min"

_REASON_MESSAGES: Final[dict[str, str]] = {
    REASON_MISSING: "policy snapshot is missing",
    REASON_MALFORMED: "policy snapshot is malformed",
    REASON_SIGNATURE_INVALID: "policy snapshot signature is invalid",
    REASON_KEY_UNKNOWN: "policy snapshot signing key is unknown",
    REASON_KEY_REVOKED: "policy snapshot signing key is revoked",
    REASON_EXPIRED: "policy snapshot is expired or stale",
    REASON_ORG_MISMATCH: "policy snapshot org does not match",
    REASON_AGENT_MISMATCH: "policy snapshot agent does not match",
    REASON_EPOCH_BELOW_MIN: "policy snapshot epoch is below the accepted minimum",
}

_CLAIM_KEYS: Final[frozenset[str]] = frozenset(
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

ENV_PUBLIC_KEYS: Final[str] = "IBEX_CONTEXT_POLICY_PUBLIC_KEYS"
ENV_PUBLIC_KEYS_FILE: Final[str] = "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE"
ENV_REVOKED_KEY_IDS: Final[str] = "IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS"
ENV_MIN_EPOCH: Final[str] = "IBEX_CONTEXT_POLICY_MIN_EPOCH"


class PolicySnapshotError(Exception):
    """Typed policy-snapshot verification rejection with a bounded reason."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        if reason not in _REASON_MESSAGES:
            raise ValueError("unsupported policy snapshot reason")
        self.reason = reason
        super().__init__(message or _REASON_MESSAGES[reason])


@dataclass(frozen=True, slots=True)
class PolicySnapshotClaims:
    """Validated immutable claims attested by AuthService."""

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


# --------------------------------------------------------------------------- #
# Strict JCS-compatible canonicalization
# --------------------------------------------------------------------------- #


def _reject_constant(_text: str) -> object:
    raise ValueError("non-finite JSON number")


def _parse_json_int(text: str) -> int:
    if len(text) > _MAX_JSON_NUMBER_CHARS:
        raise ValueError("JSON integer is too long")
    try:
        return int(text)
    except ValueError as exc:  # pragma: no cover - json already validated digits
        raise ValueError("invalid JSON integer") from exc


def _parse_json_float(text: str) -> int:
    # Bound the token and the decimal magnitude before any integer conversion:
    # ``int(Decimal("1e999999999"))`` would allocate a gigantic integer and
    # stall the event loop before the signature is even checked.
    if len(text) > _MAX_JSON_NUMBER_CHARS:
        raise ValueError("JSON number is too long")
    try:
        parsed = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("invalid JSON number") from exc
    if not parsed.is_finite():
        raise ValueError("non-finite JSON number")
    if parsed != parsed.to_integral_value():
        raise ValueError("non-integer JSON number")
    if parsed.adjusted() > 18:
        raise ValueError("JSON number is out of int64 range")
    if parsed < _INT64_MIN or parsed > _INT64_MAX:
        raise ValueError("JSON number is out of int64 range")
    return int(parsed)


def _object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON object key")
        out[key] = value
    return out


def _loads_strict(raw: bytes) -> object:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("JSON is not valid UTF-8") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_int=_parse_json_int,
            parse_float=_parse_json_float,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, TypeError, RecursionError, ValueError) as exc:
        raise ValueError("invalid JSON") from exc


def _encode_string(value: str) -> bytes:
    parts: list[str] = ['"']
    for char in value:
        code = ord(char)
        if char == '"':
            parts.append('\\"')
        elif char == "\\":
            parts.append("\\\\")
        elif code < 0x20:
            parts.append(_CONTROL_ESCAPES.get(char, f"\\u{code:04x}"))
        elif 0xD800 <= code <= 0xDFFF:
            raise ValueError("lone surrogate is not valid JSON text")
        else:
            parts.append(char)
    parts.append('"')
    try:
        return "".join(parts).encode("utf-8")
    except UnicodeEncodeError as exc:  # pragma: no cover - surrogates rejected above
        raise ValueError("string is not valid UTF-8") from exc


_CONTROL_ESCAPES: Final[dict[str, str]] = {
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _encode_float(value: float) -> bytes:
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    if not value.is_integer():
        raise ValueError("non-integer JSON number")
    return str(int(value)).encode("ascii")


def _encode_value(value: object) -> bytes:
    if value is None:
        return b"null"
    if value is True:
        return b"true"
    if value is False:
        return b"false"
    if isinstance(value, float):
        return _encode_float(value)
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, str):
        return _encode_string(value)
    if isinstance(value, list):
        return b"[" + b",".join(_encode_value(item) for item in value) + b"]"
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        try:
            items = sorted(
                value.items(),
                key=lambda item: item[0].encode("utf-16-be"),
            )
        except UnicodeEncodeError as exc:
            raise ValueError("JSON object key is not valid Unicode") from exc
        encoded = (
            _encode_string(key) + b":" + _encode_value(item) for key, item in items
        )
        return b"{" + b",".join(encoded) + b"}"
    raise ValueError("value is not a JSON type")


def canonicalize(value: object) -> bytes:
    """Return RFC 8785 / JCS-compatible canonical UTF-8 JSON bytes.

    ``bytes``/``bytearray`` inputs are parsed as strict JSON (duplicate object
    keys, non-finite numbers, and non-integer floats are rejected). Python
    values are encoded directly; non-JSON types are rejected.
    """
    if isinstance(value, (bytes, bytearray)):
        value = _loads_strict(bytes(value))
    try:
        return _encode_value(value)
    except (ValueError, UnicodeEncodeError, RecursionError) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("value is not canonical JSON") from exc


# --------------------------------------------------------------------------- #
# Claims schema + digest
# --------------------------------------------------------------------------- #


def _fail(reason: str) -> PolicySnapshotError:
    return PolicySnapshotError(reason)


def _require_claim_int(raw: Mapping[str, object], name: str) -> int:
    value = raw.get(name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(REASON_MALFORMED)
    if value < -(1 << 63) or value > _INT64_MAX:
        raise _fail(REASON_MALFORMED)
    return value


def _require_claim_text(
    raw: Mapping[str, object],
    name: str,
    *,
    max_chars: int,
    canonical_uuid: bool = False,
) -> str:
    value = raw.get(name)
    if not isinstance(value, str):
        raise _fail(REASON_MALFORMED)
    if not value.strip() or len(value) > max_chars:
        raise _fail(REASON_MALFORMED)
    if canonical_uuid and not _is_canonical_lower_uuid(value):
        raise _fail(REASON_MALFORMED)
    return value


def _is_canonical_lower_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (TypeError, ValueError):
        return False


def _require_claim_digest(raw: Mapping[str, object]) -> str:
    value = raw.get("digest")
    if not isinstance(value, str) or len(value) != 64:
        raise _fail(REASON_MALFORMED)
    if any(char not in _HEX_LOWER for char in value):
        raise _fail(REASON_MALFORMED)
    return value


def _claims_from_raw(raw: Mapping[str, object]) -> PolicySnapshotClaims:
    contract_version = _require_claim_text(
        raw, "contract_version", max_chars=len(CONTRACT_VERSION)
    )
    if contract_version != CONTRACT_VERSION:
        raise _fail(REASON_MALFORMED)
    authority = _require_claim_text(raw, "authority", max_chars=64)
    if authority != AUTHORITY_AUTH_SERVICE:
        raise _fail(REASON_MALFORMED)
    org_id = _require_claim_text(raw, "org_id", max_chars=36, canonical_uuid=True)
    subject_id = _require_claim_text(raw, "subject_id", max_chars=256)
    agent_id = _require_claim_text(raw, "agent_id", max_chars=36, canonical_uuid=True)
    snapshot_id = _require_claim_text(raw, "snapshot_id", max_chars=128)
    epoch = _require_claim_int(raw, "epoch")
    permissions = _require_claim_int(raw, "permissions")
    issued_at = _require_claim_int(raw, "issued_at")
    expires_at = _require_claim_int(raw, "expires_at")
    digest = _require_claim_digest(raw)
    if epoch < 1 or permissions < 0:
        raise _fail(REASON_MALFORMED)
    if issued_at <= 0 or expires_at <= issued_at:
        raise _fail(REASON_MALFORMED)
    return PolicySnapshotClaims(
        contract_version=contract_version,
        authority=authority,
        org_id=org_id,
        subject_id=subject_id,
        agent_id=agent_id,
        snapshot_id=snapshot_id,
        epoch=epoch,
        permissions=permissions,
        issued_at=issued_at,
        expires_at=expires_at,
        digest=digest,
    )


def _claims_payload(claims: PolicySnapshotClaims) -> bytes:
    return canonicalize(
        {
            "contract_version": claims.contract_version,
            "authority": claims.authority,
            "org_id": claims.org_id,
            "subject_id": claims.subject_id,
            "agent_id": claims.agent_id,
            "snapshot_id": claims.snapshot_id,
            "epoch": claims.epoch,
            "permissions": claims.permissions,
            "issued_at": claims.issued_at,
            "expires_at": claims.expires_at,
            "digest": "",
        }
    )


def _verify_claims_payload(payload: bytes) -> PolicySnapshotClaims:
    try:
        decoded = _loads_strict(payload)
        canonical = _encode_value(decoded)
    except (ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise _fail(REASON_MALFORMED) from exc
    if canonical != payload:
        raise _fail(REASON_MALFORMED)
    if not isinstance(decoded, dict) or set(decoded.keys()) != _CLAIM_KEYS:
        raise _fail(REASON_MALFORMED)
    return _claims_from_raw(decoded)


def _verify_claim_digest(claims: PolicySnapshotClaims) -> None:
    try:
        expected = hashlib.sha256(_claims_payload(claims)).hexdigest()
    except ValueError as exc:  # pragma: no cover - validated claim fields
        raise _fail(REASON_MALFORMED) from exc
    if not hmac.compare_digest(claims.digest, expected):
        raise _fail(REASON_SIGNATURE_INVALID)


# --------------------------------------------------------------------------- #
# Key-set parsing / normalization
# --------------------------------------------------------------------------- #


def parse_public_key_pem(pem_data: object) -> rsa.RSAPublicKey:
    """Parse one RSA public key (PKIX) or RSA X.509 certificate PEM."""
    if isinstance(pem_data, str):
        data = pem_data.encode("utf-8")
    elif isinstance(pem_data, (bytes, bytearray)):
        data = bytes(pem_data)
    else:
        raise ValueError("invalid policy public key PEM")  # noqa: TRY004
    if not data.strip():
        raise ValueError("invalid policy public key PEM")
    key: object
    try:
        key = serialization.load_pem_public_key(data)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        key = _public_key_from_certificate(data)
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("policy public key must be RSA")  # noqa: TRY004
    if key.key_size < MIN_RSA_KEY_BITS:
        raise ValueError("policy public key is too weak")
    return key


def _public_key_from_certificate(data: bytes) -> object:
    try:
        cert = x509.load_pem_x509_certificate(data)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise ValueError("invalid policy public key PEM") from None
    return cert.public_key()


def parse_key_set_json(raw: object) -> dict[str, rsa.RSAPublicKey]:
    """Parse a JSON object of key_id -> PEM-encoded RSA public key."""
    if not isinstance(raw, str):
        raise ValueError("policy key set must be a JSON object string")  # noqa: TRY004
    if not raw.strip():
        raise ValueError("policy key set is empty")
    try:
        decoded = _loads_strict(raw.encode("utf-8"))
    except (ValueError, UnicodeEncodeError):
        raise ValueError("policy key set is not valid JSON") from None
    if not isinstance(decoded, dict) or not decoded:
        raise ValueError("policy key set must be a non-empty JSON object")
    keys: dict[str, rsa.RSAPublicKey] = {}
    for key_id_raw, pem_data in decoded.items():
        if not isinstance(pem_data, str):
            raise ValueError("policy key set values must be PEM strings")  # noqa: TRY004
        key_id = _normalize_key_id(key_id_raw)
        if key_id in keys:
            raise ValueError("duplicate policy signing key id")
        try:
            keys[key_id] = parse_public_key_pem(pem_data)
        except ValueError:
            raise ValueError("invalid policy public key") from None
    return keys


def _normalize_key_id(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("policy signing key id must be a string")  # noqa: TRY004
    key_id = raw.strip()
    if not key_id:
        raise ValueError("policy signing key id must not be blank")
    return key_id


def _normalize_keys(keys: object) -> dict[str, rsa.RSAPublicKey]:
    if not isinstance(keys, Mapping) or not keys:
        raise ValueError("policy signing key set must not be empty")
    out: dict[str, rsa.RSAPublicKey] = {}
    for raw_id, raw_key in keys.items():
        key_id = _normalize_key_id(raw_id)
        if key_id in out:
            raise ValueError("duplicate policy signing key id")
        if isinstance(raw_key, (str, bytes, bytearray)):
            try:
                key = parse_public_key_pem(raw_key)
            except ValueError:
                raise ValueError("invalid policy public key") from None
        elif isinstance(raw_key, rsa.RSAPublicKey):
            key = raw_key
        else:
            raise ValueError("policy signing key must be an RSA public key")  # noqa: TRY004
        if key.key_size < MIN_RSA_KEY_BITS:
            raise ValueError("policy public key is too weak")
        out[key_id] = key
    return out


def _normalize_revoked(raw: object) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        entries: Iterable[object] = [raw]
    elif isinstance(raw, Iterable):
        entries = raw
    else:
        raise ValueError("revoked key ids must be a sequence")  # noqa: TRY004
    revoked: set[str] = set()
    for entry in entries:
        if not isinstance(entry, str):
            raise ValueError("revoked key id must be a string")  # noqa: TRY004
        key_id = entry.strip()
        if not key_id:
            raise ValueError("revoked key id must not be blank")
        revoked.add(key_id)
    return frozenset(revoked)


def parse_revoked_csv(raw: str) -> list[str]:
    """Parse comma-separated revoked key ids (trim, drop empty, dedupe)."""
    if not isinstance(raw, str):
        raise ValueError(f"{ENV_REVOKED_KEY_IDS} must be a string")  # noqa: TRY004
    out: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        key_id = part.strip()
        if not key_id or key_id in seen:
            continue
        seen.add(key_id)
        out.append(key_id)
    return out


# --------------------------------------------------------------------------- #
# Verifier
# --------------------------------------------------------------------------- #


class PolicySnapshotVerifier:
    """Verify AuthService-issued RS256 policy-snapshot envelopes."""

    def __init__(
        self,
        keys: object,
        *,
        min_epoch: object = 0,
        revoked_key_ids: object = (),
        clock: Callable[[], object] | None = None,
        max_age_seconds: object = READ_MAX_AGE_SECONDS,
        clock_skew_seconds: object = CLOCK_SKEW_SECONDS,
    ) -> None:
        self._keys = _normalize_keys(keys)
        self._min_epoch = _validate_non_negative_int(
            min_epoch, "policy minimum epoch"
        )
        self._revoked = _normalize_revoked(revoked_key_ids)
        self._max_age = _validate_non_negative_finite(
            max_age_seconds, "policy max age"
        )
        self._clock_skew = _validate_non_negative_finite(
            clock_skew_seconds, "policy clock skew"
        )
        if clock is not None and not callable(clock):
            raise ValueError("policy snapshot clock must be callable")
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
        if envelope is None:
            raise _fail(REASON_MISSING)
        algorithm = _envelope_field(envelope, "algorithm")
        key_id = _envelope_field(envelope, "key_id")
        payload = _envelope_bytes(_envelope_field(envelope, "payload"))
        signature = _envelope_bytes(_envelope_field(envelope, "signature"))
        if algorithm != ALGORITHM_RS256:
            raise _fail(REASON_MALFORMED)
        if not isinstance(key_id, str):
            raise _fail(REASON_MALFORMED)
        if not payload or len(payload) > MAX_PAYLOAD_BYTES:
            raise _fail(REASON_MALFORMED)
        if not signature:
            raise _fail(REASON_MALFORMED)
        if key_id in self._revoked:
            raise _fail(REASON_KEY_REVOKED)
        key = self._keys.get(key_id)
        if key is None:
            raise _fail(REASON_KEY_UNKNOWN)
        # Authenticate the raw bytes before parsing them into claims; the
        # canonical/schema checks below then only run on signed payloads.
        _verify_signature(key, payload, signature)
        claims = _verify_claims_payload(payload)
        if not isinstance(expected_org_id, str) or claims.org_id != expected_org_id:
            raise _fail(REASON_ORG_MISMATCH)
        if (
            not isinstance(expected_agent_id, str)
            or not expected_agent_id
            or claims.agent_id != expected_agent_id
        ):
            raise _fail(REASON_AGENT_MISMATCH)
        _verify_claim_digest(claims)
        if claims.epoch < self._min_epoch:
            raise _fail(REASON_EPOCH_BELOW_MIN)
        self._verify_freshness(claims, now)
        return claims

    def _verify_freshness(
        self,
        claims: PolicySnapshotClaims,
        now: float | None,
    ) -> None:
        current = self._now_seconds(now)
        if claims.issued_at > current + self._clock_skew:
            raise _fail(REASON_EXPIRED)
        if current - claims.issued_at > self._max_age + self._clock_skew:
            raise _fail(REASON_EXPIRED)
        if current > claims.expires_at + self._clock_skew:
            raise _fail(REASON_EXPIRED)

    def _now_seconds(self, now: float | None) -> float:
        raw = self._clock() if now is None else now
        if isinstance(raw, datetime):
            return raw.timestamp()
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError("policy snapshot clock must return seconds")  # noqa: TRY004
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError("policy snapshot clock must be finite")
        return value


def _validate_non_negative_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    if value > _INT64_MAX:
        raise ValueError(f"{label} is out of range")
    return value


def _validate_non_negative_finite(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a non-negative number")  # noqa: TRY004
    parsed = float(value)
    if not math.isfinite(parsed) or parsed < 0:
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
    raise _fail(REASON_MALFORMED)


def _verify_signature(key: rsa.RSAPublicKey, payload: bytes, signature: bytes) -> None:
    # RS256 pins PKCS#1 v1.5 signature padding with SHA-256. The signature is
    # verified over the exact raw payload bytes, never a re-canonicalized copy.
    try:
        key.verify(signature, payload, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError):
        raise _fail(REASON_SIGNATURE_INVALID) from None


# --------------------------------------------------------------------------- #
# Startup configuration
# --------------------------------------------------------------------------- #


def _setting_text(settings: object, attr: str, env_name: str) -> str:
    value = getattr(settings, attr, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{env_name} must be a string")  # noqa: TRY004
    return value


def _parse_configured_keys(
    raw: str,
    env_name: str,
) -> dict[str, rsa.RSAPublicKey]:
    try:
        return parse_key_set_json(raw)
    except (ValueError, TypeError):
        raise ValueError(f"{env_name} is invalid") from None


def _load_configured_keys(settings: object) -> dict[str, rsa.RSAPublicKey] | None:
    inline = _setting_text(settings, "policy_public_keys", ENV_PUBLIC_KEYS)
    file_path = _setting_text(
        settings, "policy_public_keys_file", ENV_PUBLIC_KEYS_FILE
    )
    if inline.strip():
        return _parse_configured_keys(inline, ENV_PUBLIC_KEYS)
    if not file_path.strip():
        return None
    try:
        raw = Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ValueError(f"{ENV_PUBLIC_KEYS_FILE} is unreadable") from None
    if not raw.strip():
        raise ValueError(f"{ENV_PUBLIC_KEYS_FILE} is empty")
    return _parse_configured_keys(raw, ENV_PUBLIC_KEYS_FILE)


def _configured_revoked(settings: object) -> list[str]:
    raw = _setting_text(settings, "policy_revoked_key_ids", ENV_REVOKED_KEY_IDS)
    try:
        return parse_revoked_csv(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{ENV_REVOKED_KEY_IDS} is invalid") from None


def _configured_min_epoch(settings: object) -> int:
    raw = getattr(settings, "policy_min_epoch", 0)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ValueError(f"{ENV_MIN_EPOCH} must be an integer >= 0")
    if raw > _INT64_MAX:
        raise ValueError(f"{ENV_MIN_EPOCH} is out of range")
    return raw


def build_policy_snapshot_verifier(
    settings: ContextSettings,
) -> PolicySnapshotVerifier | None:
    """Build the startup verifier or return ``None`` for unconfigured dev.

    Development without keys or revocation/epoch requirements preserves legacy
    unsigned callers. Staging/production fail closed without keys and require an
    explicit ``policy_min_epoch >= 1``.
    """
    environment = validate_environment(getattr(settings, "environment", None))
    min_epoch = _configured_min_epoch(settings)
    revoked = _configured_revoked(settings)
    keys = _load_configured_keys(settings)
    if keys is None:
        if environment != "development":
            raise ValueError(
                f"{ENV_PUBLIC_KEYS} or {ENV_PUBLIC_KEYS_FILE} is required "
                "outside development"
            )
        if revoked:
            raise ValueError(
                f"{ENV_REVOKED_KEY_IDS} requires {ENV_PUBLIC_KEYS} or "
                f"{ENV_PUBLIC_KEYS_FILE}"
            )
        if min_epoch > 0:
            raise ValueError(
                f"{ENV_MIN_EPOCH} requires {ENV_PUBLIC_KEYS} or "
                f"{ENV_PUBLIC_KEYS_FILE}"
            )
        return None
    if environment != "development" and min_epoch < 1:
        raise ValueError(
            f"{ENV_MIN_EPOCH} must be >= 1 in staging and production"
        )
    try:
        return PolicySnapshotVerifier(
            keys,
            min_epoch=min_epoch,
            revoked_key_ids=revoked,
        )
    except ValueError:
        raise ValueError("policy snapshot verifier configuration is invalid") from None
