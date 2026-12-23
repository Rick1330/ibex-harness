"""Per-org, per-agent memory service credential lookup (S05 / #1148 residual).

``IBEX_CONTEXT_MEMORY_CREDENTIALS`` is a JSON list of scoped tokens:

    [{"org_id": "<uuid>", "agent_id": "<uuid>", "token": "ibex_pat_..."}]

Context selects the exact ``(org_id, agent_id)`` entry for each retrieval call.
A mapped key never falls back to the legacy single token; an unmapped key falls
back only when the legacy ``memory_api_token`` is configured (single-org
compatibility). Missing credentials fail locally before any HTTP request.

No error message or repr includes a token value.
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

    def tokens(self) -> tuple[str, ...]:
        return tuple(self._entries.values())


def parse_memory_credentials(raw: str) -> MemoryCredentialLookup:
    """Parse and validate the JSON credential list.

    Raises ``ValueError`` naming only the entry index and field; raw JSON and
    secret values never appear in the message.
    """
    text = raw.strip()
    if not text:
        return MemoryCredentialLookup.empty()
    if len(text.encode("utf-8", errors="replace")) > _MAX_RAW_BYTES:
        raise ValueError("IBEX_CONTEXT_MEMORY_CREDENTIALS exceeds the maximum size")
    try:
        payload = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("IBEX_CONTEXT_MEMORY_CREDENTIALS must be valid JSON") from None
    if not isinstance(payload, list):
        raise ValueError("IBEX_CONTEXT_MEMORY_CREDENTIALS must be a JSON list")  # noqa: TRY004 - callers catch ValueError for config/startup errors
    if len(payload) > MAX_CREDENTIAL_ENTRIES:
        raise ValueError(
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS must contain at most {MAX_CREDENTIAL_ENTRIES} entries"
        )

    entries: dict[tuple[UUID, UUID], str] = {}
    seen_tokens: set[str] = set()
    for index, item in enumerate(payload):
        org_id, agent_id, token = _parse_entry(item, index)
        key = (org_id, agent_id)
        if key in entries:
            raise ValueError(
                f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} repeats an org_id/agent_id pair"
            )
        if token in seen_tokens:
            raise ValueError(
                f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} repeats a token value"
            )
        seen_tokens.add(token)
        entries[key] = token
    return MemoryCredentialLookup(entries)


def _parse_entry(item: object, index: int) -> tuple[UUID, UUID, str]:
    if not isinstance(item, dict) or set(item.keys()) != _ENTRY_KEYS:
        raise ValueError(
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} must contain exactly "
            "org_id, agent_id, and token"
        )
    org_id = _parse_uuid(item["org_id"], index, "org_id")
    agent_id = _parse_uuid(item["agent_id"], index, "agent_id")
    token = item["token"]
    if not isinstance(token, str):
        raise ValueError(f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} token must be a string")  # noqa: TRY004 - callers catch ValueError for config/startup errors
    if len(token.encode("utf-8")) > MAX_CREDENTIAL_TOKEN_BYTES or not _PAT_RE.fullmatch(token):
        raise ValueError(
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} token must be a PAT-shaped "
            "ibex_pat_<uuid>_<secret> value"
        )
    return org_id, agent_id, token


def _parse_uuid(value: object, index: int, label: str) -> UUID:
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004 - callers catch ValueError for config/startup errors
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} {label} must be a canonical UUID"
        )
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError(
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} {label} must be a canonical UUID"
        ) from None
    if str(parsed) != value:
        raise ValueError(
            f"IBEX_CONTEXT_MEMORY_CREDENTIALS entry {index} {label} must be a canonical UUID"
        )
    return parsed
