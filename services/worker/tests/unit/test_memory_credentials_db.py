"""Worker DB-source memory credential config, resolver, and task tests (ADR-0108)."""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from typing import ClassVar
from uuid import UUID, uuid4

import httpx
import pytest
from ibex_credentials import (
    AgentMemoryCredentialError,
    AgentMemoryCredentialStoreConfig,
)
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.credentials.memory_credentials import (
    parse_memory_credentials,
    resolve_served_scope,
)
from app.extraction.batch import BatchRunResult
from app.extraction.memory_writer import (
    HttpMemoryWriter,
    MemoryCredentialUnavailable,
    MemoryHttpConfig,
    MemoryWriteRequest,
)
from app.extraction.schema import ExtractedMemory
from app.tasks import extraction as extraction_module
from app.tasks.extraction import extract_session_memories

_KEY_B64 = base64.b64encode(bytes(range(32))).decode()
_DSN = "postgresql://ibex_worker:db-secret-password@db.example/ibex"
_GENERIC = "memory credential unavailable for the requested org and agent"
_SOURCE_ALIASES = (
    "IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE",
    "POSTGRES_DSN",
    "IBEX_WORKER_DATABASE_URL",
    "IBEX_MEMORY_CREDENTIAL_KEY",
    "IBEX_MEMORY_CREDENTIAL_KEY_ID",
    "IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS",
    "IBEX_WORKER_MEMORY_CREDENTIALS",
    "IBEX_WORKER_MEMORY_API_TOKEN",
    "MEMORY_API_TOKEN",
    "IBEX_WORKER_SERVED_SCOPES",
)


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _pair(org_id: UUID, agent_id: UUID) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id)}


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _SOURCE_ALIASES:
        monkeypatch.delenv(name, raising=False)


def _db_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "memory_credential_source": "db",
        "database_url": _DSN,
        "memory_credential_key": SecretStr(_KEY_B64),
        "memory_credential_key_id": "v1",
        "memory_credential_lookup_timeout_ms": 250.0,
    }
    base.update(overrides)
    return Settings(**base)


# --------------------------------------------------------------------------- #
# Config tests
# --------------------------------------------------------------------------- #


def test_config_defaults_and_db_env_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(monkeypatch)
    settings = Settings()
    assert settings.memory_credential_source == "env"
    assert settings.memory_credential_key is None
    assert settings.memory_credential_key_id == "v1"
    assert settings.memory_credential_lookup_timeout_ms == 250.0

    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE", "db")
    monkeypatch.setenv("POSTGRES_DSN", _DSN)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY", _KEY_B64)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY_ID", "v2")
    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS", "500")
    settings = Settings()
    assert settings.memory_credential_source == "db"
    assert settings.database_url == _DSN
    assert settings.memory_credential_key is not None
    assert settings.memory_credential_key.get_secret_value() == _KEY_B64
    assert settings.memory_credential_key_id == "v2"
    assert settings.memory_credential_lookup_timeout_ms == 500.0
    rendered = repr(settings)
    assert _DSN not in rendered
    assert "db-secret-password" not in rendered
    assert _KEY_B64 not in rendered


def test_config_db_accepts_worker_database_url_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE", "db")
    monkeypatch.setenv("IBEX_WORKER_DATABASE_URL", _DSN)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY", _KEY_B64)
    assert Settings().database_url == _DSN


@pytest.mark.parametrize("value", ["", "ENV", "database", " env", "db "])
def test_config_rejects_unknown_credential_source(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE", value)
    with pytest.raises(ValidationError, match="IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE"):
        Settings()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "-inf"])
