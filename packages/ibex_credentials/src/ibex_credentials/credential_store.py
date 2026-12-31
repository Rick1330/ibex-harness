"""Shared async DB resolver for sealed per-agent memory credentials (ADR-0108).

The context assembly service resolves a per-(org, agent) memory credential from
``ibex_core.lookup_agent_memory_credential`` (a SECURITY DEFINER function owned
by ``ibex_service``) using its ``ibex_context`` capability login, unwraps the
DEK, and opens the sealed PAT with the configured master key.

The store never logs the DSN, key, DEK, ciphertext, or token. Every runtime
failure raises :class:`AgentMemoryCredentialError` with a constant message and
no chained cause, so asyncpg and cryptography exceptions cannot leak
connection or secret material to callers.

The DSN is normalized and validated at construction through the shared
``ibex_async_db.parse_async_database_url`` parser so libpq SSL query parameters
(``sslmode`` and TLS material) are translated into asyncpg connect arguments
with the same TLS parity as the rest of the Python services. Only the
normalized cache URL and connect arguments are retained; the raw DSN is not.

No cross-request token cache exists: each ``resolve`` call issues one lookup
query and one decrypt. Pool creation is lazy and guarded by an ``asyncio.Lock``.
"""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import asyncpg
from ibex_async_db import AsyncDatabaseTarget, parse_async_database_url

from ibex_credentials.sealed import (
    CredentialBinding,
    SealedCredentialBlob,
    open_memory_credential,
    parse_credential_key,
    validate_key_id,
)

GENERIC_CREDENTIAL_ERROR = (
    "memory credential unavailable for the requested org and agent"
)
OWNER_LOGIN = "ibex"

_DSN_ERROR = (
    "memory credential database URL must be a postgres://, postgresql://, "
    "or postgresql+asyncpg:// URL"
)
_ACCEPTED_DSN_SCHEMES = frozenset({"postgres", "postgresql", "postgresql+asyncpg"})
_EXPECTED_LOGIN_ERROR = "expected_login must be non-empty"
_SERVICE_LABEL_ERROR = "service_label must be non-empty"
_TIMEOUT_ERROR = "lookup_timeout_s must be finite and > 0"
_LOGIN_PROBE_SQL = """
    SELECT current_user, session_user,
           COALESCE((SELECT rolsuper FROM pg_roles WHERE rolname = current_user), true),
           COALESCE((SELECT rolsuper FROM pg_roles WHERE rolname = session_user), true)"""
_LOOKUP_SQL = """
    SELECT token_id, token_prefix, key_id, wrapped_dek, ciphertext
      FROM ibex_core.lookup_agent_memory_credential($1::uuid, $2::uuid)"""


class AgentMemoryCredentialError(RuntimeError):
    """Opaque credential resolution failure (constant, secret-free message)."""

    def __init__(self, message: str = GENERIC_CREDENTIAL_ERROR) -> None:
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class AgentMemoryCredentialStoreConfig:
    """Constructor inputs for :class:`AgentMemoryCredentialStore`.

    The DSN and raw key are excluded from ``repr`` so configuration objects can
    never render secret material.
    """

    dsn: str = field(repr=False)
    key: str = field(repr=False)
    expected_login: str
    service_label: str
    key_id: str = "v1"
    lookup_timeout_s: float = 0.25


@dataclass(frozen=True, slots=True)
class _LoginFacts:
    """The login identity the probe read back from PostgreSQL."""

    current: object
    session: object
    current_super: bool
    session_super: bool
    expected_login: str
    service_label: str


def _dsn_text(dsn: object) -> str:
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError(_DSN_ERROR)
    return dsn.strip()


def _parse_dsn_target(raw: str) -> AsyncDatabaseTarget:
    try:
        parsed = urlsplit(raw)
        if parsed.scheme not in _ACCEPTED_DSN_SCHEMES or not parsed.hostname:
            raise ValueError(_DSN_ERROR)
        return parse_async_database_url(raw)
    except (ValueError, OSError):
        raise ValueError(_DSN_ERROR) from None


def _direct_asyncpg_url(url: str) -> str:
    prefix = "postgresql+asyncpg://"
    if url.startswith(prefix):
        return "postgresql://" + url[len(prefix) :]
    return url


def _validate_dsn(dsn: object) -> tuple[str, dict[str, object]]:
    """Normalize a DSN to the direct-asyncpg URL and connect arguments.

    Raises the constant ``_DSN_ERROR`` for every invalid input, including
    parser rejections (bad sslmode, remote prefer, sslcrl), so the DSN never
    appears in the exception.
    """
    target = _parse_dsn_target(_dsn_text(dsn))
    return _direct_asyncpg_url(target.url), dict(target.connect_args)


