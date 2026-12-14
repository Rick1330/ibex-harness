"""The loopback HTTP surface the fake backend is published on.

The fake installation has two halves: the ``Backend`` state machine that decides
what an installation would answer, and this HTTP server that decodes a request
and encodes that answer. The handler holds no scenario logic; every decision is
a ``Backend`` method.
"""

from __future__ import annotations

import json
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support_backend import Backend
from support_http import skips_memory
from support_payloads import TS


def _echo_applies(scope: str, skip: bool) -> bool:
    if scope == "all":
        return True
    if scope == "chat":
        return not skip
    return scope == "skip" and skip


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
        self._json(status, payload, self._chat_headers(request_id, skips_memory(headers)))

    def _chat_headers(self, request_id: str, skip: bool) -> dict[str, str]:
        headers = {"X-Request-ID": self._echoed_request_id(request_id, skip)}
        if skip:
            # A skip request deliberately omits the three context headers; a
            # scenario may add one back to prove the probe fails when it appears.
            for name in self.server.backend.skip_forbidden_headers:
                headers[name] = "0"
            return headers
        headers["X-IBEX-Context-Fallback"] = "false"
        headers["X-IBEX-Memories-Injected"] = "1"
        return headers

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
        if detail == "503":
            self._json(503, {"error": {"code": "SERVICE_DEGRADED", "message": "unavailable"}})
            return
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