def test_config_rejects_bad_lookup_timeout(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    _clear_env(monkeypatch)
    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_SOURCE", "db")
    monkeypatch.setenv("POSTGRES_DSN", _DSN)
    monkeypatch.setenv("IBEX_MEMORY_CREDENTIAL_KEY", _KEY_B64)
    monkeypatch.setenv("IBEX_WORKER_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS", value)
    with pytest.raises(ValidationError):
        Settings()


def test_db_startup_accepts_minimal_and_explicit_scope() -> None:
    assert _db_settings().memory_credential_source == "db"
    scope = json.dumps([_pair(uuid4(), uuid4())])
    assert _db_settings(served_scopes=scope).served_scopes == scope


@pytest.mark.parametrize(
    ("raw", "want"),
    [(True, 1.0), ("500ms", 500.0), ("0.5s", 500.0), ("0.25", 0.25)],
)
def test_db_startup_parses_lookup_timeout_forms(raw: object, want: float) -> None:
    settings = _db_settings(memory_credential_lookup_timeout_ms=raw)
    assert settings.memory_credential_lookup_timeout_ms == want


@pytest.mark.parametrize("database_url", [None, "", "   "])
def test_db_startup_requires_database_url_without_echo(
    database_url: object,
) -> None:
    with pytest.raises(ValueError, match="POSTGRES_DSN or IBEX_WORKER_DATABASE_URL") as exc:
        _db_settings(database_url=database_url)
    message = str(exc.value)
    assert "db-secret-password" not in message


@pytest.mark.parametrize(
    "database_url",
    [
        _DSN,
        _DSN.replace("postgresql://", "postgres://", 1),
        _DSN.replace("postgresql://", "postgresql+asyncpg://", 1),
        f"{_DSN}?sslmode=require",
    ],
)
def test_db_startup_accepts_supported_dsn_forms(database_url: str) -> None:
    assert _db_settings(database_url=database_url).memory_credential_source == "db"


@pytest.mark.parametrize(
    "database_url",
    [
        "mysql://user:db-secret-password@host/db",
        "postgresql:///no-host",
        "postgresql+asyncpg:///no-host",
        "postgresql://[::1/db",
        f"{_DSN}?sslmode=weird",
        f"{_DSN}?sslmode=prefer",
        f"{_DSN}?sslcrl=/tmp/crl",
    ],
)
def test_db_startup_rejects_invalid_dsn_without_echo(database_url: str) -> None:
    with pytest.raises(
        ValueError, match="POSTGRES_DSN or IBEX_WORKER_DATABASE_URL"
    ) as exc:
        _db_settings(database_url=database_url)
    message = str(exc.value)
    assert database_url not in message
    assert "db-secret-password" not in message


def test_db_startup_rejects_missing_tls_material_without_echo() -> None:
    missing = "/nonexistent/ibex-worker-sslrootcert-internal-ca.pem"
    database_url = f"{_DSN}?sslmode=verify-full&sslrootcert={missing}"
    with pytest.raises(
        ValueError, match="POSTGRES_DSN or IBEX_WORKER_DATABASE_URL"
    ) as exc:
        _db_settings(database_url=database_url)
    message = str(exc.value)
    assert missing not in message
    assert "db-secret-password" not in message


def test_memory_http_config_and_writer_repr_exclude_secrets() -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("r")
    raw = json.dumps([{**_pair(org, agent), "token": token}])
    credentials = parse_memory_credentials(raw)
    scope = resolve_served_scope("", credentials)
    config = MemoryHttpConfig(
        base_url="http://memory.example",
        token=token,
        credentials=credentials,
        scope=scope,
    )
    rendered = repr(config)
    assert token not in rendered
    assert "ibex_pat_" not in rendered
    assert "memory.example" in rendered
    http = httpx.Client()
    try:
        writer = HttpMemoryWriter(config, client=http)
        assert token not in repr(writer)
    finally:
        http.close()


def test_db_startup_requires_valid_key_and_key_id_without_echo() -> None:
    bad_key = "not-a-valid-key-secret"
    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY") as exc:
        _db_settings(memory_credential_key=SecretStr(bad_key))
    assert bad_key not in str(exc.value)

    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY") as exc:
        _db_settings(memory_credential_key=None)
    assert str(exc.value)

    with pytest.raises(ValueError, match="IBEX_MEMORY_CREDENTIAL_KEY_ID") as exc:
        _db_settings(memory_credential_key_id="BAD")
    assert "BAD" not in str(exc.value)


def test_db_startup_refuses_env_credentials_and_legacy_token() -> None:
    token = _pat("e")
    raw = json.dumps([{**_pair(uuid4(), uuid4()), "token": token}])
    with pytest.raises(ValueError, match="IBEX_WORKER_MEMORY_CREDENTIALS") as exc:
        _db_settings(memory_credentials=SecretStr(raw))
    assert token not in str(exc.value)
    assert raw not in str(exc.value)

    with pytest.raises(ValueError, match="IBEX_WORKER_MEMORY_API_TOKEN") as exc:
        _db_settings(memory_api_token=SecretStr(token))
    assert token not in str(exc.value)

    # Blank/empty env values are not refused.
    assert (
        _db_settings(
            memory_credentials=SecretStr("  "), memory_api_token=SecretStr("  ")
        ).memory_credential_source
        == "db"
    )


@pytest.mark.parametrize("raw", ["[]", "not json"])
def test_db_startup_scope_parse_fails_closed(raw: str) -> None:
    with pytest.raises(ValueError, match="IBEX_WORKER_SERVED_SCOPES"):
        _db_settings(served_scopes=raw)


def test_env_source_unchanged_with_db_fields_and_credentials() -> None:
    org, agent, token = uuid4(), uuid4(), _pat("e")
    raw = json.dumps([{**_pair(org, agent), "token": token}])
    settings = Settings(
        memory_credential_source="env",
        memory_credentials=SecretStr(raw),
        database_url=None,
        memory_credential_key=None,
    )
    assert settings.memory_credential_source == "env"
    assert settings.served_scopes is None


# --------------------------------------------------------------------------- #
# Task wiring with a fake store
# --------------------------------------------------------------------------- #


class _FakeStore:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.started = 0
        self.closed = 0
        self.calls: list[tuple[UUID, UUID]] = []
        state = self._state
        state["instances"].append(self)

    _state: ClassVar[dict[str, object]] = {}

    async def start(self) -> None:
        self.started += 1
        state = self._state
        error = state.get("start_error")
        if isinstance(error, BaseException):
            raise error

    async def resolve(self, org_id: UUID, agent_id: UUID) -> str:
        self.calls.append((org_id, agent_id))
        state = self._state
        error = state.get("error")
        if isinstance(error, BaseException):
            raise error
        mapping: dict[tuple[UUID, UUID], str] = state["mapping"]  # type: ignore[assignment]
        token = mapping.get((org_id, agent_id))
        if token is None:
            raise AgentMemoryCredentialError()
        return token

    async def close(self) -> None:
        self.closed += 1


def _install_store(
    monkeypatch: pytest.MonkeyPatch,
    mapping: dict[tuple[UUID, UUID], str] | None = None,
    *,
    error: BaseException | None = None,
    start_error: BaseException | None = None,
) -> dict[str, object]:
    state: dict[str, object] = {
        "instances": [],
        "mapping": dict(mapping or {}),
        "error": error,
        "start_error": start_error,
    }

    class _BoundStore(_FakeStore):
        _state = state

    monkeypatch.setattr("app.tasks.extraction.AgentMemoryCredentialStore", _BoundStore)
    return state


@dataclass(frozen=True)
class _TaskSettingsSpec:
    source: str = "db"
    served_scopes: str | None = None
    base_url: str | None = "http://memory.example"
    database_url: str | None = _DSN
    key: SecretStr | None = None
    key_id: str = "v1"
    timeout_ms: float = 250.0


def _task_settings(spec: _TaskSettingsSpec | None = None) -> object:
    values = spec or _TaskSettingsSpec()
    scopes_value = values.served_scopes
    key_value = values.key if values.key is not None else SecretStr(_KEY_B64)
    database_url_value = values.database_url

    class _Settings:
        memory_base_url = values.base_url
        memory_api_token = None
        memory_credentials = None
        memory_credential_source = values.source
        memory_credential_key = key_value
        memory_credential_key_id = values.key_id
        memory_credential_lookup_timeout_ms = values.timeout_ms
        served_scopes = scopes_value
        database_url = database_url_value
        clickhouse_dsn = None

    return _Settings()


def _kwargs(org_id: UUID, agent_id: UUID, session_id: UUID | None = None) -> dict[str, object]:
    return {
        "org_id": str(org_id),
        "agent_id": str(agent_id),
        "session_id": str(session_id or uuid4()),
        "turns": [{"turn_index": 0, "role": "user", "content": "hello world xx"}],
    }


def _provider_spy(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    called = {"provider": 0, "engine": 0}

    def _provider() -> object:
        called["provider"] += 1
        return object()

    def _store(_settings: object) -> object:
        called["engine"] += 1
        raise ValueError("stop after writer")

    monkeypatch.setattr("app.tasks.extraction.load_active_extraction_provider", _provider)
    monkeypatch.setattr("app.tasks.extraction._require_session_store", _store)
    return called


def test_db_writer_requires_org_and_agent() -> None:
    settings = _task_settings(_TaskSettingsSpec())
    with pytest.raises(ValueError, match="org_id and agent_id are required"):
        extraction_module._memory_writer(settings)


def test_secret_value_handles_none_plain_and_secret() -> None:
    assert extraction_module._secret_value(None) == ""
    assert extraction_module._secret_value("plain-value") == "plain-value"
    assert extraction_module._secret_value(SecretStr("hidden-value")) == "hidden-value"


def test_db_task_blank_resolved_token_maps_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    state = _install_store(monkeypatch, {(org, agent): "   "})
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    called = _provider_spy(monkeypatch)
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org, agent))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert called == {"provider": 0, "engine": 0}
    assert state["instances"][0].closed == 1


