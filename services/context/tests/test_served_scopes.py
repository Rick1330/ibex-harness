"""Context served-scope declaration and enforcement tests (P2)."""

from __future__ import annotations

import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.clients.memory import (
    HotMemoriesRequest,
    MemoryCredentialUnavailable,
    MemoryHttpClient,
    MemoryHttpConfig,
    SearchMemoriesRequest,
)
from app.clients.memory_credentials import (
    ServedScope,
    parse_memory_credentials,
    resolve_served_scope,
)
from app.config import ContextSettings
from app.server import _startup_service_token, build_runtime_from_settings


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _entry(org_id, agent_id, token) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id), "token": token}


def _pair(org_id, agent_id) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id)}


def _settings(**overrides) -> ContextSettings:
    base = {
        "grpc_service_token": SecretStr("context-test-service-token-0123456789abcdef"),
        "memory_api_token": SecretStr(""),
        "memory_credentials": SecretStr(""),
        "served_scopes": "",
        "memory_base_url": "http://memory.example",
        "grpc_addr": "127.0.0.1:0",
    }
    base.update(overrides)
    return ContextSettings.model_construct(**base)


def test_resolve_served_scope_defaults_to_map_keys() -> None:
    org_a, agent_a = uuid4(), uuid4()
    credentials = parse_memory_credentials(
        json.dumps([_entry(org_a, agent_a, _pat("a"))])
    )
    scope = resolve_served_scope("", credentials)
    assert scope is not None
    assert scope.allows(org_a, agent_a)
    assert not scope.allows(uuid4(), uuid4())
    assert resolve_served_scope("", parse_memory_credentials("")) is None


def test_resolve_served_scope_accepts_superset_and_rejects_map_outside() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    credentials = parse_memory_credentials(
        json.dumps([_entry(org_a, agent_a, _pat("a"))])
    )
    scope = resolve_served_scope(
        json.dumps([_pair(org_a, agent_a), _pair(org_b, agent_b)]), credentials
    )
    assert scope is not None
    assert scope.allows(org_b, agent_b)

    raw_outside = json.dumps([_pair(org_b, agent_b)])
    with pytest.raises(ValueError) as exc:
        resolve_served_scope(raw_outside, credentials)
    message = str(exc.value)
    assert "IBEX_CONTEXT_MEMORY_CREDENTIALS entry 0" in message
    assert "IBEX_CONTEXT_SERVED_SCOPES" in message
    assert str(org_a) not in message
    assert str(agent_a) not in message


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("[]", "at least one"),
        ("not json", "valid JSON"),
        (json.dumps([{"org_id": str(uuid4())}]), "exactly org_id and agent_id"),
        (json.dumps([_pair(str(uuid4()).upper(), uuid4())]), "canonical UUID"),
    ],
)
def test_resolve_served_scope_rejects_malformed_and_empty(raw: str, match: str) -> None:
    credentials = parse_memory_credentials("")
    with pytest.raises(ValueError, match=match) as exc:
        resolve_served_scope(raw, credentials)
    assert "IBEX_CONTEXT_SERVED_SCOPES" in str(exc.value)


def test_resolve_served_scope_rejects_duplicate_pairs() -> None:
    org, agent = uuid4(), uuid4()
    raw = json.dumps([_pair(org, agent), _pair(org, agent)])
    credentials = parse_memory_credentials("")
    with pytest.raises(ValueError, match="entry 1 repeats an org_id/agent_id pair"):
        resolve_served_scope(raw, credentials)


def test_startup_rejects_malformed_scope_and_map_outside_scope() -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("m")
    malformed_settings = _settings(
        grpc_service_token=SecretStr("x" * 40), served_scopes="not json"
    )
    with pytest.raises(ValueError, match="valid JSON"):
        _startup_service_token(malformed_settings)
    outside_settings = _settings(
        grpc_service_token=SecretStr("x" * 40),
        memory_credentials=SecretStr(json.dumps([_entry(org, agent, token)])),
        served_scopes=json.dumps([_pair(uuid4(), uuid4())]),
    )
    with pytest.raises(ValueError, match="outside IBEX_CONTEXT_SERVED_SCOPES") as exc:
        _startup_service_token(outside_settings)
    assert token not in str(exc.value)


def test_startup_accepts_legacy_with_explicit_scope() -> None:
    org, agent = uuid4(), uuid4()
    token = _startup_service_token(
        _settings(
            grpc_service_token=SecretStr("x" * 40),
            memory_api_token=SecretStr(_pat("l")),
            served_scopes=json.dumps([_pair(org, agent)]),
        )
    )
    assert token == "x" * 40


