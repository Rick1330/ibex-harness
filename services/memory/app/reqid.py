"""Request ID generation and context for the memory service.

Mirrors ``services/api/app/reqid.py``; the memory service generates UUID v4
identifiers with the standard library so it needs no extra dependency.
"""

from __future__ import annotations

from contextvars import ContextVar
from uuid import UUID, uuid4

HEADER = "X-Request-ID"

_request_id_var: ContextVar[str | None] = ContextVar("ibex_memory_request_id", default=None)


def new_id() -> str:
    """Generate a UUID v4 request identifier."""
    return str(uuid4())


def resolve_inbound(raw: str | None) -> str:
    """Return the trimmed inbound UUID when valid, otherwise a new UUID v4."""
    if raw is None:
        return new_id()
    trimmed = raw.strip()
    if not trimmed:
        return new_id()
    try:
        UUID(trimmed)
    except ValueError:
        return new_id()
    return trimmed


def set_current(request_id: str) -> None:
    _request_id_var.set(request_id)


def get_current() -> str | None:
    return _request_id_var.get()


def require_current() -> str:
    value = get_current()
    if value is None:
        return new_id()
    return value
