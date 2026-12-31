"""DB-source memory credential resolver, client, and runtime wiring tests."""

from __future__ import annotations

import asyncio
import json
import logging
from uuid import uuid4

import pytest
from ibex_credentials import (
    GENERIC_CREDENTIAL_ERROR,
    AgentMemoryCredentialError,
    AgentMemoryCredentialStore,
)
from memory_credentials_db_support import (
    SERVICE_TOKEN,
    FakeMemory,
    FakeStore,
    SlowStore,
    db_client,
    db_settings,
    pair,
    pat,
)
from pydantic import SecretStr

from app.clients.memory import (
    CREDENTIAL_SOURCE_DB,
    ORG_HEADER,
    HotMemoriesRequest,
    MemoryCredentialUnavailable,
    MemoryHttpClient,
    MemoryHttpConfig,
    SearchMemoriesRequest,
    _forbidden_token,
    _resolution_budget_s,
)
from app.clients.memory_credentials import ServedScope
from app.retrieval import (
    MEMORY_CREDENTIAL_UNAVAILABLE,
    ParallelRetriever,
    RetrievalRequest,
)
from app.server import AssemblyRuntime, build_runtime_from_settings

# --------------------------------------------------------------------------- #
# Resolver / client tests with fake store injection
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_db_client_resolves_exact_token_for_pair() -> None:
    org, agent = uuid4(), uuid4()
    token = pat("a")
    store = FakeStore({(org, agent): token})
    client, requests, http = db_client(store)
    try:
        assert await client.get_hot_memories(
            HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0)
        ) == []
        assert await client.search_memories(
            SearchMemoriesRequest(
                org_id=org, agent_id=agent, query="q", timeout_seconds=1.0
            )
        ) == []
    finally:
        await http.aclose()
    assert store.calls == [(org, agent), (org, agent)]
    assert [r.headers.get("Authorization") for r in requests] == [
        f"Bearer {token}",
        f"Bearer {token}",
    ]
    assert [r.headers.get(ORG_HEADER) for r in requests] == [str(org), str(org)]


@pytest.mark.asyncio
async def test_db_client_miss_maps_to_unavailable_before_http() -> None:
    org, agent, other_agent = uuid4(), uuid4(), uuid4()
    store = FakeStore({(org, agent): pat("a")})
    client, requests, http = db_client(store)
    try:
        with pytest.raises(MemoryCredentialUnavailable) as exc_info:
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org, agent_id=other_agent, timeout_seconds=1.0)
            )
    finally:
        await http.aclose()
    assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
    assert requests == []
    assert store.calls == [(org, other_agent)]


@pytest.mark.asyncio
async def test_db_client_store_error_maps_to_unavailable_without_leak(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org, agent = uuid4(), uuid4()
    token = pat("s")
    store = FakeStore(error=AgentMemoryCredentialError())
    client, requests, http = db_client(store)
    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(
            MemoryCredentialUnavailable
        ) as exc_info:
            await client.search_memories(
                SearchMemoriesRequest(
                    org_id=org, agent_id=agent, query="q", timeout_seconds=1.0
                )
            )
    finally:
        await http.aclose()
    assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
    assert exc_info.value.__cause__ is None
    assert requests == []
    assert token not in caplog.text


@pytest.mark.asyncio
async def test_db_client_scope_is_checked_before_store() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    store = FakeStore({(org_a, agent_a): pat("a"), (org_b, agent_b): pat("b")})
    scope = ServedScope.from_pairs([(org_a, agent_a)])
    client, requests, http = db_client(store, scope=scope)
    try:
        with pytest.raises(MemoryCredentialUnavailable) as exc_info:
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org_b, agent_id=agent_b, timeout_seconds=1.0)
            )
        assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
        assert store.calls == []
        assert requests == []
        assert await client.get_hot_memories(
            HotMemoriesRequest(org_id=org_a, agent_id=agent_a, timeout_seconds=1.0)
        ) == []
        assert store.calls == [(org_a, agent_a)]
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_db_client_resolution_is_bounded_by_branch_timeout() -> None:
    org, agent = uuid4(), uuid4()
    store = SlowStore(delay=1.0)
    client, requests, http = db_client(store)
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        with pytest.raises(MemoryCredentialUnavailable) as exc_info:
            await client.get_hot_memories(
                HotMemoriesRequest(
                    org_id=org, agent_id=agent, timeout_seconds=0.02
                )
            )
    finally:
        await http.aclose()
    elapsed = loop.time() - started
    assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
    assert exc_info.value.__cause__ is None
    assert elapsed < 0.5
    assert store.calls == 1
    assert requests == []