def test_context_settings_reads_served_scopes_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    org, agent = uuid4(), uuid4()
    monkeypatch.setenv("IBEX_ENV", "development")
    monkeypatch.setenv("IBEX_CONTEXT_SERVED_SCOPES", json.dumps([_pair(org, agent)]))
    settings = ContextSettings()
    assert settings.served_scopes == json.dumps([_pair(org, agent)])


def _client(
    *,
    token: str = "",
    lookup=None,
    scope: ServedScope | None = None,
) -> tuple[MemoryHttpClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": {"results": []}})

    credentials = lookup if lookup is not None else parse_memory_credentials("")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return (
        MemoryHttpClient(
            MemoryHttpConfig(
                base_url="http://memory.example",
                token=token,
                credentials=credentials,
                scope=scope,
            ),
            client=client,
        ),
        requests,
    )


@pytest.mark.asyncio
async def test_client_legacy_with_explicit_scope_allows_only_listed_pair() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    scope = resolve_served_scope(
        json.dumps([_pair(org_a, agent_a)]), parse_memory_credentials("")
    )
    legacy = _pat("l")
    client, requests = _client(token=legacy, scope=scope)
    try:
        await client.get_hot_memories(
            HotMemoriesRequest(org_id=org_a, agent_id=agent_a, timeout_seconds=1.0)
        )
        with pytest.raises(MemoryCredentialUnavailable) as exc:
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org_b, agent_id=agent_b, timeout_seconds=1.0)
            )
    finally:
        await client._client.aclose()
    assert str(exc.value) == "memory credential unavailable for the requested org and agent"
    assert [r.headers.get("Authorization") for r in requests] == [f"Bearer {legacy}"]


@pytest.mark.asyncio
async def test_out_of_scope_matches_missing_credential_before_http() -> None:
    org_a, agent_a, agent_b = uuid4(), uuid4(), uuid4()
    org_b = uuid4()
    # The out-of-scope pair has a credential in the map, so removing the scope
    # check would send it; startup would reject this narrower scope, so the
    # client-level config is built directly to pin enforcement itself.
    mapped = parse_memory_credentials(
        json.dumps(
            [
                _entry(org_a, agent_a, _pat("a")),
                _entry(org_b, agent_a, _pat("b")),
            ]
        )
    )
    scope = ServedScope.from_pairs(
        [(org_a, agent_a), (org_a, agent_b)]
    )
    client, requests = _client(lookup=mapped, scope=scope)
    try:
        with pytest.raises(MemoryCredentialUnavailable) as scoped_exc:
            await client.search_memories(
                SearchMemoriesRequest(
                    org_id=org_b,
                    agent_id=agent_a,
                    query="q",
                    timeout_seconds=1.0,
                )
            )
        with pytest.raises(MemoryCredentialUnavailable) as missing_exc:
            await client.search_memories(
                SearchMemoriesRequest(
                    org_id=org_a,
                    agent_id=agent_b,
                    query="q",
                    timeout_seconds=1.0,
                )
            )
    finally:
        await client._client.aclose()
    assert requests == []
    assert type(scoped_exc.value) is type(missing_exc.value)
    assert str(scoped_exc.value) == str(missing_exc.value)


@pytest.mark.asyncio
async def test_build_runtime_wires_legacy_scope_and_blocks_out_of_scope_http() -> None:
    org_a, agent_a, org_b, agent_b = uuid4(), uuid4(), uuid4(), uuid4()
    legacy = _pat("l")
    settings = _settings(
        memory_api_token=SecretStr(legacy),
        served_scopes=json.dumps([_pair(org_a, agent_a)]),
    )
    runtime = build_runtime_from_settings(settings)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": {"results": []}})

    original = runtime.memory._client
    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runtime.memory._client = mock_client
    try:
        with pytest.raises(MemoryCredentialUnavailable):
            await runtime.memory.get_hot_memories(
                HotMemoriesRequest(
                    org_id=org_b, agent_id=agent_b, timeout_seconds=1.0
                )
            )
        assert requests == []
        await runtime.memory.get_hot_memories(
            HotMemoriesRequest(
                org_id=org_a, agent_id=agent_a, timeout_seconds=1.0
            )
        )
        assert [r.headers.get("Authorization") for r in requests] == [
            f"Bearer {legacy}"
        ]
        assert runtime.memory._scope is not None
        assert runtime.memory._scope.allows(org_a, agent_a)
        assert not runtime.memory._scope.allows(org_b, agent_b)
    finally:
        await mock_client.aclose()
        runtime.memory._client = original
        await runtime.aclose()