def test_db_task_resolves_and_passes_store_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("a")
    state = _install_store(monkeypatch, {(org, agent): token})
    monkeypatch.setattr(
        "app.tasks.extraction.get_settings",
        lambda: _task_settings(_TaskSettingsSpec(timeout_ms=500.0)),
    )
    called = _provider_spy(monkeypatch)
    with pytest.raises(ValueError, match="stop after writer"):
        extract_session_memories.run(**_kwargs(org, agent))
    assert called == {"provider": 0, "engine": 1}
    instances = state["instances"]
    assert len(instances) == 1
    store = instances[0]
    assert set(store.kwargs) == {"config"}
    assert isinstance(store.kwargs["config"], AgentMemoryCredentialStoreConfig)
    assert store.kwargs["config"] == AgentMemoryCredentialStoreConfig(
        dsn=_DSN,
        key=_KEY_B64,
        key_id="v1",
        expected_login="ibex_worker",
        service_label="worker",
        lookup_timeout_s=0.5,
    )
    assert store.started == 1
    assert store.closed == 1
    assert store.calls == [(org, agent)]


def test_db_task_scope_checked_before_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token = _pat("a")
    state = _install_store(monkeypatch, {(org_b, agent_b): token})
    monkeypatch.setattr(
        "app.tasks.extraction.get_settings",
        lambda: _task_settings(
            _TaskSettingsSpec(served_scopes=json.dumps([_pair(org_a, agent_a)]))
        ),
    )
    called = _provider_spy(monkeypatch)
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org_b, agent_b))
    assert str(exc.value) == _GENERIC
    assert state["instances"] == []
    assert called == {"provider": 0, "engine": 0}


