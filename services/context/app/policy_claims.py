"""AuthService ``policy-snapshot.v1`` claims schema and digest validation."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast
from uuid import UUID

from app.policy_errors import (
    REASON_MALFORMED,
    REASON_SIGNATURE_INVALID,
    PolicySnapshotError,
    fail_policy_snapshot,
)
from app.policy_jcs import _loads_strict, canonicalize

CONTRACT_VERSION: Final[str] = "policy-snapshot.v1"
AUTHORITY_AUTH_SERVICE: Final[str] = "AuthService"
_INT64_MAX: Final[int] = (1 << 63) - 1
_HEX_LOWER: Final[frozenset[str]] = frozenset("0123456789abcdef")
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


def _is_int_not_bool(value: object) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int)


def _require_claim_int(raw: Mapping[str, object], name: str) -> int:
    value = raw.get(name)
    if not _is_int_not_bool(value):
        raise fail_policy_snapshot(REASON_MALFORMED)
    parsed = cast(int, value)
    if parsed < -(1 << 63):
        raise fail_policy_snapshot(REASON_MALFORMED)
    if parsed > _INT64_MAX:
        raise fail_policy_snapshot(REASON_MALFORMED)
    return parsed


def _is_canonical_lower_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (TypeError, ValueError):
        return False


def _require_canonical_uuid_text(value: str) -> str:
    if _is_canonical_lower_uuid(value):
        return value
    raise fail_policy_snapshot(REASON_MALFORMED)


def _require_text_shape(value: object, max_chars: int) -> str:
    if not isinstance(value, str):
        raise fail_policy_snapshot(REASON_MALFORMED)
    if not value.strip():
        raise fail_policy_snapshot(REASON_MALFORMED)
    if len(value) > max_chars:
        raise fail_policy_snapshot(REASON_MALFORMED)
    return value


def _require_claim_text(
    raw: Mapping[str, object],
    name: str,
    *,
    max_chars: int,
    canonical_uuid: bool = False,
) -> str:
    value = _require_text_shape(raw.get(name), max_chars)
    if not canonical_uuid:
        return value
    return _require_canonical_uuid_text(value)


def _require_claim_digest(raw: Mapping[str, object]) -> str:
    value = raw.get("digest")
    if not isinstance(value, str):
        raise fail_policy_snapshot(REASON_MALFORMED)
    if len(value) != 64:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if any(char not in _HEX_LOWER for char in value):
        raise fail_policy_snapshot(REASON_MALFORMED)
    return value


def _require_claim_bounds(epoch: int, permissions: int) -> None:
    if epoch < 1:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if permissions < 0:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _require_claim_times(issued_at: int, expires_at: int) -> None:
    if issued_at <= 0:
        raise fail_policy_snapshot(REASON_MALFORMED)
    if expires_at <= issued_at:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _claims_from_raw(raw: Mapping[str, object]) -> PolicySnapshotClaims:
    contract_version = _require_claim_text(
        raw, "contract_version", max_chars=len(CONTRACT_VERSION)
    )
    if contract_version != CONTRACT_VERSION:
        raise fail_policy_snapshot(REASON_MALFORMED)
    authority = _require_claim_text(raw, "authority", max_chars=64)
    if authority != AUTHORITY_AUTH_SERVICE:
        raise fail_policy_snapshot(REASON_MALFORMED)
    org_id = _require_claim_text(raw, "org_id", max_chars=36, canonical_uuid=True)
    subject_id = _require_claim_text(raw, "subject_id", max_chars=256)
    agent_id = _require_claim_text(raw, "agent_id", max_chars=36, canonical_uuid=True)
    snapshot_id = _require_claim_text(raw, "snapshot_id", max_chars=128)
    epoch = _require_claim_int(raw, "epoch")
    permissions = _require_claim_int(raw, "permissions")
    issued_at = _require_claim_int(raw, "issued_at")
    expires_at = _require_claim_int(raw, "expires_at")
    digest = _require_claim_digest(raw)
    _require_claim_bounds(epoch, permissions)
    _require_claim_times(issued_at, expires_at)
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


def _decode_claims_payload(payload: bytes) -> object:
    try:
        return _loads_strict(payload)
    except ValueError as exc:
        raise fail_policy_snapshot(REASON_MALFORMED) from exc


def _require_canonical_payload(decoded: object, payload: bytes) -> None:
    try:
        canonical = canonicalize(decoded)
    except ValueError as exc:
        raise fail_policy_snapshot(REASON_MALFORMED) from exc
    if canonical != payload:
        raise fail_policy_snapshot(REASON_MALFORMED)


def _require_claim_keys(decoded: object) -> dict[str, object]:
    if not isinstance(decoded, dict):
        raise fail_policy_snapshot(REASON_MALFORMED)
    if set(decoded.keys()) != _CLAIM_KEYS:
        raise fail_policy_snapshot(REASON_MALFORMED)
    return cast(dict[str, object], decoded)


def _verify_claims_payload(payload: bytes) -> PolicySnapshotClaims:
    decoded = _decode_claims_payload(payload)
    _require_canonical_payload(decoded, payload)
    claims_dict = _require_claim_keys(decoded)
    return _claims_from_raw(claims_dict)


def _verify_claim_digest(claims: PolicySnapshotClaims) -> None:
    expected = hashlib.sha256(_claims_payload(claims)).hexdigest()
    if not hmac.compare_digest(claims.digest, expected):
        raise PolicySnapshotError(REASON_SIGNATURE_INVALID)
