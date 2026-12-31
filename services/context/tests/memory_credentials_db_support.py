"""Shared fixtures and helpers for the DB memory credential test modules."""

from __future__ import annotations

import asyncio
import base64
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from ibex_credentials import AgentMemoryCredentialError
from pydantic import SecretStr

from app.clients.memory import (
    CREDENTIAL_SOURCE_DB,
    MemoryHttpClient,
    MemoryHttpConfig,
)
from app.clients.memory_credentials import ServedScope
from app.config import ContextSettings

KEY_B64 = base64.b64encode(bytes(range(32))).decode()
SERVICE_TOKEN = "context-test-service-token-0123456789abcdef"
DSN = "postgresql://ibex_context:db-secret-password@db.example/ibex"
SOURCE_ALIASES = (
    "IBEX_ENV",
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_SOURCE",
    "IBEX_CONTEXT_DATABASE_URL",
    "IBEX_MEMORY_CREDENTIAL_KEY",
    "IBEX_MEMORY_CREDENTIAL_KEY_ID",
    "IBEX_CONTEXT_MEMORY_CREDENTIAL_LOOKUP_TIMEOUT_MS",
    "IBEX_CONTEXT_MEMORY_CREDENTIALS",
    "IBEX_CONTEXT_MEMORY_API_TOKEN",
    "MEMORY_API_TOKEN",
    "IBEX_CONTEXT_SERVED_SCOPES",
)


def pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def pair(org_id: UUID, agent_id: UUID) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id)}


def db_settings(**overrides: object) -> ContextSettings:
    base: dict[str, object] = {
        "environment": "development",
        "grpc_service_token": SecretStr(SERVICE_TOKEN),
        "memory_base_url": "http://memory.example",
        "memory_api_token": SecretStr(""),
        "memory_credentials": SecretStr(""),
        "served_scopes": "",
        "memory_credential_source": "db",
        "database_url": SecretStr(DSN),
        "memory_credential_key": SecretStr(KEY_B64),
        "memory_credential_key_id": "v1",
        "memory_credential_lookup_timeout_ms": 250.0,
        "grpc_addr": "127.0.0.1:0",
        "redis_url": "",
    }
    base.update(overrides)
    return ContextSettings.model_construct(**base)


def clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SOURCE_ALIASES:
        monkeypatch.delenv(name, raising=False)


class FakeStore:
    def __init__(
        self,
        mapping: dict[tuple[UUID, UUID], str] | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self.mapping = dict(mapping or {})
        self.error = error
        self.calls: list[tuple[UUID, UUID]] = []
        self.started = 0
        self.closed = 0
        self.start_error: BaseException | None = None

    async def resolve(self, org_id: UUID, agent_id: UUID) -> str:
        self.calls.append((org_id, agent_id))
        if self.error is not None:
            raise self.error
        token = self.mapping.get((org_id, agent_id))
        if token is None:
            raise AgentMemoryCredentialError()
        return token

    async def start(self) -> None:
        self.started += 1
        if self.start_error is not None:
            raise self.start_error

    async def close(self) -> None:
        self.closed += 1


class SlowStore:
    def __init__(self, token: str = "slow-token", delay: float = 1.0) -> None:
        self.token = token
        self.delay = delay
        self.calls = 0

    async def resolve(self, org_id: UUID, agent_id: UUID) -> str:
        del org_id, agent_id
        self.calls += 1
        await asyncio.sleep(self.delay)
        return self.token


def db_client(
    store: Any,
    *,
    scope: ServedScope | None = None,
    forbidden_tokens: tuple[str, ...] = (),
) -> tuple[MemoryHttpClient, list[httpx.Request], httpx.AsyncClient]:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": {"results": []}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    config = MemoryHttpConfig(
        base_url="http://memory.example",
        credential_source=CREDENTIAL_SOURCE_DB,
        credential_store=store,
        scope=scope,
        forbidden_tokens=forbidden_tokens,
    )
    return MemoryHttpClient(config, client=http), requests, http


class FakeMemory:
    def __init__(self) -> None:
        self.closed = 0

    async def aclose(self) -> None:
        self.closed += 1
