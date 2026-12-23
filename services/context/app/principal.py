"""Verified principal binding for AssembleContext (ADR-0096, ADR-0102).

``PrincipalContext`` is caller-asserted and **unsigned**. The checks here are
consistency checks, not authentication: the service token (``app.grpc_auth``)
authenticates the caller, and per-user authorization stays at the proxy.

When a policy-snapshot verifier is configured, the request must also carry the
AuthService-signed ``policy-snapshot.v1`` envelope. Its verified claims bind
org, agent, subject, permissions, snapshot id/digest, and policy epoch. The
caller-declared ``principal_type`` only selects which unsigned identity field
must match the signed subject (user ``principal_id`` or service ``token_id``);
those fields themselves are not signed.

What this module guarantees once a request reaches the assembler:

* the principal is present and internally consistent (authority, canonical
  UUIDs, bounded ``principal_id``, a fresh ``issued_at``, an optional but
  non-stale ``expires_at``, and in-range timestamp fractions);
* the request's ``org_id`` / ``agent_id`` selectors are byte-identical to the
  verified principal, so a caller cannot steer retrieval into another tenant;
* when configured, the signed policy-snapshot claims bind the principal's
  org/agent, snapshot id/digest, permissions, and subject;
* the domain request is built from the principal, never from the selectors.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Final, cast
from uuid import UUID

from app.policy_snapshot import (
    PolicySnapshotClaims,
    PolicySnapshotError,
    PolicySnapshotVerifier,
)

AUTHORITY_AUTH_SERVICE: Final[str] = "AuthService"
MAX_PRINCIPAL_SKEW_SECONDS: Final[float] = 30.0
MAX_PRINCIPAL_ID_CHARS: Final[int] = 256
MAX_CORRELATION_CHARS: Final[int] = 128
_MAX_AUTHZ_SNAPSHOT_ID_CHARS: Final[int] = 128
_MAX_TOKEN_ID_CHARS: Final[int] = 128
_MAX_SOURCE_CHARS: Final[int] = 128
_DIGEST_CHARS: Final[int] = 64
_INVALID_PERMISSIONS: Final[str] = "principal permissions are invalid"
_MAX_SAFE_INTEGER: Final[int] = (1 << 53) - 1
_HEX_LOWER: Final[frozenset[str]] = frozenset("0123456789abcdef")
_INT64_MAX: Final[int] = (1 << 63) - 1
# proto ``Timestamp.nanos`` is a non-negative fraction of a second.
_MAX_TIMESTAMP_NANOS: Final[int] = 999_999_999


class PrincipalError(Exception):
    """Base class for principal rejection (typed per reason)."""

    reason: str = "invalid"


class PrincipalMissing(PrincipalError):
    """``principal_context`` was not supplied with the request."""

    reason = "missing"


class PrincipalInvalid(PrincipalError):
    """The principal is malformed or stale (bad authority/UUIDs/timestamps)."""

    reason = "invalid"


class PrincipalMismatch(PrincipalError):
    """The request selectors disagree with the verified principal."""

    reason = "mismatch"


class PrincipalProofMissing(PrincipalError):
    """The signed policy snapshot proof was not supplied."""

    reason = "proof_missing"


class PrincipalProofInvalid(PrincipalError):
    """The policy snapshot proof or its principal binding is invalid."""

    reason = "proof_invalid"


@dataclass(frozen=True, slots=True)
class VerifiedPrincipal:
    """Canonical identity the assembler is allowed to act on.

    ``org_id``/``agent_id`` are canonical request selectors. When a policy
    verifier is configured, the snapshot fields below come from verified
    AuthService-signed claims; ``principal_id``/``principal_type``/``token_id``
    are caller-declared binding inputs and are never exposed as attested
    identity fields here.
    """

    org_id: UUID
    agent_id: UUID
    request_id: str = ""
    trace_id: str = ""
    authz_snapshot_id: str = ""
    authz_snapshot_digest: str = ""
    policy_epoch: int = 0
    permissions: int = 0


@dataclass(frozen=True, slots=True)
class _BindingFields:
    """Additional PrincipalContext fields bound by the signed snapshot."""

    principal_type: str
    authz_snapshot_id: str
    authz_snapshot_digest: str
    permissions: int
    token_id: str


def verify_principal(
    request: object,
    *,
    now: float | None = None,
    policy_verifier: PolicySnapshotVerifier | None = None,
) -> VerifiedPrincipal:
    """Validate ``request.principal_context`` and return canonical identity.

    When ``policy_verifier`` is supplied, ``request.policy_snapshot`` must be
    present and verify, and the principal's binding fields must equal the
    signed claims. Without a verifier the legacy structure-only checks remain
    (development unconfigured compatibility).
    """
    principal = _principal_message(request)
    _require_authority(principal)
    org_id = _canonical_uuid(_text_field(principal, "org_id"), label="org_id")
    agent_id = _canonical_uuid(_text_field(principal, "agent_id"), label="agent_id")
    principal_id = _text_field(principal, "principal_id")
    _require_principal_id(principal_id)
    current = time.time() if now is None else now
    _require_issued_at(principal, current)
    _require_not_expired(principal, current)
    request_id = _correlation(_text_field(principal, "request_id"))
    trace_id = _correlation(_text_field(principal, "trace_id"))
    if policy_verifier is None:
        return VerifiedPrincipal(
            org_id=org_id,
            agent_id=agent_id,
            request_id=request_id,
            trace_id=trace_id,
        )
    snapshot = _policy_snapshot_message(request)
    fields = _binding_fields(principal)
    org_text = str(org_id)
    agent_text = str(agent_id)
    try:
        claims = policy_verifier.verify(
            snapshot,
            expected_org_id=org_text,
            expected_agent_id=agent_text,
            now=current,
        )
    except PolicySnapshotError:
        raise PrincipalProofInvalid("policy snapshot proof is invalid") from None
    _require_scope_binding(claims, org_text, agent_text)
    _require_claim_binding(
        fields,
        claims,
        principal_id=principal_id,
    )
    return VerifiedPrincipal(
        org_id=org_id,
        agent_id=agent_id,
        request_id=request_id,
        trace_id=trace_id,
        authz_snapshot_id=claims.snapshot_id,
        authz_snapshot_digest=claims.digest,
        policy_epoch=claims.epoch,
        permissions=claims.permissions,
    )


def bind_selectors(request: object, verified: VerifiedPrincipal) -> None:
    """Require the request selectors to equal the verified principal exactly."""
    expected_org = str(verified.org_id)
    expected_agent = str(verified.agent_id)
    if _text_field(request, "org_id") != expected_org:
        raise PrincipalMismatch("request org_id does not match verified principal")
    if _text_field(request, "agent_id") != expected_agent:
        raise PrincipalMismatch("request agent_id does not match verified principal")


def _policy_snapshot_message(request: object) -> object:
    holder = getattr(request, "policy_snapshot", None)
    if holder is None or not _has_field(request, "policy_snapshot"):
        raise PrincipalProofMissing("policy snapshot proof is missing")
    return holder


def _principal_type(principal: object) -> str:
    principal_type = _binding_text(
        principal,
        "principal_type",
        max_chars=16,
        required_nonempty=True,
    )
    if principal_type in ("user", "service"):
        return principal_type
    raise PrincipalProofInvalid("principal_type is not supported")


def _snapshot_id_field(principal: object) -> str:
    return _binding_text(
        principal,
        "authz_snapshot_id",
        max_chars=_MAX_AUTHZ_SNAPSHOT_ID_CHARS,
        required_nonempty=True,
    )


def _snapshot_digest_field(principal: object) -> str:
    digest = _binding_text(
        principal,
        "authz_snapshot_digest",
        max_chars=_DIGEST_CHARS,
        required_nonempty=True,
    )
    if len(digest) != _DIGEST_CHARS:
        raise PrincipalProofInvalid("authz_snapshot_digest is invalid")
    if any(char not in _HEX_LOWER for char in digest):
        raise PrincipalProofInvalid("authz_snapshot_digest is invalid")
    return digest


def _require_int_permissions(value: object) -> None:
    if isinstance(value, bool):
        raise PrincipalProofInvalid(_INVALID_PERMISSIONS)
    if not isinstance(value, int):
        raise PrincipalProofInvalid(_INVALID_PERMISSIONS)


def _permissions_field(principal: object) -> int:
    permissions = getattr(principal, "permissions", 0)
    _require_int_permissions(permissions)
    value = cast(int, permissions)
    if value < 0:
        raise PrincipalProofInvalid(_INVALID_PERMISSIONS)
    if value > _MAX_SAFE_INTEGER:
        raise PrincipalProofInvalid(_INVALID_PERMISSIONS)
    return value


def _require_source(principal: object) -> None:
    source = getattr(principal, "source", "")
    if not isinstance(source, str):
        raise PrincipalProofInvalid("principal source is invalid")
    if len(source) > _MAX_SOURCE_CHARS:
        raise PrincipalProofInvalid("principal source is invalid")


def _binding_fields(principal: object) -> _BindingFields:
    _require_source(principal)
    return _BindingFields(
        principal_type=_principal_type(principal),
        authz_snapshot_id=_snapshot_id_field(principal),
        authz_snapshot_digest=_snapshot_digest_field(principal),
        permissions=_permissions_field(principal),
        token_id=_binding_text(
            principal,
            "token_id",
            max_chars=_MAX_TOKEN_ID_CHARS,
            required_nonempty=False,
        ),
    )


def _require_nonempty(value: str, name: str) -> None:
    if not value.strip():
        raise PrincipalProofInvalid(f"{name} must be non-empty")


def _binding_text(
    principal: object,
    name: str,
    *,
    max_chars: int,
    required_nonempty: bool,
) -> str:
    value = getattr(principal, name, "")
    if not isinstance(value, str):
        raise PrincipalProofInvalid(f"{name} must be a string")
    if required_nonempty:
        _require_nonempty(value, name)
    if len(value) > max_chars:
        raise PrincipalProofInvalid(f"{name} exceeds {max_chars} characters")
    return value


def _require_scope_binding(
    claims: PolicySnapshotClaims,
    org_id: str,
    agent_id: str,
) -> None:
    if claims.org_id != org_id:
        raise PrincipalProofInvalid("policy snapshot identity does not bind")
    if claims.agent_id != agent_id:
        raise PrincipalProofInvalid("policy snapshot identity does not bind")


def _require_snapshot_claim_binding(
    fields: _BindingFields,
    claims: PolicySnapshotClaims,
) -> None:
    if fields.authz_snapshot_id != claims.snapshot_id:
        raise PrincipalProofInvalid("authz_snapshot_id does not match proof")
    if fields.authz_snapshot_digest != claims.digest:
        raise PrincipalProofInvalid("authz_snapshot_digest does not match proof")
    if fields.permissions != claims.permissions:
        raise PrincipalProofInvalid("permissions do not match proof")


def _require_claim_binding(
    fields: _BindingFields,
    claims: PolicySnapshotClaims,
    *,
    principal_id: str,
) -> None:
    _require_snapshot_claim_binding(fields, claims)
    _require_subject_binding(
        fields,
        claims,
        principal_id=principal_id,
    )


def _require_subject_binding(
    fields: _BindingFields,
    claims: PolicySnapshotClaims,
    *,
    principal_id: str,
) -> None:
    if fields.principal_type == "user":
        _require_user_subject_binding(principal_id, claims)
        return
    if fields.principal_type == "service":
        _require_service_subject_binding(fields, principal_id, claims)
        return
    raise PrincipalProofInvalid("principal_type is not supported")  # pragma: no cover


def _require_user_subject_binding(
    principal_id: str,
    claims: PolicySnapshotClaims,
) -> None:
    if principal_id != claims.subject_id:
        raise PrincipalProofInvalid("user principal_id does not match proof")


def _require_service_token_binding(
    token_id: str,
    claims: PolicySnapshotClaims,
) -> None:
    if not token_id:
        raise PrincipalProofInvalid("service token_id does not match proof")
    if token_id != claims.subject_id:
        raise PrincipalProofInvalid("service token_id does not match proof")


def _require_service_subject_binding(
    fields: _BindingFields,
    principal_id: str,
    claims: PolicySnapshotClaims,
) -> None:
    _require_service_token_binding(fields.token_id, claims)
    if principal_id != claims.agent_id:
        raise PrincipalProofInvalid("service principal_id does not match proof")


def _principal_message(request: object) -> object:
    holder = getattr(request, "principal_context", None)
    if holder is None or not _has_field(request, "principal_context"):
        raise PrincipalMissing("principal_context is required")
    return holder


def _has_field(message: object, name: str) -> bool:
    """``HasField`` when the message is protobuf; absent means "assume present"."""
    has_field = getattr(message, "HasField", None)
    if has_field is None:
        return True
    try:
        return bool(has_field(name))
    except (ValueError, KeyError):  # non-optional scalar: presence is undefined
        return True


def _require_authority(principal: object) -> None:
    authority = _text_field(principal, "authority")
    if authority != AUTHORITY_AUTH_SERVICE:
        raise PrincipalInvalid("principal authority must be AuthService")


def _require_issued_at(principal: object, current: float) -> None:
    issued_at = _timestamp_seconds(principal, "issued_at")
    if issued_at is None:
        raise PrincipalInvalid("issued_at is required")
    if abs(current - issued_at) > MAX_PRINCIPAL_SKEW_SECONDS:
        raise PrincipalInvalid("issued_at is outside the +/-30s window")


def _require_not_expired(principal: object, current: float) -> None:
    expires_at = _timestamp_seconds(principal, "expires_at")
    if expires_at is not None and current - expires_at > MAX_PRINCIPAL_SKEW_SECONDS:
        raise PrincipalInvalid("principal context is expired")


def _require_principal_id(principal_id: str) -> None:
    if not principal_id or principal_id != principal_id.strip():
        raise PrincipalInvalid("principal_id must be a bounded non-empty string")
    if len(principal_id) > MAX_PRINCIPAL_ID_CHARS:
        raise PrincipalInvalid("principal_id must be a bounded non-empty string")


def _canonical_uuid(raw: str, *, label: str) -> UUID:
    try:
        parsed = UUID(raw)
    except (AttributeError, TypeError, ValueError) as exc:
        raise PrincipalInvalid(f"{label} must be a canonical UUID") from exc
    if str(parsed) != raw:
        raise PrincipalInvalid(f"{label} must be a canonical lowercase UUID")
    return parsed


def _timestamp_seconds(message: object, name: str) -> float | None:
    if not _has_field(message, name):
        return None
    holder = getattr(message, name, None)
    if holder is None:
        return None
    return _holder_seconds(holder, name=name)


def _holder_seconds(holder: object, *, name: str) -> float:
    """Coerce a proto ``Timestamp`` (or a bare number in tests) to seconds."""
    seconds = getattr(holder, "seconds", None)
    if seconds is None:
        if _is_number(holder):
            return float(holder)
        raise PrincipalInvalid(f"{name} must be a proto timestamp")
    nanos = getattr(holder, "nanos", 0)
    return float(seconds) + _nanos_seconds(nanos, name=name)


def _nanos_seconds(nanos: object, *, name: str) -> float:
    """Validate proto ``nanos`` (``0..999999999``) before using it as a fraction.

    A caller controls both timestamp fields, so an out-of-range fraction would
    otherwise shift ``issued_at`` / ``expires_at`` past the ±30 s window these
    checks rely on. Reject it before the arithmetic instead of normalising it.
    """
    if isinstance(nanos, bool) or not isinstance(nanos, int):
        raise PrincipalInvalid(f"{name} nanos must be an integer")
    if not 0 <= nanos <= _MAX_TIMESTAMP_NANOS:
        raise PrincipalInvalid(f"{name} nanos must be in 0..{_MAX_TIMESTAMP_NANOS}")
    return nanos / 1e9


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _correlation(raw: str) -> str:
    if len(raw) > MAX_CORRELATION_CHARS:
        raise PrincipalInvalid("principal correlation id exceeds 128 characters")
    return raw


def _text_field(message: object, name: str) -> str:
    value = getattr(message, name, "")
    if not isinstance(value, str):
        raise PrincipalInvalid(f"{name} must be a string")
    return value
