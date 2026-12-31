"""Tests for the shared async sealed memory credential store (ADR-0108)."""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest

from ibex_credentials import (
    GENERIC_CREDENTIAL_ERROR,
    AgentMemoryCredentialError,
    AgentMemoryCredentialStore,
    AgentMemoryCredentialStoreConfig,
    CredentialBinding,
    seal_memory_credential,
)
from ibex_credentials import credential_store as store_module

KEY_BYTES = bytes(range(32))
KEY_B64 = base64.b64encode(KEY_BYTES).decode()
KEY_ID = "v1"
DSN = "postgresql://ibex_context:db-secret-password@db.example/ibex"
TOKEN_PREFIX = f"ibex_pat_{uuid4()}"
TOKEN = f"{TOKEN_PREFIX}_abcdefghijklmnop"
TOKEN_ID = uuid4()
ORG_ID = uuid4()
AGENT_ID = uuid4()


def _sealed() -> tuple[bytes, bytes]:
    return seal_memory_credential(
        KEY_BYTES,
        CredentialBinding(
            key_id=KEY_ID,
            token_id=str(TOKEN_ID),
            org_id=str(ORG_ID),
            agent_id=str(AGENT_ID),
            token_prefix=TOKEN_PREFIX,
        ),
        TOKEN,
    )


def _lookup_row(**overrides: object) -> dict[str, object]:
    wrapped_dek, ciphertext = _sealed()
    row: dict[str, object] = {
        "token_id": TOKEN_ID,
        "token_prefix": TOKEN_PREFIX,
        "key_id": KEY_ID,
        "wrapped_dek": wrapped_dek,
        "ciphertext": ciphertext,
    }
    row.update(overrides)
    return row


@dataclass(frozen=True)
class FakeConnectionSpec:
    lookup_row: Any = None
    login_row: tuple[object, ...] = ("ibex_context", "ibex_context", False, False)
    lookup_error: BaseException | None = None
    login_error: BaseException | None = None
    lookup_delay: float = 0.0
    login_delay: float = 0.0
    cancel_lookup: bool = False


class FakeConnection:
    def __init__(self, spec: FakeConnectionSpec | None = None) -> None:
        values = spec or FakeConnectionSpec()
        self.lookup_row = values.lookup_row
        self.login_row = values.login_row
        self.lookup_error = values.lookup_error
        self.login_error = values.login_error
        self.lookup_delay = values.lookup_delay
        self.login_delay = values.login_delay
        self.cancel_lookup = values.cancel_lookup
        self.queries: list[tuple[str, tuple[object, ...]]] = []

    async def fetchrow(self, sql: str, *args: object) -> Any:
        self.queries.append((sql, args))
        if "current_user" in sql:
            return await self._login_row()
        return await self._lookup_row()

    async def _login_row(self) -> Any:
        if self.login_delay:
            await asyncio.sleep(self.login_delay)
        if self.login_error is not None:
            raise self.login_error
        return self.login_row

    async def _lookup_row(self) -> Any:
        if self.cancel_lookup:
            raise asyncio.CancelledError()
        if self.lookup_delay:
            await asyncio.sleep(self.lookup_delay)
        if self.lookup_error is not None:
            raise self.lookup_error
        return self.lookup_row


class FakePool:
    def __init__(
        self,
        conn: FakeConnection,
        *,
        release_delay: float = 0.0,
        close_delay: float = 0.0,
    ) -> None:
        self.conn = conn
        self.closed = 0
        self.releases = 0
        self.release_timeouts: list[float | None] = []
        self.release_delay = release_delay
        self.close_delay = close_delay

    async def acquire(self, *, timeout: float | None = None) -> FakeConnection:
        del timeout
        return self.conn

    async def release(self, conn: FakeConnection, *, timeout: float | None = None) -> None:
        assert conn is self.conn
        self.releases += 1
        self.release_timeouts.append(timeout)
        if self.release_delay:
            await asyncio.sleep(self.release_delay)

    async def close(self) -> None:
        if self.close_delay:
            await asyncio.sleep(self.close_delay)
        self.closed += 1


