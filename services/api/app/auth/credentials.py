"""Per-org AuthService credential lookup for the management API (ADR-0103).

``IBEX_API_AUTH_CREDENTIALS`` is a JSON list of per-org credential pairs:

    [{"org_id": "<uuid>", "lifecycle_token": "<secret>",
      "issue_token": "<secret>"}]

Each value is a high-entropy machine secret (at least 32 bytes). The lookup is
exact by organization id: a credential pair configured for org A is never used
for org B. Nothing in this module logs or includes a secret value in an error.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from uuid import UUID

# The auth service refuses service credentials shorter than this, and the
# supported profile generates 32 random bytes (64 hex characters).
MIN_SERVICE_CREDENTIAL_BYTES = 32
MAX_SERVICE_CREDENTIAL_BYTES = 512
MAX_CREDENTIAL_ORGS = 256
_MAX_RAW_BYTES = 256 * 1024

_ENTRY_KEYS = frozenset({"org_id", "lifecycle_token", "issue_token"})
# gRPC text metadata carries printable ASCII without spaces; a credential
# outside that set would raise at send time instead of being refused here.
_CREDENTIAL_RE = re.compile(r"^[!-~]+$")


@dataclass(frozen=True, slots=True)
class OrgAuthCredentials:
    """One organization's per-purpose AuthService credentials."""

    lifecycle_token: str = field(repr=False)
    issue_token: str = field(repr=False)


def parse_auth_credentials(raw: str) -> dict[str, OrgAuthCredentials]:
    """Parse and validate the JSON credential list, keyed by canonical org UUID.

    Raises ``ValueError`` with a message that names only the field or entry
    index, never a secret value or a fragment of the raw input.
    """
    credentials: dict[str, OrgAuthCredentials] = {}
    seen_tokens: set[str] = set()
    for index, item in enumerate(_decode_credential_list(raw)):
        entry = _parse_credential_entry(item, index)
        _record_credential(credentials, seen_tokens, index, entry)
    return credentials


def _decode_credential_list(raw: str) -> list[object]:
    text = raw.strip()
    if not text:
        return []
    _require_raw_size(text)
    payload = _decode_json_list(text)
    _require_entry_count(payload)
    return payload


def _require_raw_size(text: str) -> None:
    if len(text.encode("utf-8", errors="replace")) > _MAX_RAW_BYTES:
        raise ValueError("IBEX_API_AUTH_CREDENTIALS exceeds the maximum size")


def _decode_json_list(text: str) -> list[object]:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("IBEX_API_AUTH_CREDENTIALS must be valid JSON") from None
    if not isinstance(payload, list):
        raise ValueError("IBEX_API_AUTH_CREDENTIALS must be a JSON list")  # noqa: TRY004 - Settings wraps it in ValidationError
    return payload


def _require_entry_count(payload: list[object]) -> None:
    if len(payload) > MAX_CREDENTIAL_ORGS:
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS must contain at most {MAX_CREDENTIAL_ORGS} organizations"
        )


def _record_credential(
    credentials: dict[str, OrgAuthCredentials],
    seen_tokens: set[str],
    index: int,
    entry: tuple[str, str, str],
) -> None:
    org_id, lifecycle_token, issue_token = entry
    if org_id in credentials:
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS entry {index} repeats an organization"
        )
    if lifecycle_token == issue_token:
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS entry {index} must use distinct "
            "lifecycle and issue credentials"
        )
    _claim_tokens(seen_tokens, index, (lifecycle_token, issue_token))
    credentials[org_id] = OrgAuthCredentials(
        lifecycle_token=lifecycle_token,
        issue_token=issue_token,
    )


def _claim_tokens(seen_tokens: set[str], index: int, tokens: tuple[str, str]) -> None:
    for token in tokens:
        if token in seen_tokens:
            raise ValueError(
                f"IBEX_API_AUTH_CREDENTIALS entry {index} repeats a credential value"
            )
        seen_tokens.add(token)


def _parse_credential_entry(item: object, index: int) -> tuple[str, str, str]:
    if not isinstance(item, dict) or set(item.keys()) != _ENTRY_KEYS:
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS entry {index} must contain exactly "
            "org_id, lifecycle_token, and issue_token"
        )
    raw_org = item["org_id"]
    if not isinstance(raw_org, str):
        raise ValueError(f"IBEX_API_AUTH_CREDENTIALS entry {index} org_id must be a UUID")  # noqa: TRY004 - Settings wraps it in ValidationError
    try:
        org_id = str(UUID(raw_org))
    except ValueError:
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS entry {index} org_id must be a UUID"
        ) from None
    lifecycle_token = _credential_value(item["lifecycle_token"], index, "lifecycle_token")
    issue_token = _credential_value(item["issue_token"], index, "issue_token")
    return org_id, lifecycle_token, issue_token


def _credential_value(value: object, index: int, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004 - Settings wraps it in ValidationError
            f"IBEX_API_AUTH_CREDENTIALS entry {index} {label} must be a string"
        )
    size = len(value.encode("utf-8"))
    if not (
        MIN_SERVICE_CREDENTIAL_BYTES <= size <= MAX_SERVICE_CREDENTIAL_BYTES
        and _CREDENTIAL_RE.fullmatch(value)
    ):
        raise ValueError(
            f"IBEX_API_AUTH_CREDENTIALS entry {index} {label} must be "
            f"{MIN_SERVICE_CREDENTIAL_BYTES}-{MAX_SERVICE_CREDENTIAL_BYTES} bytes of "
            "printable ASCII without spaces (gRPC metadata)"
        )
    return value


def auth_credential_for(
    credentials: dict[str, OrgAuthCredentials], org_id: str,
) -> OrgAuthCredentials | None:
    """Return the credential pair for one canonical org id, or None."""
    try:
        canonical = str(UUID(org_id))
    except (ValueError, AttributeError, TypeError):
        return None
    return credentials.get(canonical)