def test_db_task_miss_and_errors_map_to_unavailable_before_provider(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("s")
    state = _install_store(monkeypatch, error=AgentMemoryCredentialError(f"leak {token}"))
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    called = _provider_spy(monkeypatch)
    with caplog.at_level(logging.DEBUG), pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org, agent))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert called == {"provider": 0, "engine": 0}
    assert token not in caplog.text
    assert _DSN not in caplog.text
    assert _KEY_B64 not in caplog.text
    store = state["instances"][0]
    assert store.started == 1
    assert store.closed == 1

    # Missing row (fake store raises AgentMemoryCredentialError) also maps.
    miss_state = _install_store(monkeypatch, {})
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org, agent))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert miss_state["instances"][0].closed == 1


def test_db_task_start_failure_closes_and_maps_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    state = _install_store(monkeypatch, start_error=RuntimeError("dsn postgresql secret"))
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    called = _provider_spy(monkeypatch)
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org, agent))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert called == {"provider": 0, "engine": 0}
    store = state["instances"][0]
    assert store.closed == 1
    assert store.calls == []


def test_db_task_store_constructor_failure_maps_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()

    def _boom(**_kwargs: object) -> object:
        raise ValueError("constructor leak postgresql://user:secret@host/db")

    monkeypatch.setattr("app.tasks.extraction.AgentMemoryCredentialStore", _boom)
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    called = _provider_spy(monkeypatch)
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org, agent))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert called == {"provider": 0, "engine": 0}


def test_db_task_missing_base_url_fails_before_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    state = _install_store(monkeypatch, {(org, agent): _pat("a")})
    monkeypatch.setattr(
        "app.tasks.extraction.get_settings",
        lambda: _task_settings(_TaskSettingsSpec(base_url=None)),
    )
    called = _provider_spy(monkeypatch)
    with pytest.raises(ValueError, match="memory_base_url is required"):
        extract_session_memories.run(**_kwargs(org, agent))
    assert state["instances"] == []
    assert called == {"provider": 0, "engine": 0}