def _patch_create_pool(
    monkeypatch: pytest.MonkeyPatch,
    *,
    pool: FakePool | None = None,
    error: BaseException | None = None,
) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []

    async def fake_create_pool(**kwargs: object) -> FakePool:
        calls.append(kwargs)
        if error is not None:
            raise error
        assert pool is not None
        return pool

    monkeypatch.setattr(store_module.asyncpg, "create_pool", fake_create_pool)
    return calls


def _store(**overrides: object) -> AgentMemoryCredentialStore:
    values: dict[str, object] = {
        "dsn": DSN,
        "key": KEY_B64,
        "key_id": KEY_ID,
        "expected_login": "ibex_context",
        "service_label": "context",
        "lookup_timeout_s": 0.25,
    }
    values.update(overrides)
    return AgentMemoryCredentialStore(
        AgentMemoryCredentialStoreConfig(**values)  # type: ignore[arg-type]
    )


def _assert_generic_error(exc_info: pytest.ExceptionInfo[AgentMemoryCredentialError]) -> None:
    assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
    assert exc_info.value.__cause__ is None
    rendered = f"{exc_info.value!r} {exc_info.value}"
    for secret in (TOKEN, KEY_B64, KEY_BYTES.hex(), DSN, "db-secret-password"):
        assert secret not in rendered
    assert "ibex_pat_" not in rendered


@pytest.mark.asyncio
async def test_resolve_lazy_starts_decrypts_and_does_not_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row()))
    pool = FakePool(conn)
    create_calls = _patch_create_pool(monkeypatch, pool=pool)
    store = _store()

    assert store.started is False
    assert await store.resolve(ORG_ID, AGENT_ID) == TOKEN
    assert store.started is True
    assert len(create_calls) == 1
    assert create_calls[0]["dsn"] == DSN
    assert create_calls[0]["min_size"] == 1
    assert create_calls[0]["max_size"] == 4
    assert create_calls[0]["timeout"] == 0.25
    assert "ssl" not in create_calls[0]

    lookup_queries = [(sql, args) for sql, args in conn.queries if "lookup_agent" in sql]
    assert len(lookup_queries) == 1
    assert lookup_queries[0][1] == (ORG_ID, AGENT_ID)
    assert "$1::uuid" in lookup_queries[0][0]

    # Second resolve issues a second lookup query and reuses the pool.
    assert await store.resolve(ORG_ID, AGENT_ID) == TOKEN
    assert len(create_calls) == 1
    lookup_queries = [(sql, args) for sql, args in conn.queries if "lookup_agent" in sql]
    assert len(lookup_queries) == 2
    login_queries = [(sql, args) for sql, args in conn.queries if "current_user" in sql]
    assert len(login_queries) == 1

    await store.close()
    await store.close()
    assert pool.closed == 1
    assert store.started is False


@pytest.mark.asyncio
async def test_explicit_start_asserts_login_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row()))
    pool = FakePool(conn)
    create_calls = _patch_create_pool(monkeypatch, pool=pool)
    store = _store()

    await store.start()
    assert store.started is True
    assert len(create_calls) == 1
    assert len(conn.queries) == 1
    assert "current_user" in conn.queries[0][0]
    await store.start()
    assert len(create_calls) == 1
    assert len(conn.queries) == 1
    assert await store.resolve(ORG_ID, AGENT_ID) == TOKEN


@pytest.mark.asyncio
async def test_resolve_tuple_row_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapped, ciphertext = _sealed()
    row = (TOKEN_ID, TOKEN_PREFIX, KEY_ID, wrapped, ciphertext)
    conn = FakeConnection(FakeConnectionSpec(lookup_row=row))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    assert await _store().resolve(ORG_ID, AGENT_ID) == TOKEN


@pytest.mark.asyncio
async def test_miss_raises_generic_error(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=None))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_lookup_exception_is_collapsed_without_chaining(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError(f"query failed for {DSN} token={TOKEN}")
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(), lookup_error=error))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_key_id_mismatch_refused_without_key_ring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(key_id="v2")))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_tampered_ciphertext_is_generic_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = _lookup_row()
    ciphertext = bytearray(row["ciphertext"])  # type: ignore[arg-type]
    ciphertext[-1] ^= 0xFF
    row["ciphertext"] = bytes(ciphertext)
    conn = FakeConnection(FakeConnectionSpec(lookup_row=row))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_malformed_row_is_generic_error(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row={"token_id": TOKEN_ID}))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_lookup_timeout_is_generic_error(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(), lookup_delay=0.2))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store(lookup_timeout_s=0.01).resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)


