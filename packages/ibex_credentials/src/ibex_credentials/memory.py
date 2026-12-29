"""Strict per-org/per-agent memory credential map.

The raw value is a JSON list of scoped tokens:

    [{"org_id": "<uuid>", "agent_id": "<uuid>", "token": "ibex_pat_..."}]

Lookup is exact by ``(org_id, agent_id)``. Callers treat a non-empty map as
exact-key-only: an unmapped pair never falls back to a legacy single token.
The legacy token is used only when the map is empty or absent.

No error message or repr includes a token value or the raw JSON.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

MAX_CREDENTIAL_ENTRIES = 1024
MAX_CREDENTIAL_TOKEN_BYTES = 128
_MAX_RAW_BYTES = 512 * 1024
_PAT_RE = re.compile(
    r"^ibex_pat_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_"
    r"[A-Za-z0-9_-]{16,128}$"
)
_ENTRY_KEYS = frozenset({"org_id", "agent_id", "token"})


@dataclass(frozen=True, slots=True)
class MemoryCredentialLookup:
    """Exact scoped credential lookup; tokens are never included in repr."""

    _entries: Mapping[tuple[UUID, UUID], str] = field(default_factory=dict, repr=False)

    @classmethod
    def empty(cls) -> MemoryCredentialLookup:
        return cls({})

    def __bool__(self) -> bool:
        return bool(self._entries)

    def resolve(self, org_id: UUID, agent_id: UUID) -> str | None:
        return self._entries.get((org_id, agent_id))

    def keys(self) -> tuple[tuple[UUID, UUID], ...]:
        return tuple(self._entries)

    def tokens(self) -> tuple[str, ...]:
        return tuple(self._entries.values())


def parse_memory_credentials(
    raw: str, env_var: str
) -> MemoryCredentialLookup:
    """Parse and validate the JSON credential list for ``env_var``.

    Raises ``ValueError`` naming only the entry index and field; raw JSON and
    secret values never appear in the message.
    """
    acc = _Accumulator()
    for index, item in enumerate(_decode_credential_list(raw, env_var)):
        org_id, agent_id, token = _parse_entry(item, index, env_var)
        _record_entry(acc, index, ((org_id, agent_id), token), env_var)
    return MemoryCredentialLookup(acc.entries)


def _decode_credential_list(raw: str, env_var: str) -> list[object]:
    text = raw.strip()
    if not text:
        return []
    _require_raw_size(text, env_var)
    payload = _decode_json_list(text, env_var)
    _require_entry_count(payload, env_var)
    return payload


def _require_raw_size(text: str, env_var: str) -> None:
    if len(text.encode("utf-8", errors="replace")) > _MAX_RAW_BYTES:
        raise ValueError(f"{env_var} exceeds the maximum size")


def _decode_json_list(text: str, env_var: str) -> list[object]:
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError(f"{env_var} must be valid JSON") from None
    if not isinstance(payload, list):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
            f"{env_var} must be a JSON list"
        )
    return payload


def _require_entry_count(payload: list[object], env_var: str) -> None:
    if len(payload) > MAX_CREDENTIAL_ENTRIES:
        raise ValueError(
            f"{env_var} must contain at most {MAX_CREDENTIAL_ENTRIES} entries"
        )


@dataclass(slots=True)
class _Accumulator:
    entries: dict[tuple[UUID, UUID], str] = field(default_factory=dict)
    seen_tokens: set[str] = field(default_factory=set)


def _record_entry(
    acc: _Accumulator,
    index: int,
    key_and_token: tuple[tuple[UUID, UUID], str],
    env_var: str,
) -> None:
    key, token = key_and_token
    if key in acc.entries:
        raise ValueError(f"{env_var} entry {index} repeats an org_id/agent_id pair")
    if token in acc.seen_tokens:
        raise ValueError(f"{env_var} entry {index} repeats a token value")
    acc.seen_tokens.add(token)
    acc.entries[key] = token


def _parse_entry(item: object, index: int, env_var: str) -> tuple[UUID, UUID, str]:
    if not isinstance(item, dict) or set(item.keys()) != _ENTRY_KEYS:
        raise ValueError(
            f"{env_var} entry {index} must contain exactly org_id, agent_id, and token"
        )
    org_id = _parse_uuid(item["org_id"], index, "org_id", env_var)
    agent_id = _parse_uuid(item["agent_id"], index, "agent_id", env_var)
    token = _parse_token(item["token"], index, env_var)
    return org_id, agent_id, token


def _parse_token(value: object, index: int, env_var: str) -> str:
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
            f"{env_var} entry {index} token must be a string"
        )
    if len(value.encode("utf-8")) > MAX_CREDENTIAL_TOKEN_BYTES or not _PAT_RE.fullmatch(value):
        raise ValueError(
            f"{env_var} entry {index} token must be a PAT-shaped ibex_pat_<uuid>_<secret> value"
        )
    return value


def _parse_uuid(value: object, index: int, label: str, env_var: str) -> UUID:
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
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
