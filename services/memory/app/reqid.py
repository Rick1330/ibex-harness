"""Request ID generation and context for the memory service.

Mirrors ``services/api/app/reqid.py``; the memory service generates UUID v4
identifiers with the standard library so it needs no extra dependency. Inbound
IDs are accepted only in the canonical hyphenated UUID form and are normalised
to lowercase; non-canonical forms (urn/braces/hyphenless/embedded whitespace or
control characters/overlong) are replaced with a fresh UUID v4.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from uuid import UUID, uuid4

HEADER = "X-Request-ID"

_CANONICAL_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_CONTROL_CHARACTER_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_request_id_var: ContextVar[str | None] = ContextVar("ibex_memory_request_id", default=None)


def new_id() -> str:
    """Generate a UUID v4 request identifier."""
    return str(uuid4())


def resolve_inbound(raw: str | None) -> str:
    """Return the space-trimmed canonical inbound UUID lowercased, else a new UUID v4.

    Control characters anywhere in the raw value are rejected before trimming so
    a value such as ``"\\x85<uuid>\\x85"`` cannot be stripped into an accepted ID.
    Only ordinary ASCII space padding is trimmed.
    """
    if raw is None or _CONTROL_CHARACTER_RE.search(raw) is not None:
        return new_id()
    trimmed = raw.strip(" ")
    if _CANONICAL_UUID_RE.fullmatch(trimmed) is None:
        return new_id()
    return str(UUID(trimmed))


def set_current(request_id: str) -> None:
    _request_id_var.set(request_id)


def get_current() -> str | None:
    return _request_id_var.get()


def require_current() -> str:
    value = get_current()
    if value is None:
        return new_id()
    return value