@pytest.mark.asyncio
async def test_cancellation_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(), cancel_lookup=True))
    _patch_create_pool(monkeypatch, pool=FakePool(conn))
    with pytest.raises(asyncio.CancelledError):
        await _store().resolve(ORG_ID, AGENT_ID)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "login_row",
    [
        ("ibex", "ibex", False, False),
        ("ibex_context", "ibex", False, False),
        ("ibex_context", "ibex_context", True, False),
        ("ibex_context", "ibex_context", False, True),
        ("ibex_worker", "ibex_worker", False, False),
    ],
)
async def test_capability_login_failures_refuse_start(
    monkeypatch: pytest.MonkeyPatch,
    login_row: tuple[object, ...],
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(), login_row=login_row))
    pool = FakePool(conn)
    _patch_create_pool(monkeypatch, pool=pool)
    store = _store()
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await store.start()
    message = str(exc_info.value)
    assert "context" in message
    assert "ibex_context" in message
    assert DSN not in message
    assert "db-secret-password" not in message
    assert pool.closed == 1
    assert store.started is False


@pytest.mark.asyncio
async def test_lazy_start_capability_failure_is_generic_on_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(
        FakeConnectionSpec(
            lookup_row=_lookup_row(),
            login_row=("ibex", "ibex", False, False),
        )
    )
    pool = FakePool(conn)
    _patch_create_pool(monkeypatch, pool=pool)
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await _store().resolve(ORG_ID, AGENT_ID)
    _assert_generic_error(exc_info)
    assert pool.closed == 1


@pytest.mark.asyncio
async def test_explicit_start_probe_timeout_is_bounded_and_closes_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(login_delay=5.0))
    pool = FakePool(conn)
    _patch_create_pool(monkeypatch, pool=pool)
    store = _store(lookup_timeout_s=0.05)
    loop = asyncio.get_running_loop()
    started = loop.time()
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await store.start()
    assert loop.time() - started < 0.5
    _assert_generic_error(exc_info)
    assert pool.closed == 1
    assert store.started is False


@pytest.mark.asyncio
async def test_lookup_timeout_bounds_connection_release(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row(), lookup_delay=5.0))
    pool = FakePool(conn)
    _patch_create_pool(monkeypatch, pool=pool)
    store = _store(lookup_timeout_s=0.05)
    # Start with immediate releases so only the lookup's release is stalled;
    # that proves the lookup-specific cleanup is bounded, not the lazy start.
    await store.start()
    pool.release_delay = 5.0
    loop = asyncio.get_running_loop()
    started = loop.time()
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await store.resolve(ORG_ID, AGENT_ID)
    assert loop.time() - started < 0.5
    _assert_generic_error(exc_info)
    lookup_queries = [(sql, args) for sql, args in conn.queries if "lookup_agent" in sql]
    assert len(lookup_queries) == 1
    assert lookup_queries[0][1] == (ORG_ID, AGENT_ID)
    assert pool.releases == 2
    assert all(timeout == 0.05 for timeout in pool.release_timeouts)


@pytest.mark.asyncio
async def test_pool_creation_failure_is_generic_and_secret_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError(f"cannot connect to {DSN}")
    _patch_create_pool(monkeypatch, error=error)
    store = _store()
    with pytest.raises(AgentMemoryCredentialError) as exc_info:
        await store.start()
    assert exc_info.value.__cause__ is None
    assert DSN not in str(exc_info.value)
    assert "db-secret-password" not in str(exc_info.value)
    assert store.started is False