def _validate_expected_login(expected_login: object) -> str:
    if not isinstance(expected_login, str) or not expected_login.strip():
        raise ValueError(_EXPECTED_LOGIN_ERROR)
    return expected_login


def _validate_service_label(service_label: object) -> str:
    if not isinstance(service_label, str) or not service_label.strip():
        raise ValueError(_SERVICE_LABEL_ERROR)
    return service_label


def _validate_timeout(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(_TIMEOUT_ERROR)  # noqa: TRY004 - constructor contract is ValueError
    timeout = float(value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_TIMEOUT_ERROR)
    return timeout


class AgentMemoryCredentialStore:
    """Async resolver for sealed per-(org, agent) memory credentials.

    ``key`` is parsed immediately and only the derived key bytes are retained;
    the raw string is never stored. The DSN is kept privately for the pool and
    never logged or included in exceptions. ``start()`` creates the pool and
    asserts the capability login; ``resolve()`` lazily starts the pool when it
    was not started explicitly.
    """

    __slots__ = (
        "_closing",
        "_connect_args",
        "_dsn",
        "_expected_login",
        "_key",
        "_key_id",
        "_lookup_timeout_s",
        "_pool",
        "_service_label",
        "_start_lock",
    )

    def __init__(self, config: AgentMemoryCredentialStoreConfig) -> None:
        self._dsn, self._connect_args = _validate_dsn(config.dsn)
        self._key = parse_credential_key(config.key)
        self._key_id = validate_key_id(config.key_id)
        self._expected_login = _validate_expected_login(config.expected_login)
        self._service_label = _validate_service_label(config.service_label)
        self._lookup_timeout_s = _validate_timeout(config.lookup_timeout_s)
        self._pool: Any | None = None
        self._start_lock = asyncio.Lock()
        self._closing = False

    def __repr__(self) -> str:
        """Represent without the DSN, key, or any credential material."""
        return f"AgentMemoryCredentialStore(service_label={self._service_label!r})"

    @property
    def started(self) -> bool:
        """Whether the pool has been created and the login asserted."""
        return self._pool is not None

    async def start(self) -> None:
        """Create the pool and assert the capability login (startup only)."""
        async with self._start_lock:
            try:
                await asyncio.wait_for(
                    self._start_locked(), timeout=self._lookup_timeout_s
                )
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                raise AgentMemoryCredentialError() from None

    async def close(self) -> None:
        """Close the pool; safe to call more than once."""
        async with self._start_lock:
            self._closing = True
            pool = self._pool
            self._pool = None
        if pool is not None:
            await pool.close()

    async def resolve(self, org_id: UUID, agent_id: UUID) -> str:
        """Resolve and open the token for ``(org_id, agent_id)``.

        Runs the lazy start, one lookup query, and one decrypt inside the
        lookup timeout. ``CancelledError`` propagates; every other failure is
        collapsed to the constant :class:`AgentMemoryCredentialError` with no
        chained cause.
        """
        try:
            return await asyncio.wait_for(
                self._resolve_with_lazy_start(org_id, agent_id),
                timeout=self._lookup_timeout_s,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - collapse every failure to one opaque error
            raise AgentMemoryCredentialError() from None

    async def _resolve_with_lazy_start(self, org_id: UUID, agent_id: UUID) -> str:
        if self._pool is None:
            async with self._start_lock:
                await self._start_locked()
        return await self._lookup_and_open(org_id, agent_id)

    def _start_required(self) -> bool:
        if self._pool is not None:
            return False
        if self._closing:
            raise AgentMemoryCredentialError()
        return True

    async def _create_pool(self) -> Any:
        return await asyncpg.create_pool(
            dsn=self._dsn,
            min_size=1,
            max_size=4,
            timeout=self._lookup_timeout_s,
            **self._connect_args,
        )

    async def _start_locked(self) -> None:
        if not self._start_required():
            return
        pool: Any | None = None
        try:
            pool = await self._create_pool()
            await self._assert_capability_login(pool)
        except (asyncio.CancelledError, AgentMemoryCredentialError):
            await _close_quietly(pool, self._lookup_timeout_s)
            raise
        except Exception:  # noqa: BLE001 - never chain a DSN-bearing error
            await _close_quietly(pool, self._lookup_timeout_s)
            raise AgentMemoryCredentialError() from None
        self._pool = pool

    async def _query_row(self, pool: Any, query: str, *args: object) -> Any:
        """Run one bounded query and release its connection within the budget."""
        timeout = self._lookup_timeout_s
        conn = await asyncio.wait_for(pool.acquire(), timeout=timeout)
        try:
            return await conn.fetchrow(query, *args)
        finally:
            await _release_quietly(pool, conn, timeout)

    async def _assert_capability_login(self, pool: Any) -> None:
        row = await self._query_row(pool, _LOGIN_PROBE_SQL)
        current, session, current_super, session_super = _login_row_values(row)
        violation = _login_violation(
            _LoginFacts(
                current=current,
                session=session,
                current_super=bool(current_super),
                session_super=bool(session_super),
                expected_login=self._expected_login,
                service_label=self._service_label,
            )
        )
        if violation is not None:
            raise AgentMemoryCredentialError(violation)

    async def _lookup_and_open(self, org_id: UUID, agent_id: UUID) -> str:
        _require_uuid_pair(org_id, agent_id)
        row = await self._fetch_lookup_row(org_id, agent_id)
        if row is None:
            raise AgentMemoryCredentialError()
        return self._open_lookup_row(row, org_id, agent_id)

    async def _fetch_lookup_row(self, org_id: UUID, agent_id: UUID) -> Any:
        pool = self._pool
        if pool is None:
            raise AgentMemoryCredentialError()
        return await self._query_row(pool, _LOOKUP_SQL, org_id, agent_id)

    def _open_lookup_row(self, row: Any, org_id: UUID, agent_id: UUID) -> str:
        key_id, binding, blob = _row_credential(row, org_id, agent_id)
        if key_id != self._key_id:
            raise AgentMemoryCredentialError()
        return open_memory_credential(self._key, binding, blob)


def _require_uuid_pair(org_id: object, agent_id: object) -> None:
    if not isinstance(org_id, UUID) or not isinstance(agent_id, UUID):
        raise ValueError("org_id and agent_id must be UUIDs")  # noqa: TRY004


def _row_credential(
    row: Any, org_id: UUID, agent_id: UUID
) -> tuple[str, CredentialBinding, SealedCredentialBlob]:
    token_id = _row_field(row, "token_id", 0)
    token_prefix = _row_field(row, "token_prefix", 1)
    key_id = _row_field(row, "key_id", 2)
    wrapped_dek = _row_field(row, "wrapped_dek", 3)
    ciphertext = _row_field(row, "ciphertext", 4)
    binding = CredentialBinding(
        key_id=str(key_id),
        token_id=str(token_id),
        org_id=str(org_id),
        agent_id=str(agent_id),
        token_prefix=token_prefix,
    )
    blob = SealedCredentialBlob(wrapped_dek=wrapped_dek, ciphertext=ciphertext)
    return str(key_id), binding, blob


def _login_row_values(row: Any) -> tuple[str, str, bool, bool]:
    if row is None:
        raise AgentMemoryCredentialError()
    return (
        row[0],
        row[1],
        bool(row[2]),
        bool(row[3]),
    )


def _login_violation(facts: _LoginFacts) -> str | None:
    if facts.current == OWNER_LOGIN or facts.session == OWNER_LOGIN:
        return (
            f"{facts.service_label}: connection login is {OWNER_LOGIN!r}, the owner login; "
            f"{facts.service_label} must connect as the {facts.expected_login!r} capability login, "
            "never the RLS-bypassing owner"
        )
    if facts.current_super or facts.session_super:
        return (
            f"{facts.service_label}: connection login is a superuser; "
            f"{facts.service_label} must connect as the non-superuser {facts.expected_login!r} "
            "capability login"
        )
    if facts.current != facts.expected_login:
        return (
            f"{facts.service_label}: connection login does not match the "
            f"{facts.expected_login!r} capability login"
        )
    return None


def _row_field(row: Any, name: str, index: int) -> Any:
    if isinstance(row, dict):
        return row[name]
    try:
        return row[name]
    except (KeyError, TypeError, IndexError):
        return row[index]


async def _release_quietly(pool: Any, conn: Any, timeout: float) -> None:
    """Release a pooled connection, abandoning a stalled release at the bound.

    asyncpg shields connection release internally, so a connection whose
    release outlives the lookup budget is still returned or closed by the pool.
    """
    try:
        await asyncio.wait_for(
            pool.release(conn, timeout=timeout), timeout=timeout
        )
    except TimeoutError:
        return


async def _close_quietly(pool: Any | None, timeout: float | None = None) -> None:
    if pool is None:
        return
    try:
        close = pool.close()
        if timeout is None:
            await close
        else:
            await asyncio.wait_for(close, timeout=timeout)
    except Exception:  # noqa: BLE001 - startup failure already overrides
        return


__all__ = [
    "GENERIC_CREDENTIAL_ERROR",
    "OWNER_LOGIN",
    "AgentMemoryCredentialError",
    "AgentMemoryCredentialStore",
    "AgentMemoryCredentialStoreConfig",
]
