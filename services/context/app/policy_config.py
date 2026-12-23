"""Startup configuration for context policy-snapshot verification."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from app.config import ContextSettings, validate_environment
from app.policy_jcs import MAX_SAFE_INTEGER
from app.policy_keys import parse_key_set_json
from app.policy_snapshot import (
    PolicySnapshotVerifier,
    PolicySnapshotVerifierConfig,
)

ENV_PUBLIC_KEYS: Final[str] = "IBEX_CONTEXT_POLICY_PUBLIC_KEYS"
ENV_PUBLIC_KEYS_FILE: Final[str] = "IBEX_CONTEXT_POLICY_PUBLIC_KEYS_FILE"
ENV_REVOKED_KEY_IDS: Final[str] = "IBEX_CONTEXT_POLICY_REVOKED_KEY_IDS"
ENV_MIN_EPOCH: Final[str] = "IBEX_CONTEXT_POLICY_MIN_EPOCH"


def parse_revoked_csv(raw: str) -> list[str]:
    """Parse comma-separated revoked key ids (trim, drop empty, dedupe)."""
    if not isinstance(raw, str):
        raise ValueError(f"{ENV_REVOKED_KEY_IDS} must be a string")  # noqa: TRY004
    out: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        key_id = part.strip()
        if not key_id:
            continue
        if key_id in seen:
            continue
        seen.add(key_id)
        out.append(key_id)
    return out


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
) -> dict[str, object]:
    try:
        return parse_key_set_json(raw)
    except (ValueError, TypeError):
        raise ValueError(f"{env_name} is invalid") from None


def _read_configured_keys_file(file_path: str) -> dict[str, object]:
    try:
        raw = Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise ValueError(f"{ENV_PUBLIC_KEYS_FILE} is unreadable") from None
    if not raw.strip():
        raise ValueError(f"{ENV_PUBLIC_KEYS_FILE} is empty")
    return _parse_configured_keys(raw, ENV_PUBLIC_KEYS_FILE)


def _load_configured_keys(settings: object) -> dict[str, object] | None:
    inline = _setting_text(settings, "policy_public_keys", ENV_PUBLIC_KEYS)
    if inline.strip():
        return _parse_configured_keys(inline, ENV_PUBLIC_KEYS)
    file_path = _setting_text(
        settings, "policy_public_keys_file", ENV_PUBLIC_KEYS_FILE
    )
    if not file_path.strip():
        return None
    return _read_configured_keys_file(file_path)


def _configured_revoked(settings: object) -> list[str]:
    raw = _setting_text(settings, "policy_revoked_key_ids", ENV_REVOKED_KEY_IDS)
    try:
        return parse_revoked_csv(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{ENV_REVOKED_KEY_IDS} is invalid") from None


def _require_epoch_int(raw: object) -> int:
    if isinstance(raw, bool):
        raise ValueError(f"{ENV_MIN_EPOCH} must be an integer >= 0")  # noqa: TRY004
    if not isinstance(raw, int):
        raise ValueError(f"{ENV_MIN_EPOCH} must be an integer >= 0")  # noqa: TRY004
    return raw


def _configured_epoch_value(raw: object) -> int:
    value = _require_epoch_int(raw)
    if value < 0:
        raise ValueError(f"{ENV_MIN_EPOCH} must be an integer >= 0")
    if value > MAX_SAFE_INTEGER:
        raise ValueError(f"{ENV_MIN_EPOCH} is out of range")
    return value


def _configured_min_epoch(settings: object) -> int:
    raw = getattr(settings, "policy_min_epoch", 0)
    return _configured_epoch_value(raw)


def _require_dev_profile(environment: str) -> None:
    if environment != "development":
        raise ValueError(
            f"{ENV_PUBLIC_KEYS} or {ENV_PUBLIC_KEYS_FILE} is required "
            "outside development"
        )


def _require_no_unconfigured_requirements(
    revoked: list[str],
    min_epoch: int,
) -> None:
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


def _require_unconfigured_allowed(
    environment: str,
    revoked: list[str],
    min_epoch: int,
) -> None:
    _require_dev_profile(environment)
    _require_no_unconfigured_requirements(revoked, min_epoch)


def _require_protected_epoch_floor(environment: str, min_epoch: int) -> None:
    if environment != "development" and min_epoch < 1:
        raise ValueError(f"{ENV_MIN_EPOCH} must be >= 1 in staging and production")


def _build_configured_verifier(
    environment: str,
    keys: dict[str, object],
    min_epoch: int,
    revoked: list[str],
) -> PolicySnapshotVerifier:
    _require_protected_epoch_floor(environment, min_epoch)
    try:
        config = PolicySnapshotVerifierConfig(
            min_epoch=min_epoch,
            revoked_key_ids=revoked,
        )
        return PolicySnapshotVerifier(keys, config=config)
    except ValueError:
        raise ValueError("policy snapshot verifier configuration is invalid") from None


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
        _require_unconfigured_allowed(environment, revoked, min_epoch)
        return None
    return _build_configured_verifier(environment, keys, min_epoch, revoked)