@pytest.mark.asyncio
async def test_db_retrieval_timeout_maps_to_credential_unavailable() -> None:
    org, agent = uuid4(), uuid4()
    store = SlowStore(delay=1.0)
    client, requests, http = db_client(store)
    settings = db_settings(
        grpc_service_token=SecretStr(SERVICE_TOKEN),
        hot_timeout_ms=20.0,
        cold_timeout_ms=20.0,
        timeout_ms=50.0,
        deadline_ms=50.0,
    )
    retriever = ParallelRetriever(settings=settings, memory=client)
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        result = await retriever.retrieve(
            RetrievalRequest(
                org_id=org,
                agent_id=agent,
                query="q",
                model="gpt-4o-mini",
                recent_messages=[],
            )
        )
    finally:
        await http.aclose()
    elapsed = loop.time() - started
    assert elapsed < 0.5
    assert requests == []
    assert result.hot_outcome.status == "error"
    assert result.hot_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE
    assert result.cold_outcome.status == "error"
    assert result.cold_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE


@pytest.mark.asyncio
async def test_db_client_rejects_resolved_caller_token_generic() -> None:
    org, agent = uuid4(), uuid4()
    store = FakeStore({(org, agent): SERVICE_TOKEN})
    client, requests, http = db_client(
        store, forbidden_tokens=(SERVICE_TOKEN,)
    )
    try:
        with pytest.raises(MemoryCredentialUnavailable) as exc_info:
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0)
            )
    finally:
        await http.aclose()
    assert str(exc_info.value) == GENERIC_CREDENTIAL_ERROR
    assert exc_info.value.__cause__ is None
    assert SERVICE_TOKEN not in str(exc_info.value)
    assert requests == []


@pytest.mark.asyncio
async def test_db_client_allows_non_caller_token_with_forbidden_set() -> None:
    org, agent = uuid4(), uuid4()
    token = pat("a")
    store = FakeStore({(org, agent): token})
    client, requests, http = db_client(
        store, forbidden_tokens=(SERVICE_TOKEN,)
    )
    try:
        assert await client.get_hot_memories(
            HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0)
        ) == []
    finally:
        await http.aclose()
    assert len(requests) == 1
    assert requests[0].headers.get("Authorization") == f"Bearer {token}"


def test_db_client_requires_store_and_refuses_env_values() -> None:
    with pytest.raises(ValueError, match="credential_store"):
        MemoryHttpClient(
            MemoryHttpConfig(
                base_url="http://memory.example",
                credential_source=CREDENTIAL_SOURCE_DB,
            )
        )
    with pytest.raises(ValueError, match="refused"):
        MemoryHttpClient(
            MemoryHttpConfig(
                base_url="http://memory.example",
                token=pat("t"),
                credential_source=CREDENTIAL_SOURCE_DB,
                credential_store=FakeStore(),
            )
        )
    with pytest.raises(ValueError, match="memory_credential_source"):
        MemoryHttpClient(
            MemoryHttpConfig(
                base_url="http://memory.example",
                token="t",
                credential_source="other",
            )
        )


@pytest.mark.asyncio
async def test_db_retrieval_branch_maps_error_to_credential_unavailable() -> None:
    org, agent = uuid4(), uuid4()
    store = FakeStore(error=AgentMemoryCredentialError())
    client, requests, http = db_client(store)
    settings = db_settings(grpc_service_token=SecretStr("x" * 40))
    retriever = ParallelRetriever(settings=settings, memory=client)
    try:
        result = await retriever.retrieve(
            RetrievalRequest(
                org_id=org, agent_id=agent, query="q", model="gpt-4o-mini", recent_messages=[]
            )
        )
    finally:
        await http.aclose()
    assert requests == []
    assert result.hot_outcome.status == "error"
    assert result.hot_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE
    assert result.cold_outcome.status == "error"
    assert result.cold_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE


# --------------------------------------------------------------------------- #
# Build/wiring/runtime lifecycle tests
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_build_runtime_db_wires_unstarted_store_and_scope() -> None:
    org, agent = uuid4(), uuid4()
    settings = db_settings(served_scopes=json.dumps([pair(org, agent)]))
    runtime = build_runtime_from_settings(settings)
    try:
        assert isinstance(runtime.credential_store, AgentMemoryCredentialStore)
        assert runtime.credential_store.started is False
        assert runtime.memory._config.credential_source == CREDENTIAL_SOURCE_DB
        assert runtime.memory._config.credential_store is runtime.credential_store
        assert runtime.memory._config.token == ""
        assert not runtime.memory._config.credentials
        assert runtime.memory._config.forbidden_tokens == (SERVICE_TOKEN,)
        assert SERVICE_TOKEN not in repr(runtime.memory._config)
        assert runtime.memory._scope is not None
        assert runtime.memory._scope.allows(org, agent)
        assert not runtime.memory._scope.allows(uuid4(), uuid4())
    finally:
        await runtime.aclose()


