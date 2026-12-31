"""Validate and wire the DB-source memory credential configuration (ADR-0108)."""

from __future__ import annotations

import math
from typing import Any
from urllib.parse import urlsplit

from ibex_async_db import parse_async_database_url
from ibex_credentials import (
    AgentMemoryCredentialStore,
    AgentMemoryCredentialStoreConfig,
)
from ibex_credentials.sealed import parse_credential_key, validate_key_id

from app.clients.memory import CREDENTIAL_SOURCE_ENV
from app.clients.memory_credentials import (
    MemoryCredentialLookup,
    resolve_served_scope,
)
from app.config import ContextSettings, validate_memory_credential_source
from app.grpc_auth import secret_value

_DB_DSN_ERROR = (
    "IBEX_CONTEXT_DATABASE_URL must be a non-empty postgres://, postgresql://, "
    "or postgresql+asyncpg:// URL"
)
_ACCEPTED_DSN_SCHEMES = frozenset({"postgres", "postgresql", "postgresql+asyncpg"})
_DB_TIMEOUT_ERROR = (
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS must be finite and > 0"
)
_DB_REFUSES_CREDENTIALS = (
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db refuses IBEX_CONTEXT_MEMORY_CREDENTIALS"
)
_DB_REFUSES_LEGACY_ENV = (
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE=db refuses IBEX_CONTEXT_MEMORY_API_TOKEN"
)
_DB_EXPECTED_LOGIN = "ibex_context"


def _credential_source(settings: ContextSettings) -> str:
    raw = getattr(settings, "memory_credential_source", CREDENTIAL_SOURCE_ENV)
    return validate_memory_credential_source(raw)


def _secret_text(settings: ContextSettings, name: str) -> str:
    return secret_value(getattr(settings, name, ""))


def _require_database_url_shape(text: str) -> None:
    parsed = urlsplit(text)
    if parsed.scheme not in _ACCEPTED_DSN_SCHEMES or not parsed.hostname:
        raise ValueError(_DB_DSN_ERROR)


def _parse_database_url(text: str) -> None:
    try:
        _require_database_url_shape(text)
        parse_async_database_url(text)
    except (ValueError, OSError):
        raise ValueError(_DB_DSN_ERROR) from None


def _require_database_url(raw: str) -> None:
    if not raw.strip():
        raise ValueError(_DB_DSN_ERROR)
    _parse_database_url(raw.strip())


def _db_lookup_timeout_s(settings: ContextSettings) -> float:
    raw = getattr(settings, "memory_credential_lookup_timeout_ms", 250.0)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(_DB_TIMEOUT_ERROR)  # noqa: TRY004 - consistent config ValueError
    timeout_ms = float(raw)
    if not math.isfinite(timeout_ms) or timeout_ms <= 0:
        raise ValueError(_DB_TIMEOUT_ERROR)
    return timeout_ms / 1000.0


def _validate_db_memory_config(settings: ContextSettings) -> None:
    """Validate the db credential source startup contract.

    Error messages name only environment variables; values (DSN, key, token,
    map, key id) are never echoed. Because the map and legacy token are refused
    outright there are no env tokens to collide with the caller token; a
    resolved ``ibex_context`` DB credential is still checked against the
    validated caller token and refused if equal. An unset served scope means
    unrestricted over active DB rows (the lookup function returns at most one
    active row per exact pair).
    """
    if _secret_text(settings, "memory_credentials").strip():
        raise ValueError(_DB_REFUSES_CREDENTIALS)
    if _secret_text(settings, "memory_api_token").strip():
        raise ValueError(_DB_REFUSES_LEGACY_ENV)
    _require_database_url(_secret_text(settings, "database_url"))
    parse_credential_key(_secret_text(settings, "memory_credential_key"))
    validate_key_id(getattr(settings, "memory_credential_key_id", "v1"))
    _db_lookup_timeout_s(settings)
    resolve_served_scope(
        getattr(settings, "served_scopes", "") or "",
        MemoryCredentialLookup.empty(),
    )


def _build_db_credential_runtime(
    settings: ContextSettings,
) -> tuple[AgentMemoryCredentialStore, Any]:
    _validate_db_memory_config(settings)
    scope = resolve_served_scope(
        getattr(settings, "served_scopes", "") or "",
        MemoryCredentialLookup.empty(),
    )
    store = AgentMemoryCredentialStore(
        config=AgentMemoryCredentialStoreConfig(
            dsn=_secret_text(settings, "database_url"),
            key=_secret_text(settings, "memory_credential_key"),
            key_id=getattr(settings, "memory_credential_key_id", "v1"),
            expected_login=_DB_EXPECTED_LOGIN,
            service_label="context",
            lookup_timeout_s=_db_lookup_timeout_s(settings),
        )
    )
    return store, scope
