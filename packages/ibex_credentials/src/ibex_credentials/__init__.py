"""Shared strict parsers for per-org/per-agent service credential maps and scopes."""

from ibex_credentials.credential_store import (
    GENERIC_CREDENTIAL_ERROR,
    AgentMemoryCredentialError,
    AgentMemoryCredentialStore,
    AgentMemoryCredentialStoreConfig,
)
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
from ibex_credentials.sealed import (
    CredentialBinding,
    SealedCredentialBlob,
    SealedCredentialError,
    build_credential_aad,
    open_memory_credential,
    parse_credential_key,
    seal_memory_credential,
    validate_key_id,
)

__all__ = [
    "GENERIC_CREDENTIAL_ERROR",
    "MAX_CREDENTIAL_ENTRIES",
    "MAX_CREDENTIAL_TOKEN_BYTES",
    "MAX_SCOPE_ENTRIES",
    "AgentMemoryCredentialError",
    "AgentMemoryCredentialStore",
    "AgentMemoryCredentialStoreConfig",
    "CredentialBinding",
    "MemoryCredentialLookup",
    "SealedCredentialBlob",
    "SealedCredentialError",
    "ServedScope",
    "build_credential_aad",
    "open_memory_credential",
    "parse_credential_key",
    "parse_memory_credentials",
    "parse_served_scopes",
    "resolve_served_scope",
    "seal_memory_credential",
    "validate_key_id",
]
