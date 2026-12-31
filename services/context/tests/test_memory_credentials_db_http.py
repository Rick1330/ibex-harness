"""Real loopback HTTP proof with a fake DB store (two agents, one org)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from memory_credentials_db_support import FakeStore, pat

from app.clients.memory import (
    CREDENTIAL_SOURCE_DB,
    ORG_HEADER,
    HotMemoriesRequest,
    MemoryHttpClient,
    MemoryHttpConfig,
    MemoryHttpForbidden,
    SearchMemoriesRequest,
)


class _TokenServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, token_map: dict[str, tuple[str, str]]) -> None:
        super().__init__(("127.0.0.1", 0), _TokenHandler)
        self.token_map = dict(token_map)
        self.requests: list[dict[str, object]] = []

    def lookup(self, token: str | None) -> tuple[str, str] | None:
        if token is None:
            return None
        return self.token_map.get(token)


class _TokenHandler(BaseHTTPRequestHandler):
    server: _TokenServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        body = self._read_body() if method == "POST" else {}
        header = self.headers.get("Authorization") or ""
        token = header[7:].strip() if header.startswith("Bearer ") else None
        agent_id = self._agent_id(parsed.path, query, body)
        self.server.requests.append(
            {"path": parsed.path, "token": token, "agent_id": agent_id}
        )
        binding = self.server.lookup(token)
        if binding is None:
            self._write(401, {"error": {"code": "MISSING_TOKEN"}})
            return
        token_org, token_agent = binding
        if self.headers.get(ORG_HEADER) != token_org or agent_id != token_agent:
            self._write(403, {"error": {"code": "FORBIDDEN"}})
            return
        self._write(200, {"data": {"results": []}})

    def _agent_id(
        self, path: str, query: dict[str, list[str]], body: dict[str, object]
    ) -> object:
        if path == "/v1/memories/hot":
            return (query.get("agent_id") or [None])[0]
        return body.get("agent_id")

    def _read_body(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        try:
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _write(self, status: int, payload: dict[str, object]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def _server(token_map: dict[str, tuple[str, str]]) -> Iterator[tuple[_TokenServer, str]]:
    server = _TokenServer(token_map)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _mem_client(
    base_url: str, store: object, http: httpx.AsyncClient
) -> MemoryHttpClient:
    return MemoryHttpClient(
        MemoryHttpConfig(
            base_url=base_url,
            credential_source=CREDENTIAL_SOURCE_DB,
            credential_store=store,  # type: ignore[arg-type]
        ),
        client=http,
    )


async def _assert_pair_succeeds(client: MemoryHttpClient, org, agent) -> None:
    assert await client.get_hot_memories(
        HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=2.0)
    ) == []
    assert await client.search_memories(
        SearchMemoriesRequest(
            org_id=org, agent_id=agent, query="q", timeout_seconds=2.0
        )
    ) == []


async def _expect_hot_forbidden(client: MemoryHttpClient, org, agent) -> None:
    with pytest.raises(MemoryHttpForbidden) as exc:
        await client.get_hot_memories(
            HotMemoriesRequest(org_id=org, agent_id=agent, timeout_seconds=2.0)
        )
    assert exc.value.status_code == 403


async def _expect_search_forbidden(client: MemoryHttpClient, org, agent) -> None:
    with pytest.raises(MemoryHttpForbidden) as exc:
        await client.search_memories(
            SearchMemoriesRequest(
                org_id=org, agent_id=agent, query="q", timeout_seconds=2.0
            )
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_real_http_db_store_two_agents_one_org_and_refusals() -> None:
    org = uuid4()
    agent_a, agent_b = uuid4(), uuid4()
    org_b = uuid4()
    token_a, token_b = pat("a"), pat("b")
    token_map = {
        token_a: (str(org), str(agent_a)),
        token_b: (str(org), str(agent_b)),
    }
    store = FakeStore({(org, agent_a): token_a, (org, agent_b): token_b})
    with _server(token_map) as (server, base_url):
        http = httpx.AsyncClient(trust_env=False)
        try:
            client = _mem_client(base_url, store, http)
            for agent in (agent_a, agent_b):
                await _assert_pair_succeeds(client, org, agent)
            # Misconfigured store hands agent A's token to agent B: memory
            # refuses the agent mismatch with 403 (server enforces binding).
            bad_client = _mem_client(
                base_url, FakeStore({(org, agent_b): token_a}), http
            )
            await _expect_hot_forbidden(bad_client, org, agent_b)
            # Cross-tenant bind: org B asks for A's token; memory refuses tenant.
            tenant_client = _mem_client(
                base_url, FakeStore({(org_b, agent_a): token_a}), http
            )
            await _expect_search_forbidden(tenant_client, org_b, agent_a)
        finally:
            await http.aclose()
        seen = list(server.requests)
    assert [r["token"] for r in seen[:4]] == [token_a, token_a, token_b, token_b]
    assert seen[4]["token"] == token_a
    assert seen[4]["agent_id"] == str(agent_b)
    assert seen[5]["token"] == token_a
    assert seen[5]["agent_id"] == str(agent_a)
