"""Shared strict parsers for per-org/per-agent service credential maps and scopes."""

from ibex_credentials.memory import (
    MAX_CREDENTIAL_ENTRIES,
    MAX_CREDENTIAL_TOKEN_BYTES,
    MemoryCredentialLookup,
    parse_memory_credentials,
)
from ibex_credentials.scope import (
    MAX_SCOPE_ENTRIES,
    ServedScope,
    parse_served_scopes,
    resolve_served_scope,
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