def test_db_task_success_writes_with_resolved_token_and_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent, session = uuid4(), uuid4(), uuid4()
    token = _pat("a")
    state = _install_store(monkeypatch, {(org, agent): token})
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    seen_requests: list[httpx.Request] = []
    captured: dict[str, object] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(201, json={"data": {"id": str(uuid4())}})

    def _writer_factory(config: MemoryHttpConfig) -> HttpMemoryWriter:
        captured["config"] = config
        return HttpMemoryWriter(
            config,
            client=httpx.Client(transport=httpx.MockTransport(_handler)),
        )

    class _Store:
        pass

    monkeypatch.setattr("app.tasks.extraction.HttpMemoryWriter", _writer_factory)
    monkeypatch.setattr("app.tasks.extraction.load_active_extraction_provider", lambda: object())
    monkeypatch.setattr(
        "app.tasks.extraction._require_session_store",
        lambda _s: (_Store(), None, object()),
    )
    monkeypatch.setattr("app.tasks.extraction.PostgresBudgetLedger", lambda _f: object())

    def _run_batch(job: object) -> BatchRunResult:
        writer = job.memory_writer  # type: ignore[attr-defined]
        writer.require_credential(org, agent)
        writer.write(
            MemoryWriteRequest(
                org_id=org,
                agent_id=agent,
                session_id=session,
                turn_index=0,
                memory=ExtractedMemory.model_validate(
                    {
                        "content": "User prefers dark mode",
                        "categories": [{"label": "preference", "confidence": 0.9}],
                        "confidence": 0.8,
                    }
                ),
                ordinal=0,
                expected_session_revision=1,
            )
        )
        return BatchRunResult(1, 1)

    monkeypatch.setattr("app.tasks.extraction.run_batch_extraction", _run_batch)
    payload = extract_session_memories.run(**_kwargs(org, agent, session))
    assert payload["status"] == "ok"
    config = captured["config"]
    assert isinstance(config, MemoryHttpConfig)
    assert config.token == token
    assert config.base_url == "http://memory.example"
    assert config.credentials is None
    assert config.scope is None
    assert [r.headers.get("authorization") for r in seen_requests] == [f"Bearer {token}"]
    assert state["instances"][0].calls == [(org, agent)]
    # Store is closed before the writer runs any write.
    assert state["instances"][0].closed == 1


def test_two_tasks_resolve_distinct_tokens_and_cross_agent_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token_a, token_b = _pat("a"), _pat("b")
    state = _install_store(monkeypatch, {(org_a, agent_a): token_a, (org_b, agent_b): token_b})
    monkeypatch.setattr("app.tasks.extraction.get_settings", lambda: _task_settings())
    captured: list[MemoryHttpConfig] = []

    class _Writer:
        def __init__(self, config: MemoryHttpConfig) -> None:
            captured.append(config)

        def require_credential(self, org_id, agent_id) -> None:
            return None

        def close(self) -> None:
            return None

    monkeypatch.setattr("app.tasks.extraction.HttpMemoryWriter", _Writer)
    monkeypatch.setattr("app.tasks.extraction.load_active_extraction_provider", lambda: object())
    monkeypatch.setattr(
        "app.tasks.extraction._require_session_store",
        lambda _s: (_ for _ in ()).throw(ValueError("stop after writer")),
    )

    for org, agent in ((org_a, agent_a), (org_b, agent_b)):
        with pytest.raises(ValueError, match="stop after writer"):
            extract_session_memories.run(**_kwargs(org, agent))
    assert [config.token for config in captured] == [token_a, token_b]
    assert len(state["instances"]) == 2
    assert state["instances"][0].calls == [(org_a, agent_a)]
    assert state["instances"][1].calls == [(org_b, agent_b)]
    assert all(store.started == 1 and store.closed == 1 for store in state["instances"])

    # Cross-agent/tenant pair misses in the fake store -> generic unavailable.
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        extract_session_memories.run(**_kwargs(org_a, agent_b))
    assert str(exc.value) == _GENERIC
    assert exc.value.__cause__ is None
    assert len(state["instances"]) == 3
    assert state["instances"][2].closed == 1
