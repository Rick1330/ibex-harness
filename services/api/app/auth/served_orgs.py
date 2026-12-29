"""Served-org scope parsing, resolution, and membership for the management API.

``IBEX_API_SERVED_ORGS`` is a JSON list of canonical lowercase org UUIDs. A
blank value means unset: the scope then defaults to the keys of a non-empty
``IBEX_API_AUTH_CREDENTIALS`` map, or unrestricted legacy mode when that map is
empty. An explicit non-empty list must contain every configured map key and
restricts the legacy pair to its listed orgs. An explicit empty list is refused.
Errors name the env var, entry index, and field only; no token is echoed.
"""

from __future__ import annotations

import json
from uuid import UUID

from app.auth.credentials import OrgAuthCredentials

MAX_SERVED_ORGS = 256
_MAX_SERVED_ORGS_RAW_BYTES = 64 * 1024
_SERVED_ORGS_ENV = "IBEX_API_SERVED_ORGS"


def parse_served_orgs(raw: str) -> frozenset[str] | None:
    """Parse ``IBEX_API_SERVED_ORGS`` into canonical org ids."""
    text = raw.strip()
    if not text:
        return None
    _require_served_orgs_size(text)
    payload = _decode_served_orgs_list(text)
    _require_served_orgs_count(payload)
    return _collect_served_orgs(payload)


def _collect_served_orgs(payload: list[object]) -> frozenset[str]:
    orgs: set[str] = set()
    for index, item in enumerate(payload):
        org_id = _parse_served_org(item, index)
        if org_id in orgs:
            raise ValueError(
                f"{_SERVED_ORGS_ENV} entry {index} repeats an organization"
            )
        orgs.add(org_id)
    return frozenset(orgs)


def resolve_served_orgs(
    raw: str, credentials: dict[str, OrgAuthCredentials]
) -> frozenset[str] | None:
    """Resolve the effective served org set for the API process."""
    served = parse_served_orgs(raw)
    if served is None:
        return _map_default_scope(credentials)
    _require_credentials_within_served_orgs(credentials, served)
    return served


def _map_default_scope(
    credentials: dict[str, OrgAuthCredentials],
) -> frozenset[str] | None:
    if not credentials:
        return None
    return frozenset(credentials)


def _require_credentials_within_served_orgs(
    credentials: dict[str, OrgAuthCredentials], served: frozenset[str]
) -> None:
    for index, org_id in enumerate(credentials):
        if org_id not in served:
            raise ValueError(
                f"IBEX_API_AUTH_CREDENTIALS entry {index} org_id is outside "
                f"{_SERVED_ORGS_ENV}"
            )


def _require_served_orgs_size(text: str) -> None:
    if len(text.encode("utf-8", errors="replace")) > _MAX_SERVED_ORGS_RAW_BYTES:
        raise ValueError(f"{_SERVED_ORGS_ENV} exceeds the maximum size")


def _decode_served_orgs_list(text: str) -> list[object]:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(f"{_SERVED_ORGS_ENV} must be valid JSON") from None
    if not isinstance(payload, list):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
            f"{_SERVED_ORGS_ENV} must be a JSON list"
        )
    return payload


def _require_served_orgs_count(payload: list[object]) -> None:
    if not payload:
        raise ValueError(
            f"{_SERVED_ORGS_ENV} must contain at least one organization"
        )
    if len(payload) > MAX_SERVED_ORGS:
        raise ValueError(
            f"{_SERVED_ORGS_ENV} must contain at most {MAX_SERVED_ORGS} organizations"
        )


def _parse_served_org(value: object, index: int) -> str:
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
            f"{_SERVED_ORGS_ENV} entry {index} must be a canonical UUID"
        )
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError(
            f"{_SERVED_ORGS_ENV} entry {index} must be a canonical UUID"
        ) from None
    if str(parsed) != value:
        raise ValueError(
            f"{_SERVED_ORGS_ENV} entry {index} must be a canonical UUID"
        )
    return str(parsed)


def served_org_allowed(served_orgs: frozenset[str] | None, org_id: object) -> bool:
    """Whether ``org_id`` is inside the process's served-org set."""
    if served_orgs is None:
        return True
    try:
        canonical = str(UUID(str(org_id)))
    except (ValueError, AttributeError, TypeError):
        return False
    return canonical in served_orgs
