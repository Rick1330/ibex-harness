"""Worker served-scope declaration and enforcement tests (P2)."""

from __future__ import annotations

import json
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.credentials.memory_credentials import (
    ServedScope,
    parse_memory_credentials,
    resolve_served_scope,
)
from app.extraction.memory_writer import MemoryCredentialUnavailable, MemoryHttpConfig
from app.tasks.extraction import extract_session_memories


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _entry(org_id, agent_id, token) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id), "token": token}


def _pair(org_id, agent_id) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id)}


def test_resolve_served_scope_defaults_to_map_keys() -> None:
    org, agent = uuid4(), uuid4()
    credentials = parse_memory_credentials(
        json.dumps([_entry(org, agent, _pat("a"))])
    )
    scope = resolve_served_scope("", credentials)
    assert scope is not None
    assert scope.allows(org, agent)
    assert not scope.allows(uuid4(), uuid4())
    assert resolve_served_scope("", parse_memory_credentials("")) is None


def test_resolve_served_scope_rejects_map_outside_scope_without_token() -> None:
    org, agent = uuid4(), uuid4()
    other_org, other_agent = uuid4(), uuid4()
    token = _pat("m")
    credentials = parse_memory_credentials(json.dumps([_entry(org, agent, token)]))
    raw_outside = json.dumps([_pair(other_org, other_agent)])
    with pytest.raises(ValueError) as exc:
        resolve_served_scope(raw_outside, credentials)
    message = str(exc.value)
    assert "IBEX_WORKER_MEMORY_CREDENTIALS entry 0" in message
    assert "IBEX_WORKER_SERVED_SCOPES" in message
    assert token not in message
    assert str(org) not in message
    assert str(agent) not in message


def test_resolve_served_scope_rejects_malformed_and_empty() -> None:
    malformed_cases = (
        ("[]", "at least one"),
        ("not json", "valid JSON"),
        (json.dumps([{"org_id": str(uuid4())}]), "exactly org_id and agent_id"),
        (json.dumps([_pair(str(uuid4()).upper(), uuid4())]), "canonical UUID"),
    )
    for raw, match in malformed_cases:
        credentials = parse_memory_credentials("")
        with pytest.raises(ValueError, match=match) as exc:
            resolve_served_scope(raw, credentials)
        assert "IBEX_WORKER_SERVED_SCOPES" in str(exc.value)


def test_resolve_served_scope_rejects_duplicate_pairs() -> None:
    org, agent = uuid4(), uuid4()
    raw = json.dumps([_pair(org, agent), _pair(org, agent)])
    credentials = parse_memory_credentials("")
    with pytest.raises(ValueError, match="entry 1 repeats an org_id/agent_id pair"):
        resolve_served_scope(raw, credentials)


def test_settings_validates_scope_at_startup_without_echoing_token() -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("m")
    raw_map = json.dumps([_entry(org, agent, token)])
    secret_map = SecretStr(raw_map)
    default = Settings(memory_credentials=secret_map)
    assert default.served_scopes is None
    scoped = Settings(
        memory_credentials=secret_map,
        served_scopes=json.dumps([_pair(org, agent), _pair(uuid4(), uuid4())]),
    )
    assert scoped.served_scopes is not None

    with pytest.raises(ValueError, match="valid JSON"):
        Settings(served_scopes="not json")
    with pytest.raises(ValueError, match="at least one"):
        Settings(served_scopes="[]")
    outside_scope = json.dumps([_pair(uuid4(), uuid4())])
    with pytest.raises(ValueError, match="outside IBEX_WORKER_SERVED_SCOPES") as exc:
        Settings(
            memory_credentials=secret_map,
            served_scopes=outside_scope,
        )
    assert token not in str(exc.value)