def test_build_runtime_db_refuses_bad_config() -> None:
    with pytest.raises(ValueError, match="IBEX_CONTEXT_DATABASE_URL"):
        build_runtime_from_settings(db_settings(database_url=SecretStr("")))
    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY"):
        build_runtime_from_settings(
            db_settings(memory_credential_key=SecretStr("bad"))
        )
    with pytest.raises(ValueError, match="IBEX_CONTEXT_MEMORY_API_TOKEN"):
        build_runtime_from_settings(
            db_settings(memory_api_token=SecretStr(pat("l")))
        )


@pytest.mark.asyncio
async def test_runtime_start_and_aclose_own_credential_store() -> None:
    store = FakeStore()
    runtime = AssemblyRuntime(
        assembler=object(),  # type: ignore[arg-type]
        memory=FakeMemory(),  # type: ignore[arg-type]
        redis_client=None,
        credential_store=store,
    )
    await runtime.start()
    assert store.started == 1
    await runtime.aclose()
    assert store.closed == 1


class _OrderStore:
    def __init__(self, order: list[str]) -> None:
        self.order = order

    async def start(self) -> None:
        self.order.append("store_start")

    async def close(self) -> None:
        self.order.append("store_close")


class _FakeServer:
    def __init__(self, order: list[str]) -> None:
        self._term = asyncio.Event()
        self._order = order

    async def start(self) -> None:
        self._order.append("server_start")

    async def wait_for_termination(self) -> None:
        await self._term.wait()
        self._order.append("server_wait")

    async def stop(self, grace: float | None = None) -> None:
        del grace
        self._order.append("server_stop")
        self._term.set()


class _FailingStore:
    def __init__(self) -> None:
        self.closed = 0

    async def start(self) -> None:
        raise AgentMemoryCredentialError("context: capability login refused")

    async def close(self) -> None:
        self.closed += 1


def _runtime_with(store: object, memory: FakeMemory | None = None) -> AssemblyRuntime:
    return AssemblyRuntime(
        assembler=object(),  # type: ignore[arg-type]
        memory=memory or FakeMemory(),  # type: ignore[arg-type]
        redis_client=None,
        credential_store=store,  # type: ignore[arg-type]
    )


def _install_serve_fakes(
    monkeypatch: pytest.MonkeyPatch,
    server_mod: object,
    runtime: AssemblyRuntime,
    server: _FakeServer,
) -> list[asyncio.Event]:
    shutdown_box: list[asyncio.Event] = []
    real_event = asyncio.Event

    def _tracking_event() -> asyncio.Event:
        event = real_event()
        shutdown_box.append(event)
        return event

    monkeypatch.setattr(server_mod, "build_runtime_from_settings", lambda cfg: runtime)
    monkeypatch.setattr(server_mod, "build_server", lambda *a, **k: (server, 9092))
    monkeypatch.setattr(server_mod.asyncio, "Event", _tracking_event)
    return shutdown_box


@pytest.mark.asyncio
async def test_serve_forever_starts_store_before_server_and_stops_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import server as server_mod

    order: list[str] = []
    runtime = _runtime_with(_OrderStore(order))
    server = _FakeServer(order)
    shutdown_box = _install_serve_fakes(monkeypatch, server_mod, runtime, server)
    serve_task = asyncio.create_task(server_mod.serve_forever(db_settings()))
    for _ in range(50):
        if shutdown_box:
            break
        await asyncio.sleep(0.01)
    shutdown_box[0].set()
    await serve_task
    assert order.index("store_start") < order.index("server_start")
    assert order.index("server_stop") < order.index("store_close")


@pytest.mark.asyncio
async def test_serve_forever_fails_closed_when_store_start_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import server as server_mod

    failing_store = _FailingStore()
    memory = FakeMemory()
    failing_runtime = _runtime_with(failing_store, memory)
    server_called: list[bool] = []
    monkeypatch.setattr(
        server_mod,
        "build_runtime_from_settings",
        lambda cfg: failing_runtime,
    )
    monkeypatch.setattr(
        server_mod,
        "build_server",
        lambda *a, **k: server_called.append(True) or (_FakeServer([]), 9092),
    )
    with pytest.raises(AgentMemoryCredentialError, match="capability login"):
        await server_mod.serve_forever(db_settings())
    assert server_called == []
    assert memory.closed == 1
    assert failing_store.closed == 1


def test_resolution_budget_clamps_nonpositive_and_nonfinite() -> None:
    for value in (0.0, -1.0, float("nan"), float("inf")):
        assert _resolution_budget_s(value) == 0.0


def test_forbidden_token_rejects_unencodable_token() -> None:
    assert _forbidden_token("\ud800", ("context-token",)) is True
    assert _forbidden_token("plain", ()) is False


@pytest.mark.asyncio
async def test_db_client_rejects_blank_resolved_token_generic() -> None:
    org, agent = uuid4(), uuid4()
    store = FakeStore({(org, agent): ""})
    client, requests, http = db_client(store)
    try:
        with pytest.raises(MemoryCredentialUnavailable):
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0)
            )
        assert requests == []
    finally:
        await client.aclose()
        await http.aclose()
