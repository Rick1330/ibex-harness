"""Per-org/per-agent memory credential lookup tests (S05 / #1148)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.clients.memory import (
    ORG_HEADER,
    HotMemoriesRequest,
    MemoryCredentialUnavailable,
    MemoryHttpClient,
    MemoryHttpConfig,
    SearchMemoriesRequest,
)
from app.clients.memory_credentials import (
    MAX_CREDENTIAL_ENTRIES,
    MemoryCredentialLookup,
    parse_memory_credentials,
)
from app.config import ContextSettings
from app.retrieval import (
    MEMORY_CREDENTIAL_UNAVAILABLE,
    ParallelRetriever,
    RetrievalRequest,
)
from app.server import _startup_service_token


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _entry(org_id, agent_id, token) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id), "token": token}


def _settings(**overrides) -> ContextSettings:
    base = {
        "grpc_service_token": SecretStr("context-test-service-token-0123456789abcdef"),
        "memory_api_token": SecretStr(""),
        "memory_credentials": SecretStr(""),
        "memory_base_url": "http://memory.example",
        "grpc_addr": "127.0.0.1:0",
    }
    base.update(overrides)
    return ContextSettings.model_construct(**base)


def test_parse_memory_credentials_resolves_exact_scoped_pairs() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token_a, token_b = _pat("a"), _pat("b")
    raw = json.dumps([_entry(org_a, agent_a, token_a), _entry(org_b, agent_b, token_b)])

    lookup = parse_memory_credentials(raw)

    assert lookup.resolve(org_a, agent_a) == token_a
    assert lookup.resolve(org_b, agent_b) == token_b
    assert lookup.resolve(org_a, agent_b) is None
    assert token_a not in repr(lookup)


def test_parse_memory_credentials_rejects_duplicates_and_malformed_values() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token = _pat("x")
    cases = [
        "not json",
        json.dumps({"org_id": str(org_a)}),
        json.dumps([_entry(org_a, agent_a, token), _entry(org_a, agent_a, _pat("y"))]),
        json.dumps([_entry(org_a, agent_a, token), _entry(org_b, agent_b, token)]),
        json.dumps([{**_entry(org_a, agent_a, token), "extra": "x"}]),
        json.dumps([_entry(org_a, agent_a, "not-a-pat")]),
        json.dumps([_entry(str(org_a).upper(), agent_a, token)]),
    ]
    for raw in cases:
        with pytest.raises(ValueError) as exc:
            parse_memory_credentials(raw)
        assert token not in str(exc.value)
        assert raw not in str(exc.value)


def test_parse_memory_credentials_rejects_oversized_input() -> None:
    with pytest.raises(ValueError, match="maximum size"):
        parse_memory_credentials("[" + " " * (512 * 1024) + "]")


def test_parse_memory_credentials_rejects_too_many_entries() -> None:
    payload = [{} for _ in range(MAX_CREDENTIAL_ENTRIES + 1)]
    with pytest.raises(ValueError, match="at most"):
        parse_memory_credentials(json.dumps(payload))


def test_parse_memory_credentials_rejects_non_string_fields() -> None:
    org, agent, token = uuid4(), uuid4(), _pat("z")
    cases = [
        json.dumps([{"org_id": 123, "agent_id": str(agent), "token": token}]),
        json.dumps([{"org_id": str(org), "agent_id": 123, "token": token}]),
        json.dumps([_entry(org, agent, 123)]),
        json.dumps([_entry("not-a-uuid", agent, token)]),
    ]
    for raw in cases:
        with pytest.raises(ValueError):
            parse_memory_credentials(raw)


_FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "infra/testing/memory_credential_contract_cases.json"
)


def test_shared_contract_fixture() -> None:
    cases = json.loads(_FIXTURE.read_text())
    for case in cases["accepted"]:
        lookup = parse_memory_credentials(case["raw"])
        assert (
            lookup.resolve(UUID(case["org_id"]), UUID(case["agent_id"])) == case["token"]
        )
    for case in cases["rejected"]:
        with pytest.raises(ValueError, match=case["reason"]):
            parse_memory_credentials(case["raw"])


def test_memory_credentials_is_masked_in_settings() -> None:
    token = _pat("m")
    org, agent = uuid4(), uuid4()
    settings = ContextSettings.model_construct(
        memory_credentials=SecretStr(json.dumps([_entry(org, agent, token)])),
        memory_api_token=SecretStr(""),
        grpc_service_token=SecretStr("context-test-service-token-0123456789abcdef"),
    )
    assert token not in repr(settings)
    assert token not in str(settings)


def _mock_client(lookup: MemoryCredentialLookup, *, legacy: str = "") -> tuple[MemoryHttpClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": {"results": []}})

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    return (
        MemoryHttpClient(
            MemoryHttpConfig(base_url="http://memory.example", token=legacy, credentials=lookup),
            client=client,
        ),
        requests,
    )


def _req_pair(org, agent):
    return (
        HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0),
        SearchMemoriesRequest(
            org_id=org, agent_id=agent, query="q", timeout_seconds=1.0
        ),
    )


@pytest.mark.asyncio
async def test_client_nonempty_map_is_exact_only_and_never_uses_legacy() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token_a, token_b, legacy = _pat("a"), _pat("b"), _pat("l")
    lookup = parse_memory_credentials(
        json.dumps([_entry(org_a, agent_a, token_a), _entry(org_b, agent_b, token_b)])
    )
    client, requests = _mock_client(lookup, legacy=legacy)
    try:
        hot, search = _req_pair(org_a, agent_a)
        await client.get_hot_memories(hot)
        await client.search_memories(search)
        with pytest.raises(MemoryCredentialUnavailable):
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org_b, agent_id=agent_a, timeout_seconds=1.0)
            )
    finally:
        await client._client.aclose()

    auth = [r.headers.get("Authorization") for r in requests]
    assert auth == [f"Bearer {token_a}", f"Bearer {token_a}"]
    assert requests[0].headers[ORG_HEADER] == str(org_a)


@pytest.mark.asyncio
async def test_client_uses_legacy_token_only_when_map_is_empty() -> None:
    org, agent = uuid4(), uuid4()
    legacy = _pat("l")
    client, requests = _mock_client(MemoryCredentialLookup.empty(), legacy=legacy)
    try:
        hot, search = _req_pair(org, agent)
        await client.get_hot_memories(hot)
        await client.search_memories(search)
    finally:
        await client._client.aclose()

    auth = [r.headers.get("Authorization") for r in requests]
    assert auth == [f"Bearer {legacy}", f"Bearer {legacy}"]


@pytest.mark.asyncio
async def test_client_missing_scoped_credential_raises_before_http() -> None:
    org, agent = uuid4(), uuid4()
    lookup = parse_memory_credentials(json.dumps([_entry(uuid4(), uuid4(), _pat("a"))]))
    client, requests = _mock_client(lookup)
    try:
        with pytest.raises(MemoryCredentialUnavailable):
            await client.get_hot_memories(
                HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=1.0)
            )
    finally:
        await client._client.aclose()
    assert requests == []


@pytest.mark.asyncio
async def test_retrieval_branch_reports_missing_credential_detail() -> None:
    org, agent = uuid4(), uuid4()
    # A non-empty map makes the client construct; the requested pair is absent.
    lookup = parse_memory_credentials(json.dumps([_entry(uuid4(), uuid4(), _pat("d"))]))
    client, requests = _mock_client(lookup)
    settings = _settings(grpc_service_token=SecretStr("x" * 40))
    retriever = ParallelRetriever(settings=settings, memory=client)
    try:
        result = await retriever.retrieve(
            RetrievalRequest(
                org_id=org, agent_id=agent, query="q", model="gpt-4o-mini", recent_messages=[]
            )
        )
    finally:
        await client._client.aclose()
    assert requests == []
    assert result.hot_outcome.status == "error"
    assert result.hot_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE
    assert result.cold_outcome.status == "error"
    assert result.cold_outcome.detail == MEMORY_CREDENTIAL_UNAVAILABLE


def test_startup_rejects_grpc_token_equal_to_any_mapped_memory_token() -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("s")
    raw = json.dumps([_entry(org, agent, token)])
    settings = _settings(
        grpc_service_token=SecretStr(token),
        memory_credentials=SecretStr(raw),
    )
    with pytest.raises(ValueError, match="must differ"):
        _startup_service_token(settings)


def test_startup_rejects_malformed_credentials_map() -> None:
    settings = _settings(memory_credentials=SecretStr("[not-json"))
    with pytest.raises(ValueError, match="valid JSON"):
        _startup_service_token(settings)


def test_startup_mixed_credentials_warns_once_without_leaking_tokens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    org, agent = uuid4(), uuid4()
    mapped = _pat("m")
    legacy = _pat("l")
    settings = _settings(
        grpc_service_token=SecretStr("x" * 40),
        memory_api_token=SecretStr(legacy),
        memory_credentials=SecretStr(json.dumps([_entry(org, agent, mapped)])),
    )
    with caplog.at_level(logging.WARNING, logger="app.server"):
        token = _startup_service_token(settings)
    assert token == "x" * 40
    warnings = [
        record
        for record in caplog.records
        if "IBEX_CONTEXT_MEMORY_CREDENTIALS" in record.getMessage()
    ]
    assert len(warnings) == 1
    assert "IBEX_CONTEXT_MEMORY_API_TOKEN" in caplog.text
    assert legacy not in caplog.text
    assert mapped not in caplog.text


def test_startup_rejects_legacy_memory_token_equal_to_mapped_token() -> None:
    org, agent = uuid4(), uuid4()
    token = _pat("s")
    settings = _settings(
        grpc_service_token=SecretStr("x" * 40),
        memory_api_token=SecretStr(token),
        memory_credentials=SecretStr(json.dumps([_entry(org, agent, token)])),
    )
    with pytest.raises(
        ValueError,
        match="IBEX_CONTEXT_MEMORY_API_TOKEN must differ from every IBEX_CONTEXT_MEMORY_CREDENTIALS token",
    ) as exc:
        _startup_service_token(settings)
    assert token not in str(exc.value)