def test_legacy_config_with_scope_allows_only_listed_pairs() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    scope = resolve_served_scope(
        json.dumps([_pair(org_a, agent_a)]), parse_memory_credentials("")
    )
    legacy = _pat("l")
    config = MemoryHttpConfig(
        base_url="http://memory.example",
        token=legacy,
        credentials=None,
        scope=scope,
    )
    assert config.token_for(org_a, agent_a) == legacy
    with pytest.raises(MemoryCredentialUnavailable) as exc:
        config.token_for(org_b, agent_b)
    assert str(exc.value) == "memory credential unavailable for the requested org and agent"


def test_out_of_scope_and_missing_credential_are_indistinguishable() -> None:
    org_a, agent_a, agent_b = uuid4(), uuid4(), uuid4()
    org_b = uuid4()
    # The out-of-scope pair has a credential in the map, so removing the scope
    # check would return it; startup would reject this narrower scope, so the
    # config is built directly to pin enforcement itself.
    mapped = parse_memory_credentials(
        json.dumps(
            [
                _entry(org_a, agent_a, _pat("a")),
                _entry(org_b, agent_a, _pat("b")),
            ]
        )
    )
    scope = ServedScope.from_pairs([(org_a, agent_a), (org_a, agent_b)])
    config = MemoryHttpConfig(
        base_url="http://memory.example",
        token="",
        credentials=mapped,
        scope=scope,
    )
    with pytest.raises(MemoryCredentialUnavailable) as out_of_scope:
        config.token_for(org_b, agent_a)
    with pytest.raises(MemoryCredentialUnavailable) as missing:
        config.token_for(org_a, agent_b)
    assert type(out_of_scope.value) is type(missing.value)
    assert str(out_of_scope.value) == str(missing.value)


class _TaskSettings:
    memory_base_url = "http://memory.example"
    memory_credentials = None
    database_url = None
    clickhouse_dsn = None


def test_extract_task_out_of_scope_fails_before_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    legacy = _pat("l")

    class _ScopedSettings(_TaskSettings):
        memory_api_token = SecretStr(legacy)
        served_scopes = json.dumps([_pair(org_a, agent_a)])

    called = {"provider": 0}

    def _provider() -> object:
        called["provider"] += 1
        return object()

    monkeypatch.setattr(
        "app.tasks.extraction.get_settings", lambda: _ScopedSettings()
    )
    monkeypatch.setattr(
        "app.tasks.extraction.load_active_extraction_provider", _provider
    )
    kwargs = {
        "org_id": str(org_b),
        "agent_id": str(agent_b),
        "session_id": str(uuid4()),
        "turns": [{"turn_index": 0, "role": "user", "content": "hello world xx"}],
    }
    with pytest.raises(MemoryCredentialUnavailable):
        extract_session_memories.run(**kwargs)
    assert called["provider"] == 0


def test_extraction_writer_receives_resolved_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    legacy = _pat("l")
    captured: dict[str, object] = {}

    class _ScopedSettings(_TaskSettings):
        memory_api_token = SecretStr(legacy)
        served_scopes = json.dumps([_pair(org, agent)])

    class _Writer:
        def __init__(self, config: MemoryHttpConfig) -> None:
            captured["config"] = config

        def require_credential(self, org_id, agent_id) -> None:
            captured["pair"] = (org_id, agent_id)

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "app.tasks.extraction.get_settings", lambda: _ScopedSettings()
    )
    monkeypatch.setattr(
        "app.tasks.extraction.HttpMemoryWriter", _Writer
    )
    monkeypatch.setattr(
        "app.tasks.extraction._require_session_store",
        lambda _s: (_ for _ in ()).throw(ValueError("stop after writer")),
    )
    kwargs = {
        "org_id": str(org),
        "agent_id": str(agent),
        "session_id": str(uuid4()),
        "turns": [{"turn_index": 0, "role": "user", "content": "hello world xx"}],
    }
    with pytest.raises(ValueError, match="stop after writer"):
        extract_session_memories.run(**kwargs)
    config = captured["config"]
    assert isinstance(config, MemoryHttpConfig)
    assert config.scope is not None
    assert config.scope.allows(UUID(str(org)), UUID(str(agent)))
    assert captured["pair"] == (UUID(str(org)), UUID(str(agent)))
