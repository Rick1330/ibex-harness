"""In-process fakes for the two-tenant C2B probe tests.

One fake backend stands in for the edge, the Console BFF and the memory service,
and one HTTP server exposes it on loopback. The memory adapter is a fake executor
that accepts only the expected ``dev-tool.sh v1 memory-http`` command and
dispatches the stdin request through the real client module.

This module holds fixtures only. Every assertion lives in the ``test_*.py``
modules next to it.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

INFRA = Path(__file__).resolve().parents[2]
PROBES = INFRA / "scripts" / "probes"
if str(PROBES) not in sys.path:
    sys.path.insert(0, str(PROBES))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


b2_probe = _load("ibex_b2_probe", PROBES / "b2_probe.py")
b2_memory_client = _load("ibex_b2_memory_client_for_probe", PROBES / "b2_memory_client.py")

ORG_A = "11111111-1111-4111-8111-111111111111"
AGENT_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ORG_B = "22222222-2222-4222-8222-222222222222"
AGENT_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
PAT_A = "pat-a-secret-value-0001"
PAT_B = "pat-b-secret-value-0002"
TS = "2026-01-01T00:00:00+00:00"
EVIDENCE = {
    "schema_version": "evidence.run.v1",
    "capture_mode": "metadata",
    "completeness": "complete",
    "sample_decision": "included",
    "freshness": "fresh",
    "retention": "unknown",
    "source": "postgres.evidence_runs",
    "source_watermark": "outbox:1",
    "publication_state": "published",
    "observed_at": TS,
}


def _evidence(**overrides: object) -> dict[str, object]:
    return {**copy.deepcopy(EVIDENCE), **overrides}


def _first(query: dict[str, list[str]], name: str):
    return (query.get(name) or [None])[0]


def _skips_memory(headers) -> bool:
    return headers.get("x-ibex-skip-memory", "").strip().lower() in {"1", "true", "yes", "on"}


def _may_read(memory: dict[str, object] | None, principal: dict[str, str] | None) -> bool:
    if principal is None or memory is None:
        return False
    return memory["org"] == principal["org"]


def _echo_applies(scope: str, skip: bool) -> bool:
    if scope == "all":
        return True
    if scope == "chat":
        return not skip
    return scope == "skip" and skip


class FakeResponse:
    def __init__(self, status: int, body: bytes, headers: dict[str, str] | None = None):
        self._body = body
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}
        self._position = 0

    def read(self, limit: int = -1) -> bytes:
        if limit < 0:
            data = self._body[self._position :]
            self._position = len(self._body)
            return data
        data = self._body[self._position : self._position + limit]
        self._position += len(data)
        return data

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc_info: object) -> bool:
        return False


class _MemoryCall:
    """One decoded request the adapter would have sent to the memory service."""

    def __init__(self, request) -> None:
        parsed = urllib.parse.urlsplit(request.full_url)
        self.path = parsed.path
        self.method = request.get_method()
        self.headers = {key.lower(): value for key, value in request.header_items()}
        self.payload = json.loads(request.data) if request.data else None

    def header(self, name: str):
        return self.headers.get(name.lower())


class Backend:
    def __init__(self) -> None:
        self.pats = {
            PAT_A: {"key": "a", "org": ORG_A, "agent": AGENT_A},
            PAT_B: {"key": "b", "org": ORG_B, "agent": AGENT_B},
        }
        self.sessions: dict[str, dict[str, str]] = {}
        self.memories: dict[str, dict[str, object]] = {}
        self.latest: dict[str, str] = {}
        self.traces: dict[str, dict[str, object]] = {}
        self.details: dict[str, dict[str, object]] = {}
        self.skip_runs: set[str] = set()
        self.detail_reads: dict[str, int] = {}
        self.trace_list_calls = 0
        # Scenario switches.
        self.write_without_token_status = 401
        self.search_org_mismatch_status = 403
        self.search_org_mismatch_code = "ORG_MISMATCH"
        self.search_without_header_status = 200
        self.unauth_chat_status = 401
        self.cross_org_chat_status = 403
        self.omit_positive_candidate = False
        self.skip_candidates = False
        self.skip_candidate_second_poll = False
        self.skip_injected_override = False
        self.request_echo_override: str | None = None
        self.request_echo_scope = "all"
        self.detail_not_object = False
        self.executor_garbage = False
        self.foreign_404_payload: dict[str, object] | None = None
        self.trace_always_503 = False
        self.trace_503_once = False
        self.trace_never_found = False
        self.paginate_match = False
        self.truncated_no_cursor = False
        self.list_schema_override: str | None = None
        self.list_agent_override: str | None = None
        self.list_request_override: str | None = None
        self.detail_run_override: str | None = None
        self.detail_request_override: str | None = None
        self.detail_agent_override: str | None = None
        self.publication_state_override: str | None = None
        self.completeness_override: str | None = None
        self.detail_status_override: str | None = None
        self.login_org_override: str | None = None

    # -- memory adapter -------------------------------------------------

    def opener(self):
        def _open(request, timeout=None):
            return self._memory_response(request)

        return _open

    def _principal(self, authorization: str | None):
        if not authorization:
            return None
        prefix, _, value = authorization.partition(" ")
        if prefix.lower() != "bearer":
            return None
        return self.pats.get(value.strip())

    def _memory_response(self, request) -> FakeResponse:
        call = _MemoryCall(request)
        if call.method == "POST" and call.path == "/v1/memories":
            return self._write_memory(call)
        if call.method == "POST" and call.path == "/v1/memories/search":
            return self._search_memory(call)
        return self._json(404, {"detail": {"code": "NOT_FOUND"}})

    def _write_memory(self, call: _MemoryCall) -> FakeResponse:
        principal = self._principal(call.header("authorization"))
        if principal is None:
            return self._unauthenticated_write()
        if call.payload["agent_id"] != principal["agent"]:
            return self._json(403, {"detail": {"code": "AGENT_SCOPE_REQUIRED"}})
        memory_id = str(uuid.uuid4())
        self.memories[memory_id] = {
            "id": memory_id,
            "org": principal["org"],
            "agent_id": principal["agent"],
            "content": call.payload["content"],
            "tombstoned": False,
            "status": "active",
        }
        self.latest[principal["agent"]] = memory_id
        return self._json(
            201,
            {
                "data": {
                    "id": memory_id,
                    "org_id": principal["org"],
                    "agent_id": principal["agent"],
                    "content": call.payload["content"],
                },
                "meta": {"processing_time_ms": 1},
            },
        )

    def _unauthenticated_write(self) -> FakeResponse:
        if self.write_without_token_status == 401:
            return self._json(401, {"detail": {"code": "MISSING_TOKEN"}})
        return self._json(
            self.write_without_token_status,
            {
                "data": {"id": str(uuid.uuid4()), "org_id": ORG_A, "agent_id": AGENT_A, "content": "forced"},
                "meta": {},
            },
        )

    def _search_memory(self, call: _MemoryCall) -> FakeResponse:
        principal = self._principal(call.header("authorization"))
        if principal is None:
            return self._json(401, {"detail": {"code": "MISSING_TOKEN"}})
        forced = self._forced_search_response(call.header("x-ibex-org-id"), principal)
        if forced is not None:
            return forced
        return self._json(200, {"data": {"results": self._search_results(call.payload)}})

    def _forced_search_response(self, org_header, principal) -> FakeResponse | None:
        if org_header is None:
            if self.search_without_header_status == 200:
                return None
            return self._json(self.search_without_header_status, {"detail": {"code": "FORCED"}})
        if org_header == principal["org"]:
            return None
        if self.search_org_mismatch_status != 403:
            return None
        return self._json(
            403,
            {"detail": {"code": self.search_org_mismatch_code, "message": "header does not match the token org"}},
        )

    def _search_results(self, payload) -> list[dict[str, object]]:
        memory_id = self.latest.get(payload["agent_id"])
        if not memory_id:
            return []
        memory = self.memories[memory_id]
        similarity = 0.95 if payload["query"] == memory["content"] else 0.82
        return [
            {
                "memory": {
                    "id": memory_id,
                    "agent_id": memory["agent_id"],
                    "org_id": memory["org"],
                    "content": memory["content"],
                },
                "similarity": similarity,
                "rank": 1,
                "source": "vector",
            }
        ]

    # -- edge / BFF -----------------------------------------------------

    def login(self, pat: str):
        principal = self.pats.get(pat)
        if principal is None:
            return None
        session = uuid.uuid4().hex
        self.sessions[session] = principal
        return session, principal

    def session_principal(self, handler) -> dict[str, str] | None:
        cookie = handler.headers.get("Cookie", "")
        for part in cookie.split(";"):
            name, _, value = part.strip().partition("=")
            if name == "ibex_session":
                return self.sessions.get(value)
        return None

    def chat(self, headers, request_id: str) -> tuple[int, dict[str, object]]:
        principal = self._principal(headers.get("authorization"))
        if principal is None:
            return self._unauthenticated_chat()
        agent = headers.get("x-ibex-agent-id")
        if agent != principal["agent"]:
            return self._forbidden_chat()
        return self._successful_chat(request_id, agent, _skips_memory(headers))

    def _unauthenticated_chat(self) -> tuple[int, dict[str, object]]:
        if self.unauth_chat_status == 200:
            return 200, {"choices": [{"message": {"role": "assistant", "content": "forced"}}]}
        return self.unauth_chat_status, {"error": {"code": "UNAUTHENTICATED", "message": "auth required"}}

    def _forbidden_chat(self) -> tuple[int, dict[str, object]]:
        if self.cross_org_chat_status == 200:
            return 200, {"choices": [{"message": {"role": "assistant", "content": "forced"}}]}
        return self.cross_org_chat_status, {"error": {"code": "AGENT_FORBIDDEN", "message": "agent not in org"}}

    def _successful_chat(self, request_id: str, agent: str, skip: bool):
        run_id = str(uuid.uuid4())
        candidates, sections = self._scenario_candidates(agent, skip)
        item = self._item(request_id, run_id, agent)
        self._apply_list_overrides(item)
        detail = self._detail(item, sections, candidates)
        self._apply_detail_overrides(detail)
        if skip:
            self.skip_runs.add(run_id)
        self.traces[request_id] = item
        self.details[run_id] = detail
        return 200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

    def _apply_list_overrides(self, item: dict[str, object]) -> None:
        if self.list_request_override is not None:
            item["request_id"] = self.list_request_override
        if self.list_agent_override is not None:
            item["agent_id"] = None if self.list_agent_override == "__null__" else self.list_agent_override

    def _scenario_candidates(self, agent: str, skip: bool):
        latest = self.latest.get(agent)
        if skip:
            return self._skip_scenario(latest)
        candidates = [] if (latest is None or self.omit_positive_candidate) else [self._candidate(latest)]
        sections = ["content", "events", "spans", "directives", "assembly"]
        if not candidates:
            sections = ["content", "events", "candidates", "score_explanation", "assembly"]
        return candidates, sections

    def _skip_scenario(self, latest):
        candidates = [] if not self.skip_candidates or latest is None else [self._candidate(latest)]
        sections = ["content", "events", "candidates", "score_explanation", "assembly"]
        if self.skip_candidates:
            sections = ["content", "events"]
        return candidates, sections

    def _apply_detail_overrides(self, detail: dict[str, object]) -> None:
        if self.detail_run_override is not None:
            detail["run_id"] = self.detail_run_override
        if self.detail_request_override is not None:
            detail["request_id"] = self.detail_request_override
        if self.detail_agent_override is not None:
            detail["agent_id"] = None if self.detail_agent_override == "__null__" else self.detail_agent_override
        if self.detail_status_override is not None:
            detail["status"] = self.detail_status_override
        evidence = detail["evidence"]
        if self.publication_state_override is not None:
            evidence["publication_state"] = self.publication_state_override
        if self.completeness_override is not None:
            evidence["completeness"] = self.completeness_override

    def _item(self, request_id: str, run_id: str, agent: str) -> dict[str, object]:
        return {
            "trace_id": f"trace-{run_id[:8]}",
            "run_id": run_id,
            "request_id": request_id,
            "agent_id": agent,
            "session_id": None,
            "checkpoint_id": None,
            "status": "ok",
            "error_code": None,
            "started_at": TS,
            "ended_at": TS,
            "duration_ms": 1000,
            "evidence": _evidence(),
        }

    @staticmethod
    def _detail(item: dict[str, object], sections: list[str], candidates: list[dict[str, object]]):
        return {
            **copy.deepcopy(item),
            "schema_version": "operator.trace-detail.v1",
            "unavailable_sections": sections,
            "spans": [],
            "assembly": None,
            "candidates": candidates,
            "directive": None,
            "tools": [],
            "score_schema_note": None,
        }

    @staticmethod
    def _candidate(memory_id: str) -> dict[str, object]:
        return {
            "memory_id": memory_id,
            "retrieval_rank": 0,
            "final_rank": 1,
            "delta_rank": 1,
            "category": "factual",
            "token_estimate": 10,
            "exclusion": "included",
            "score_schema": "interim_v1",
            "composite_score": 0.9,
        }

    def _envelope(self, items: list[dict[str, object]], truncated: bool, next_cursor: str | None):
        return {
            "schema_version": self.list_schema_override or "operator.trace-list.v1",
            "query_grammar_version": "operator.trace-query.v1",
            "items": items,
            "next_cursor": next_cursor,
            "truncated": truncated,
            "matched_count": len(items),
            "returned_count": len(items),
            "observed_at": TS,
            "query_start": TS,
            "query_end": TS,
            "limit": 100,
        }

    def trace_list(self, query: dict[str, list[str]]) -> tuple[int, dict[str, object]]:
        self.trace_list_calls += 1
        unavailable = self._trace_list_unavailable()
        if unavailable is not None:
            return unavailable
        request_id = _first(query, "request_id")
        item = self.traces.get(request_id) if request_id else None
        return 200, self._trace_page(item, _first(query, "cursor"))

    def _trace_list_unavailable(self):
        if self.trace_always_503:
            return 503, {"error": {"code": "SERVICE_DEGRADED", "message": "unavailable"}}
        if self.trace_503_once and self.trace_list_calls == 1:
            return 503, {"error": {"code": "SERVICE_DEGRADED", "message": "unavailable"}}
        return None

    def _trace_page(self, item, cursor):
        if self.trace_never_found or item is None:
            return self._envelope([], False, None)
        if cursor is None and self.truncated_no_cursor:
            return self._envelope([], True, None)
        if cursor is None and self.paginate_match:
            return self._envelope([], True, "cursor-2")
        return self._envelope([item], False, None)

    def run_detail(self, run_id: str) -> dict[str, object] | None:
        detail = self.details.get(run_id)
        if detail is None:
            return None
        body = copy.deepcopy(detail)
        if self.skip_candidate_second_poll:
            self._publish_second_poll(run_id, body)
        return body

    def _publish_second_poll(self, run_id: str, body: dict[str, object]) -> None:
        if run_id not in self.skip_runs:
            return
        self.detail_reads[run_id] = self.detail_reads.get(run_id, 0) + 1
        if self.detail_reads[run_id] < 2:
            return
        latest = self.latest.get(str(body.get("agent_id")))
        if latest:
            body["candidates"] = [self._candidate(latest)]
            body["unavailable_sections"] = ["content", "events"]

    def memory_detail(self, memory_id: str, principal: dict[str, str] | None):
        memory = self.memories.get(memory_id)
        if not _may_read(memory, principal):
            if self.foreign_404_payload is not None:
                return 404, self.foreign_404_payload
            return 404, {"error": {"code": "NOT_FOUND", "message": "Memory not found"}}
        return 200, memory

    @staticmethod
    def _json(status: int, payload: object) -> FakeResponse:
        return FakeResponse(status, json.dumps(payload).encode("utf-8"))


class FakeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, backend: Backend):
        super().__init__(("127.0.0.1", 0), Handler)
        self.backend = backend


class Handler(BaseHTTPRequestHandler):
    server: FakeHTTPServer

    def log_message(self, *args: object) -> None:  # noqa: D401 - silence test server
        return

    def _json(self, status: int, payload: object, headers: dict[str, str] | None = None) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw)
        except ValueError:
            return {}

    def do_POST(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        headers = {key.lower(): value for key, value in self.headers.items()}
        if path == "/api/operator/session/login":
            self._post_login()
            return
        if path == "/v1/chat/completions":
            self._post_chat(headers)
            return
        self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found"}})

    def _post_login(self) -> None:
        pat = str(self._body().get("pat", ""))
        result = self.server.backend.login(pat)
        if result is None:
            self._json(401, {"error": {"code": "INVALID_TOKEN", "message": "bad token"}})
            return
        session, principal = result
        reported_org = self.server.backend.login_org_override or principal["org"]
        self._json(
            200,
            {"status": "ok", "provisional": False, "org_id": reported_org, "csrf_token": "csrf"},
            {"Set-Cookie": f"ibex_session={session}; Path=/; HttpOnly"},
        )

    def _post_chat(self, headers) -> None:
        request_id = headers.get("x-request-id") or str(uuid.uuid4())
        status, payload = self.server.backend.chat(headers, request_id)
        self._json(status, payload, self._chat_headers(request_id, _skips_memory(headers)))

    def _chat_headers(self, request_id: str, skip: bool) -> dict[str, str]:
        if skip:
            injected = "1" if self.server.backend.skip_injected_override else "0"
        else:
            injected = "1"
        return {
            "X-Request-ID": self._echoed_request_id(request_id, skip),
            "X-IBEX-Context-Fallback": "false",
            "X-IBEX-Memories-Injected": injected,
        }

    def _echoed_request_id(self, request_id: str, skip: bool) -> str:
        backend = self.server.backend
        if not _echo_applies(backend.request_echo_scope, skip):
            return request_id
        return backend.request_echo_override or request_id

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        principal = self.server.backend.session_principal(self)
        route = self._route(parsed.path)
        if route is None:
            self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found"}})
            return
        route(parsed.path, query, principal)

    def _route(self, path: str):
        if path == "/api/operator/context":
            return self._get_context
        if path == "/api/operator/traces":
            return self._get_traces
        if path.startswith("/api/operator/agents/"):
            return self._get_agent
        if path.startswith("/api/operator/traces/runs/"):
            return self._get_run
        if path.startswith("/api/operator/memories/"):
            return self._get_memory
        return None

    def _unauthorised(self) -> None:
        self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})

    def _get_context(self, path: str, query, principal) -> None:
        if principal is None:
            self._unauthorised()
            return
        self._json(
            200,
            {
                "schema_version": "operator.context.v1",
                "role": "owner",
                "org_name": "Tenant",
                "org_slug": "tenant",
                "org_status": "active",
                "observed_at": TS,
            },
        )

    def _get_agent(self, path: str, query, principal) -> None:
        agent_id = path.rsplit("/", 1)[-1]
        if principal is None:
            self._unauthorised()
            return
        if agent_id == principal["agent"]:
            self._json(200, {"id": agent_id})
        else:
            self._json(404, {"error": {"code": "NOT_FOUND", "message": "agent not found"}})

    def _get_traces(self, path: str, query, principal) -> None:
        if principal is None:
            self._unauthorised()
            return
        status, payload = self.server.backend.trace_list(query)
        self._json(status, payload)

    def _get_run(self, path: str, query, principal) -> None:
        if principal is None:
            self._unauthorised()
            return
        run_id = path.rsplit("/", 1)[-1]
        if self.server.backend.detail_not_object:
            self._json(200, [])
            return
        detail = self.server.backend.run_detail(run_id)
        if detail is None:
            self._json(404, {"error": {"code": "NOT_FOUND", "message": "run not found"}})
        else:
            self._json(200, detail)

    def _get_memory(self, path: str, query, principal) -> None:
        memory_id = path.rsplit("/", 1)[-1]
        if principal is None:
            self._unauthorised()
            return
        status, payload = self.server.backend.memory_detail(memory_id, principal)
        self._json(status, payload)


class FakeExecutor:
    def __init__(self, backend: Backend):
        self.backend = backend
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], stdin_text: str, timeout: float):
        expected = ["bash", str(b2_probe.DEV_TOOL), "v1", "memory-http"]
        if argv != expected:
            raise AssertionError(f"unexpected adapter command: {argv!r}")
        self.calls.append(argv)
        if self.backend.executor_garbage:
            return SimpleNamespace(returncode=0, stdout="not json", stderr="")
        payload = json.loads(stdin_text)
        envelope = b2_memory_client.handle_request(payload, opener=self.backend.opener())
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")
