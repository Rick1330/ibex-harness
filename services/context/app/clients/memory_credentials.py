"""Per-org, per-agent memory service credential lookup for context.

The parser lives in ``ibex_credentials`` so the context and worker lookups
cannot drift. ``IBEX_CONTEXT_MEMORY_CREDENTIALS`` is a JSON list of scoped
tokens. A non-empty map is exact-key-only: a lookup miss never falls back to
the legacy token. The legacy ``IBEX_CONTEXT_MEMORY_API_TOKEN`` is used only
when the map is empty or absent, and a miss fails before any HTTP request.
``IBEX_CONTEXT_SERVED_SCOPES`` declares the exact pairs this process serves;
unset defaults to the configured map keys (or unrestricted legacy mode).
See ADR-0103 / #1148.
"""

from __future__ import annotations

from ibex_credentials import (
    MAX_CREDENTIAL_ENTRIES,
    MAX_CREDENTIAL_TOKEN_BYTES,
    MAX_SCOPE_ENTRIES,
    MemoryCredentialLookup,
    ServedScope,
)
from ibex_credentials import (
    parse_memory_credentials as _parse_memory_credentials,
)
from ibex_credentials import (
    parse_served_scopes as _parse_served_scopes,
)
from ibex_credentials import (
    resolve_served_scope as _resolve_served_scope,
)

_ENV_VAR = "IBEX_CONTEXT_MEMORY_CREDENTIALS"
_SERVED_SCOPES_ENV = "IBEX_CONTEXT_SERVED_SCOPES"


def parse_memory_credentials(raw: str) -> MemoryCredentialLookup:
    """Parse the context credential map, naming the context env var on error."""
    return _parse_memory_credentials(raw, _ENV_VAR)


def parse_served_scopes(raw: str) -> ServedScope | None:
    """Parse the context served-scope declaration (blank means unset)."""
    return _parse_served_scopes(raw, _SERVED_SCOPES_ENV)


def resolve_served_scope(
    raw: str, credentials: MemoryCredentialLookup
) -> ServedScope | None:
    """Resolve the effective served scope for a context process."""
    return _resolve_served_scope(
        raw, _SERVED_SCOPES_ENV, credentials.keys(), _ENV_VAR
    )


__all__ = [
    "MAX_CREDENTIAL_ENTRIES",
    "MAX_CREDENTIAL_TOKEN_BYTES",
    "MAX_SCOPE_ENTRIES",
    "MemoryCredentialLookup",
    "ServedScope",
    "parse_memory_credentials",
    "parse_served_scopes",
    "resolve_served_scope",
]
