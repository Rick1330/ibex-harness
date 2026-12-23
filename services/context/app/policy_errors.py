"""Typed policy-snapshot rejection reasons and error type."""

from __future__ import annotations

from typing import Final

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


class PolicySnapshotError(Exception):
    """Typed policy-snapshot verification rejection with a bounded reason."""

    def __init__(self, reason: str, message: str | None = None) -> None:
        if reason not in _REASON_MESSAGES:
            raise ValueError("unsupported policy snapshot reason")
        self.reason = reason
        super().__init__(message or _REASON_MESSAGES[reason])


def fail_policy_snapshot(reason: str) -> PolicySnapshotError:
    return PolicySnapshotError(reason)
