"""Real-HTTP proof for per-org/per-agent memory credential lookup (S05 / #1148).

A loopback memory stand-in enforces a token map ``token -> (org_id, agent_id)``:
missing, unknown, or rotated-away bearer -> 401 (matching the real memory
service's invalid-bearer response); valid token with a mismatched
``X-Ibex-Org-Id`` or agent request parameter -> 403 JSON; otherwise 200 with the
minimal hits payload the client parses. This exercises the real
``MemoryHttpClient`` over ``httpx.AsyncClient`` rather than a MockTransport.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import httpx
import pytest

from app.clients.memory import (
    ORG_HEADER,
    HotMemoriesRequest,
    MemoryCredentialUnavailable,
    MemoryHttpClient,
    MemoryHttpConfig,
    MemoryHttpError,
    MemoryHttpForbidden,
    SearchMemoriesRequest,
)
from app.clients.memory_credentials import MemoryCredentialLookup, parse_memory_credentials

_PATHS = frozenset({"/v1/memories/hot", "/v1/memories/search"})


def _pat(seed: str) -> str:
    return f"ibex_pat_{uuid4()}_{(seed * 43)[:43]}"


def _entry(org_id: UUID, agent_id: UUID, token: str) -> dict[str, str]:
    return {"org_id": str(org_id), "agent_id": str(agent_id), "token": token}


def _bearer(header: str | None) -> str | None:
    if not header or not header.startswith("Bearer "):
        return None
    token = header[len("Bearer ") :].strip()
    return token or None


def _first(values: list[str] | None) -> str | None:
    return values[0] if values else None


def _request_identity(
    path: str, query: dict[str, list[str]], body: object
) -> tuple[object, object]:
    if path == "/v1/memories/hot":
        return _first(query.get("agent_id")), _first(query.get("org_id"))
    if isinstance(body, dict):
        return body.get("agent_id"), body.get("org_id")
    return None, None


class _MemoryTokenServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, token_map: dict[str, tuple[str, str]]) -> None:
        super().__init__(("127.0.0.1", 0), _MemoryHandler)
        self.token_map = dict(token_map)
        self.requests: list[dict[str, object]] = []
        self._lock = threading.Lock()

    def record(self, entry: dict[str, object]) -> None:
        with self._lock:
            self.requests.append(entry)

    def snapshot(self) -> list[dict[str, object]]:
        with self._lock:
            return list(self.requests)

    def lookup_token(self, token: str | None) -> tuple[str, str] | None:
        if token is None:
            return None
        with self._lock:
            return self.token_map.get(token)

    def rotate(
        self, old_token: str, new_token: str, org_id: str, agent_id: str
    ) -> None:
        with self._lock:
            self.token_map.pop(old_token, None)
            self.token_map[new_token] = (org_id, agent_id)


class _MemoryHandler(BaseHTTPRequestHandler):
    server: _MemoryTokenServer

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def log_message(self, format: str, *args: object) -> None:
        return

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        body = self._read_json_body() if method == "POST" else {}
        token = _bearer(self.headers.get("Authorization"))
        agent_id, request_org = _request_identity(parsed.path, query, body)
        self.server.record(
            {
                "method": method,
                "path": parsed.path,
                "token": token,
                "org_header": self.headers.get(ORG_HEADER),
                "agent_id": agent_id,
            }
        )
        if parsed.path not in _PATHS:
            self._deny(404, "NOT_FOUND")
            return
        self._authorize_and_reply(token, agent_id, request_org)

    def _authorize_and_reply(
        self, token: str | None, agent_id: object, request_org: object
    ) -> None:
        binding = self.server.lookup_token(token)
        if binding is None:
            self._deny(401, "MISSING_TOKEN")
            return
        token_org, token_agent = binding
        if self._org_mismatch(token_org, request_org):
            self._deny(403, "ORG_MISMATCH")
            return
        if agent_id != token_agent:
            self._deny(403, "AGENT_NOT_AUTHORIZED")
            return
        self._write_json(200, {"data": {"results": []}})

    def _org_mismatch(self, token_org: str, request_org: object) -> bool:
        if self.headers.get(ORG_HEADER) != token_org:
            return True
        if request_org is None:
            return False
        return request_org != token_org

    def _read_json_body(self) -> object:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except ValueError:
            return {}

    def _deny(self, status: int, code: str) -> None:
        self._write_json(status, {"error": {"code": code}})

    def _write_json(self, status: int, payload: dict[str, object]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def _running_server(
    token_map: dict[str, tuple[str, str]],
) -> Iterator[tuple[_MemoryTokenServer, str]]:
    server = _MemoryTokenServer(token_map)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.05},
        daemon=True,
    )
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _build_client(
    base_url: str,
    lookup: MemoryCredentialLookup,
    *,
    legacy: str = "",
) -> tuple[MemoryHttpClient, httpx.AsyncClient]:
    http = httpx.AsyncClient(trust_env=False)
    config = MemoryHttpConfig(base_url=base_url, token=legacy, credentials=lookup)
    return MemoryHttpClient(config, client=http), http


def _requests_for(
    org_id: UUID, agent_id: UUID
) -> tuple[HotMemoriesRequest, SearchMemoriesRequest]:
    return (
        HotMemoriesRequest(org_id=org_id, agent_id=agent_id, timeout_seconds=2.0),
        SearchMemoriesRequest(
            org_id=org_id, agent_id=agent_id, query="q", timeout_seconds=2.0
        ),
    )


@pytest.mark.asyncio
async def test_real_http_mapped_pairs_use_exact_token_and_org_header() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token_a, token_b, legacy = _pat("a"), _pat("b"), _pat("l")
    token_map = {
        token_a: (str(org_a), str(agent_a)),
        token_b: (str(org_b), str(agent_b)),
    }
    lookup = parse_memory_credentials(
        json.dumps(
            [_entry(org_a, agent_a, token_a), _entry(org_b, agent_b, token_b)]
        )
    )
    with _running_server(token_map) as (server, base_url):
        client, http = _build_client(base_url, lookup, legacy=legacy)
        try:
            for org_id, agent_id in ((org_a, agent_a), (org_b, agent_b)):
                hot, search = _requests_for(org_id, agent_id)
                assert await client.get_hot_memories(hot) == []
                assert await client.search_memories(search) == []
        finally:
            await http.aclose()
        seen = server.snapshot()
    assert [r["path"] for r in seen] == [
        "/v1/memories/hot",
        "/v1/memories/search",
        "/v1/memories/hot",
        "/v1/memories/search",
    ]
    assert [r["token"] for r in seen] == [token_a, token_a, token_b, token_b]
    assert [r["org_header"] for r in seen] == [
        str(org_a),
        str(org_a),
        str(org_b),
        str(org_b),
    ]
    assert [r["agent_id"] for r in seen] == [
        str(agent_a),
        str(agent_a),
        str(agent_b),
        str(agent_b),
    ]
    assert legacy not in [r["token"] for r in seen]


@pytest.mark.asyncio
async def test_pair_miss_without_legacy_credential_fails_before_http() -> None:
    org_a, agent_a, agent_b = uuid4(), uuid4(), uuid4()
    token_a = _pat("a")
    lookup = parse_memory_credentials(json.dumps([_entry(org_a, agent_a, token_a)]))
    token_map = {token_a: (str(org_a), str(agent_a))}
    with _running_server(token_map) as (server, base_url):
        client, http = _build_client(base_url, lookup)
        try:
            with pytest.raises(MemoryCredentialUnavailable):
                await client.get_hot_memories(
                    HotMemoriesRequest(
                        org_id=org_a, agent_id=agent_b, timeout_seconds=2.0
                    )
                )
        finally:
            await http.aclose()
        assert server.snapshot() == []


@pytest.mark.asyncio
async def test_unmapped_pair_with_legacy_and_nonempty_map_fails_before_http() -> None:
    org_id, agent_id = uuid4(), uuid4()
    legacy = _pat("l")
    mapped_org, mapped_agent, mapped_token = uuid4(), uuid4(), _pat("a")
    lookup = parse_memory_credentials(
        json.dumps([_entry(mapped_org, mapped_agent, mapped_token)])
    )
    token_map = {
        legacy: (str(org_id), str(agent_id)),
        mapped_token: (str(mapped_org), str(mapped_agent)),
    }
    with _running_server(token_map) as (server, base_url):
        client, http = _build_client(base_url, lookup, legacy=legacy)
        try:
            with pytest.raises(MemoryCredentialUnavailable):
                await client.get_hot_memories(
                    HotMemoriesRequest(
                        org_id=org_id, agent_id=agent_id, timeout_seconds=2.0
                    )
                )
        finally:
            await http.aclose()
        assert server.snapshot() == []


@pytest.mark.asyncio
async def test_unmapped_pair_with_legacy_token_succeeds_when_map_empty() -> None:
    org_id, agent_id = uuid4(), uuid4()
    legacy = _pat("l")
    lookup = MemoryCredentialLookup.empty()
    token_map = {legacy: (str(org_id), str(agent_id))}
    with _running_server(token_map) as (server, base_url):
        client, http = _build_client(base_url, lookup, legacy=legacy)
        try:
            hot, search = _requests_for(org_id, agent_id)
            assert await client.get_hot_memories(hot) == []
            assert await client.search_memories(search) == []
        finally:
            await http.aclose()
        seen = server.snapshot()
    assert [r["token"] for r in seen] == [legacy, legacy]
    assert [r["org_header"] for r in seen] == [str(org_id), str(org_id)]


@pytest.mark.asyncio
async def test_cross_org_token_is_refused_with_forbidden() -> None:
    org_a, agent_a = uuid4(), uuid4()
    org_b, agent_b = uuid4(), uuid4()
    token_a = _pat("a")
    # Stale/misconfigured map: org B points at org A's token.
    lookup = parse_memory_credentials(json.dumps([_entry(org_b, agent_b, token_a)]))
    token_map = {token_a: (str(org_a), str(agent_a))}
    with _running_server(token_map) as (server, base_url):
        client, http = _build_client(base_url, lookup)
        try:
            with pytest.raises(MemoryHttpForbidden) as exc:
                await client.get_hot_memories(
                    HotMemoriesRequest(
                        org_id=org_b, agent_id=agent_b, timeout_seconds=2.0
                    )
                )
        finally:
            await http.aclose()
        seen = server.snapshot()
    assert exc.value.status_code == 403
    assert seen[0]["token"] == token_a
    assert seen[0]["org_header"] == str(org_b)
    assert seen[0]["agent_id"] == str(agent_b)


@pytest.mark.asyncio
async def test_rotation_refuses_old_token_and_accepts_replacement() -> None:
    org_b, agent_b = uuid4(), uuid4()
    old_token, new_token = _pat("b1"), _pat("b2")
    old_lookup = parse_memory_credentials(
        json.dumps([_entry(org_b, agent_b, old_token)])
    )
    new_lookup = parse_memory_credentials(
        json.dumps([_entry(org_b, agent_b, new_token)])
    )
    token_map = {old_token: (str(org_b), str(agent_b))}
    with _running_server(token_map) as (server, base_url):
        old_client, old_http = _build_client(base_url, old_lookup)
        new_client, new_http = _build_client(base_url, new_lookup)
        try:
            hot, _ = _requests_for(org_b, agent_b)
            assert await old_client.get_hot_memories(hot) == []
            server.rotate(old_token, new_token, str(org_b), str(agent_b))
            with pytest.raises(MemoryHttpError) as exc:
                await old_client.get_hot_memories(hot)
            assert exc.value.status_code == 401
            assert not isinstance(exc.value, MemoryHttpForbidden)
            assert await new_client.get_hot_memories(hot) == []
        finally:
            await old_http.aclose()
            await new_http.aclose()
        seen = server.snapshot()
    assert [r["token"] for r in seen] == [old_token, old_token, new_token]
    assert [r["org_header"] for r in seen] == [str(org_b), str(org_b), str(org_b)]
