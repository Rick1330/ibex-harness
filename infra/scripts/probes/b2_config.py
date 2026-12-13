"""Input-file parsing and validation for the C2B probe.

The input file is the probe's only channel for a credential path, an identity and
a timeout. Every value is validated here, before any transport is created, so a
malformed input aborts with a clear message instead of failing mid-leg. Secrets
are read only from the files the input names; nothing secret is echoed.

Every timeout and poll value is finite, numeric (never a boolean), bounded and
positive as required. Every file read is bounded by a byte cap, so a hostile or
corrupt input cannot make the probe read without limit.
"""

from __future__ import annotations

import json
import math
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

import b2_constants as const
from b2_errors import ProbeFailure

_NUMBER_TYPES = (int, float)


@dataclass(frozen=True)
class OrgConfig:
    key: str
    pat: str
    org_id: str
    agent_id: str


class _SecondsRule(NamedTuple):
    """One bounded seconds value: its input name, default, cap and floor."""

    name: str
    default: float
    maximum: float
    allow_zero: bool = False


_TIMEOUT_RULE = _SecondsRule("timeout_seconds", const.DEFAULT_TIMEOUT_SECONDS, const.MAX_TIMEOUT_SECONDS)
_POLL_RULE = _SecondsRule("poll_seconds", const.DEFAULT_POLL_SECONDS, const.MAX_POLL_SECONDS, allow_zero=True)


def _read_bounded_bytes(path: Path, limit: int, label: str) -> bytes:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError as exc:
        raise ProbeFailure("input", f"cannot read {label}: {type(exc).__name__}") from exc
    if len(data) > limit:
        raise ProbeFailure("input", f"{label} exceeds the {limit}-byte size cap")
    return data


def _read_json_file(path: Path) -> Any:
    data = _read_bounded_bytes(path, const.MAX_CONFIG_BYTES, path.name)
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ProbeFailure("input", f"{path.name} is not valid JSON") from exc


def _read_secret(path: str, key: str) -> str:
    data = _read_bounded_bytes(Path(path), const.MAX_SECRET_BYTES, f"the PAT file for org {key}")
    try:
        value = data.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise ProbeFailure("input", f"the PAT file for org {key} is not UTF-8") from exc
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
    try:
        parts = urllib.parse.urlsplit(origin)
    except ValueError as exc:
        # A malformed authority (for example ``https://[``) raises here, before
        # the scheme/host guards; report it as input, not as a traceback.
        raise ProbeFailure("input", "edge_origin must be an absolute https URL") from exc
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
    orgs = {key: _load_org(key, orgs_raw.get(key)) for key in const.ORG_KEYS}
    if orgs["a"].org_id == orgs["b"].org_id:
        raise ProbeFailure("input", "orgs.a.org_id and orgs.b.org_id must be two distinct organizations")
    return orgs


def _resolve_seconds(raw: dict[str, Any], rule: _SecondsRule) -> float:
    value = _as_seconds(raw, rule)
    _require_bounded(rule, value)
    return value


def _numeric_seconds(value: Any, rule: _SecondsRule) -> float:
    if isinstance(value, bool) or not isinstance(value, _NUMBER_TYPES):
        raise ProbeFailure("input", f"{rule.name} must be a number")
    try:
        return float(value)
    except (OverflowError, ValueError) as exc:
        # A JSON integer larger than a float can represent (10**400 fits the
        # input cap) must fail as input, not escape the CLI's error handler.
        raise ProbeFailure("input", f"{rule.name} must be a finite number") from exc


def _as_seconds(raw: dict[str, Any], rule: _SecondsRule) -> float:
    number = _numeric_seconds(raw.get(rule.name, rule.default), rule)
    if not math.isfinite(number):
        raise ProbeFailure("input", f"{rule.name} must be finite")
    if number > rule.maximum:
        raise ProbeFailure("input", f"{rule.name} must be at most {rule.maximum:g}")
    return number


def _require_bounded(rule: _SecondsRule, value: float) -> None:
    if rule.allow_zero:
        _require_non_negative(rule.name, value)
    else:
        _require_positive(rule.name, value)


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
        "timeout_seconds": _resolve_seconds(raw, _TIMEOUT_RULE),
        "poll_seconds": _resolve_seconds(raw, _POLL_RULE),
        "inventory_file": _optional_inventory(raw),
    }
