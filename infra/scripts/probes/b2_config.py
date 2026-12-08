"""Input-file parsing and validation for the C2B probe.

The input file is the probe's only channel for a credential path, an identity and
a timeout. Every value is validated here, before any transport is created, so a
malformed input aborts with a clear message instead of failing mid-leg. Secrets
are read only from the files the input names; nothing secret is echoed.
"""

from __future__ import annotations

import json
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import b2_constants as const
from b2_errors import ProbeFailure


@dataclass(frozen=True)
class OrgConfig:
    key: str
    pat: str
    org_id: str
    agent_id: str


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProbeFailure("input", f"cannot read {path.name}: {type(exc).__name__}") from exc
    except ValueError as exc:
        raise ProbeFailure("input", f"{path.name} is not valid JSON") from exc


def _read_secret(path: str, key: str) -> str:
    try:
        value = Path(path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ProbeFailure("input", f"cannot read the PAT file for org {key}: {type(exc).__name__}") from exc
    if not value:
        raise ProbeFailure("input", f"the PAT file for org {key} is empty")
    return value


def _normalize_uuid(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ProbeFailure("input", f"{label} must be a string")
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ProbeFailure("input", f"{label} is not a UUID") from exc


def _require_object(value: Any, message: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProbeFailure("input", message)
    return value


def _required_string(entry: dict[str, Any], key: str, message: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value:
        raise ProbeFailure("input", message)
    return value


def _validate_edge_origin(raw: Any) -> str:
    origin = _required_string({"edge_origin": raw}, "edge_origin", "edge_origin is required")
    parts = urllib.parse.urlsplit(origin)
    _require_https(parts)
    _require_no_user_information(parts)
    return origin


def _require_https(parts: urllib.parse.SplitResult) -> None:
    if parts.scheme != "https" or not parts.hostname:
        raise ProbeFailure("input", "edge_origin must be an absolute https URL")


def _require_no_user_information(parts: urllib.parse.SplitResult) -> None:
    if parts.username or parts.password:
        raise ProbeFailure("input", "edge_origin must not carry user information")


def _validate_ca_file(raw: Any) -> str:
    ca_file = _required_string({"ca_file": raw}, "ca_file", "ca_file is required")
    if not Path(ca_file).is_file():
        raise ProbeFailure("input", "ca_file must name a readable CA certificate")
    return ca_file


def _load_org(key: str, entry: Any) -> OrgConfig:
    entry = _require_object(entry, f"orgs.{key} is required")
    pat_file = _required_string(entry, "pat_file", f"orgs.{key}.pat_file is required")
    return OrgConfig(
        key=key,
        pat=_read_secret(pat_file, key),
        org_id=_normalize_uuid(entry.get("org_id"), f"orgs.{key}.org_id"),
        agent_id=_normalize_uuid(entry.get("agent_id"), f"orgs.{key}.agent_id"),
    )


def _load_orgs(raw: Any) -> dict[str, OrgConfig]:
    orgs_raw = _require_object(raw, "orgs is required")
    return {key: _load_org(key, orgs_raw.get(key)) for key in const.ORG_KEYS}


def _resolve_seconds(raw: dict[str, Any], name: str, default: float, *, allow_zero: bool) -> float:
    value = _as_seconds(raw, name, default)
    if allow_zero:
        _require_non_negative(name, value)
    else:
        _require_positive(name, value)
    return value


def _as_seconds(raw: dict[str, Any], name: str, default: float) -> float:
    try:
        return float(raw.get(name, default))
    except (TypeError, ValueError) as exc:
        raise ProbeFailure("input", f"{name} must be a number") from exc


def _require_non_negative(name: str, value: float) -> None:
    if value < 0:
        raise ProbeFailure("input", f"{name} must be non-negative")


def _require_positive(name: str, value: float) -> None:
    if value <= 0:
        raise ProbeFailure("input", f"{name} must be positive")


def _optional_inventory(raw: dict[str, Any]) -> str | None:
    inventory_file = raw.get("inventory_file")
    if inventory_file is not None and not isinstance(inventory_file, str):
        raise ProbeFailure("input", "inventory_file must be a string when provided")
    return inventory_file


def load_config(path: str) -> dict[str, Any]:
    """Parse and validate the single input file named on argv."""
    raw = _require_object(_read_json_file(Path(path)), "the input file must contain a JSON object")
    return {
        "edge_origin": _validate_edge_origin(raw.get("edge_origin")),
        "ca_file": _validate_ca_file(raw.get("ca_file")),
        "orgs": _load_orgs(raw.get("orgs")),
        "timeout_seconds": _resolve_seconds(
            raw, "timeout_seconds", const.DEFAULT_TIMEOUT_SECONDS, allow_zero=False
        ),
        "poll_seconds": _resolve_seconds(
            raw, "poll_seconds", const.DEFAULT_POLL_SECONDS, allow_zero=True
        ),
        "inventory_file": _optional_inventory(raw),
    }
