"""Shared strict parsing helpers for credential declaration payloads.

These consume raw environment-variable text and never echo raw input or secret
values in their error messages, only the variable name, entry index, and field.
"""

from __future__ import annotations

import json
from uuid import UUID


def require_raw_size(text: str, env_var: str, max_bytes: int) -> None:
    if len(text.encode("utf-8", errors="replace")) > max_bytes:
        raise ValueError(f"{env_var} exceeds the maximum size")


def decode_json_list(text: str, env_var: str) -> list[object]:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(f"{env_var} must be valid JSON") from None
    if not isinstance(payload, list):
        raise ValueError(f"{env_var} must be a JSON list")
    return payload


def parse_canonical_uuid(value: object, index: int, label: str, env_var: str) -> UUID:
    if not isinstance(value, str):
        raise ValueError(
            f"{env_var} entry {index} {label} must be a canonical UUID"
        )
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError(
            f"{env_var} entry {index} {label} must be a canonical UUID"
        ) from None
    if str(parsed) != value:
        raise ValueError(f"{env_var} entry {index} {label} must be a canonical UUID")
    return parsed
