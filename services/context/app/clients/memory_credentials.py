"""Per-org, per-agent memory service credential lookup for context.

The parser lives in ``ibex_credentials`` so the context and worker lookups
cannot drift. ``IBEX_CONTEXT_MEMORY_CREDENTIALS`` is a JSON list of scoped
tokens. A non-empty map is exact-key-only: a lookup miss never falls back to
the legacy token. The legacy ``IBEX_CONTEXT_MEMORY_API_TOKEN`` is used only
when the map is empty or absent, and a miss fails locally before any HTTP
request. See ADR-0103 / #1148.
"""

from __future__ import annotations

from ibex_credentials import (
    MAX_CREDENTIAL_ENTRIES,
    MAX_CREDENTIAL_TOKEN_BYTES,
    MemoryCredentialLookup,
)
from ibex_credentials import (
    parse_memory_credentials as _parse_memory_credentials,
)

_ENV_VAR = "IBEX_CONTEXT_MEMORY_CREDENTIALS"


def parse_memory_credentials(raw: str) -> MemoryCredentialLookup:
    """Parse the context credential map, naming the context env var on error."""
    return _parse_memory_credentials(raw, _ENV_VAR)


__all__ = [
    "MAX_CREDENTIAL_ENTRIES",
    "MAX_CREDENTIAL_TOKEN_BYTES",
    "MemoryCredentialLookup",
    "parse_memory_credentials",
]