@pytest.mark.parametrize(
    "dsn",
    [
        "",
        "   ",
        "mysql://user:pass@host/db",
        "postgresql:///no-host",
        "postgresql+asyncpg:///no-host",
        "not-a-url",
    ],
)
def test_constructor_rejects_bad_dsn_without_echo(dsn: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        _store(dsn=dsn)
    message = str(exc_info.value)
    assert "postgres" in message
    if dsn.strip():
        assert dsn not in message


@pytest.mark.parametrize(
    ("dsn", "expected"),
    [
        (
            "postgres://ibex_context:db-secret-password@db.example/ibex",
            "postgresql://ibex_context:db-secret-password@db.example/ibex",
        ),
        (
            "postgresql+asyncpg://ibex_context:db-secret-password@db.example/ibex",
            "postgresql://ibex_context:db-secret-password@db.example/ibex",
        ),
    ],
)
@pytest.mark.asyncio
async def test_dsn_schemes_are_normalized_for_direct_asyncpg(
    monkeypatch: pytest.MonkeyPatch,
    dsn: str,
    expected: str,
) -> None:
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row()))
    create_calls = _patch_create_pool(monkeypatch, pool=FakePool(conn))
    store = _store(dsn=dsn)

    assert await store.resolve(ORG_ID, AGENT_ID) == TOKEN
    assert create_calls[0]["dsn"] == expected
    assert "ssl" not in create_calls[0]


@pytest.mark.asyncio
async def test_sslmode_require_maps_to_ssl_connect_arg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dsn = (
        "postgresql://ibex_context:db-secret-password@db.example/ibex"
        "?sslmode=require&application_name=ibex"
    )
    conn = FakeConnection(FakeConnectionSpec(lookup_row=_lookup_row()))
    create_calls = _patch_create_pool(monkeypatch, pool=FakePool(conn))
    store = _store(dsn=dsn)

    assert await store.resolve(ORG_ID, AGENT_ID) == TOKEN
    passed = create_calls[0]
    assert passed["dsn"] == (
        "postgresql://ibex_context:db-secret-password@db.example/ibex"
        "?application_name=ibex"
    )
    assert "sslmode" not in str(passed["dsn"])
    assert passed["ssl"] is True


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://user:db-secret-password@db.example/ibex?sslmode=weird",
        "postgresql://user:db-secret-password@db.example/ibex?sslmode=prefer",
        "postgresql://user:db-secret-password@db.example/ibex?sslcrl=/tmp/crl",
    ],
)
def test_constructor_rejects_invalid_ssl_dsn_without_echo(dsn: str) -> None:
    with pytest.raises(ValueError) as exc_info:
        _store(dsn=dsn)
    message = str(exc_info.value)
    assert message == store_module._DSN_ERROR
    assert dsn not in message
    assert "db-secret-password" not in message


def test_constructor_rejects_missing_tls_material_without_echo() -> None:
    missing = "/nonexistent/ibex-store-sslrootcert-internal-ca.pem"
    dsn = (
        "postgresql://user:db-secret-password@db.example/ibex"
        f"?sslmode=verify-full&sslrootcert={missing}"
    )
    with pytest.raises(ValueError) as exc_info:
        _store(dsn=dsn)
    assert str(exc_info.value) == store_module._DSN_ERROR
    assert missing not in str(exc_info.value)
    assert "db-secret-password" not in str(exc_info.value)


def test_constructor_validates_key_key_id_login_and_timeout() -> None:
    with pytest.raises(ValueError) as exc_info:
        _store(key="not-base64")
    assert "IBEX_MEMORY_CREDENTIAL_KEY" in str(exc_info.value)
    assert "not-base64" not in str(exc_info.value)

    with pytest.raises(ValueError) as exc_info:
        _store(key_id="BAD")
    assert "IBEX_MEMORY_CREDENTIAL_KEY_ID" in str(exc_info.value)
    assert "BAD" not in str(exc_info.value)

    for bad_login in ("", "   "):
        with pytest.raises(ValueError):
            _store(expected_login=bad_login)
    with pytest.raises(ValueError):
        _store(service_label="")
    for bad_timeout in (0, -1, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            _store(lookup_timeout_s=bad_timeout)


def test_repr_and_settings_do_not_expose_secret_material() -> None:
    store = _store()
    rendered = repr(store)
    assert rendered == "AgentMemoryCredentialStore(service_label='context')"
    for secret in (KEY_B64, DSN, "db-secret-password"):
        assert secret not in rendered
