"""Unit tests for the two-tenant C2B probe.

The edge and the Console BFF are an in-process HTTP server; the memory adapter
is a fake executor that accepts only the expected ``dev-tool.sh v1 memory-http``
command and dispatches the stdin request through the real client module. Every
leg, every negative, the poll timeout, the 503 retry, the empty-candidate and
skip-candidate controls, the foreign-404 payload, the credential boundary, and
the lifecycle guard are exercised without Docker.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

INFRA = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


b2_probe = _load("ibex_b2_probe", INFRA / "scripts" / "probes" / "b2_probe.py")
b2_memory_client = _load(
    "ibex_b2_memory_client_for_probe",
    INFRA / "scripts" / "probes" / "b2_memory_client.py",
)

ORG_A = "11111111-1111-4111-8111-111111111111"
AGENT_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ORG_B = "22222222-2222-4222-8222-222222222222"
AGENT_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
PAT_A = "pat-a-secret-value-0001"
PAT_B = "pat-b-secret-value-0002"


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
        self.foreign_404_payload: dict[str, object] | None = None
        self.trace_always_503 = False
        self.trace_503_once = False
        self.trace_never_found = False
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
        parsed = urllib.parse.urlsplit(request.full_url)
        path = parsed.path
        method = request.get_method()
        headers = {key.lower(): value for key, value in request.header_items()}
        payload = json.loads(request.data) if request.data else None
        principal = self._principal(headers.get("authorization"))

        if path == "/v1/memories" and method == "POST":
            if principal is None:
                status = self.write_without_token_status
                if status == 401:
                    return self._json(401, {"detail": {"code": "MISSING_TOKEN"}})
                return self._json(
                    status,
                    {
                        "data": {
                            "id": str(uuid.uuid4()),
                            "org_id": ORG_A,
                            "agent_id": AGENT_A,
                            "content": "forced",
                        },
                        "meta": {},
                    },
                )
            if payload["agent_id"] != principal["agent"]:
                return self._json(403, {"detail": {"code": "AGENT_SCOPE_REQUIRED"}})
            memory_id = str(uuid.uuid4())
            self.memories[memory_id] = {
                "id": memory_id,
                "org": principal["org"],
                "agent_id": principal["agent"],
                "content": payload["content"],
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
                        "content": payload["content"],
                    },
                    "meta": {"processing_time_ms": 1},
                },
            )

        if path == "/v1/memories/search" and method == "POST":
            if principal is None:
                return self._json(401, {"detail": {"code": "MISSING_TOKEN"}})
            org_header = headers.get("x-ibex-org-id")
            if org_header and org_header != principal["org"]:
                status = self.search_org_mismatch_status
                if status == 403:
                    return self._json(
                        403,
                        {
                            "detail": {
                                "code": self.search_org_mismatch_code,
                                "message": "header does not match the token org",
                            }
                        },
                    )
            elif not org_header and self.search_without_header_status != 200:
                return self._json(self.search_without_header_status, {"detail": {"code": "FORCED"}})
            memory_id = self.latest.get(payload["agent_id"])
            results = []
            if memory_id:
                memory = self.memories[memory_id]
                similarity = 0.95 if payload["query"] == memory["content"] else 0.82
                results.append(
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
                )
            return self._json(200, {"data": {"results": results}})

        return self._json(404, {"detail": {"code": "NOT_FOUND"}})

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

    def chat(self, handler, headers: dict[str, str], request_id: str) -> tuple[int, dict[str, object]]:
        principal = self._principal(headers.get("authorization"))
        if principal is None:
            status = self.unauth_chat_status
            if status == 200:
                return 200, {"choices": [{"message": {"role": "assistant", "content": "forced"}}]}
            return status, {"error": {"code": "UNAUTHENTICATED", "message": "auth required"}}
        agent = headers.get("x-ibex-agent-id")
        if agent != principal["agent"]:
            status = self.cross_org_chat_status
            if status == 200:
                return 200, {"choices": [{"message": {"role": "assistant", "content": "forced"}}]}
            return status, {"error": {"code": "AGENT_FORBIDDEN", "message": "agent not in org"}}
        skip = headers.get("x-ibex-skip-memory", "").strip().lower() in {"1", "true", "yes", "on"}
        run_id = str(uuid.uuid4())
        if skip:
            candidates = []
            sections = ["content", "events"]
            if self.skip_candidates:
                latest = self.latest.get(agent)
                if latest:
                    candidates = [self._candidate(latest)]
                sections = ["content", "events"]
            else:
                sections = ["content", "events", "candidates", "score_explanation"]
        else:
            latest = self.latest.get(agent)
            candidates = [] if (latest is None or self.omit_positive_candidate) else [self._candidate(latest)]
            sections = ["content", "events", "spans", "directives"]
            if not candidates:
                sections = ["content", "events", "candidates", "score_explanation"]
        item = {
            "request_id": request_id,
            "run_id": run_id,
            "agent_id": agent,
            "session_id": None,
            "status": "ok",
            "started_at": "2026-01-01T00:00:00+00:00",
            "ended_at": "2026-01-01T00:00:01+00:00",
        }
        self.traces[request_id] = item
        self.details[run_id] = {**item, "unavailable_sections": sections, "candidates": candidates}
        return 200, {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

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

    def trace_list(self, query: dict[str, list[str]]) -> tuple[int, dict[str, object]]:
        self.trace_list_calls += 1
        if self.trace_always_503:
            return 503, {"error": {"code": "SERVICE_DEGRADED", "message": "unavailable"}}
        if self.trace_503_once and self.trace_list_calls == 1:
            return 503, {"error": {"code": "SERVICE_DEGRADED", "message": "unavailable"}}
        if self.trace_never_found:
            return 200, {"items": []}
        request_id = (query.get("request_id") or [None])[0]
        item = self.traces.get(request_id)
        return 200, {"items": [item] if item else []}

    def memory_detail(self, memory_id: str, principal: dict[str, str] | None):
        memory = self.memories.get(memory_id)
        if principal is None or memory is None or memory["org"] != principal["org"]:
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
            return
        if path == "/v1/chat/completions":
            request_id = headers.get("x-request-id") or str(uuid.uuid4())
            status, payload = self.server.backend.chat(self, headers, request_id)
            response_headers = {
                "X-Request-ID": request_id,
                "X-IBEX-Context-Fallback": "false",
                "X-IBEX-Memories-Injected": "1",
            }
            self._json(status, payload, response_headers)
            return
        self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found"}})

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        backend = self.server.backend
        principal = backend.session_principal(self)
        if path == "/api/operator/context":
            if principal is None:
                self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})
                return
            # The real BFF strips org_id from this payload (see
            # services/console/server/api/operator/context.get.ts), so the probe
            # must not depend on it here.
            self._json(
                200,
                {
                    "schema_version": "operator.context.v1",
                    "role": "owner",
                    "org_name": "Tenant",
                    "org_slug": "tenant",
                    "org_status": "active",
                    "observed_at": "2026-01-01T00:00:00+00:00",
                },
            )
            return
        if path.startswith("/api/operator/agents/"):
            agent_id = path.rsplit("/", 1)[-1]
            if principal is None:
                self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})
                return
            if agent_id == principal["agent"]:
                self._json(200, {"id": agent_id})
            else:
                self._json(404, {"error": {"code": "NOT_FOUND", "message": "agent not found"}})
            return
        if path == "/api/operator/traces":
            if principal is None:
                self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})
                return
            status, payload = backend.trace_list(query)
            self._json(status, payload)
            return
        if path.startswith("/api/operator/traces/runs/"):
            if principal is None:
                self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})
                return
            run_id = path.rsplit("/", 1)[-1]
            detail = backend.details.get(run_id)
            if detail is None:
                self._json(404, {"error": {"code": "NOT_FOUND", "message": "run not found"}})
            else:
                self._json(200, detail)
            return
        if path.startswith("/api/operator/memories/"):
            memory_id = path.rsplit("/", 1)[-1]
            if principal is None:
                self._json(401, {"error": {"code": "UNAUTHENTICATED", "message": "no session"}})
                return
            status, payload = backend.memory_detail(memory_id, principal)
            self._json(status, payload)
            return
        self._json(404, {"error": {"code": "NOT_FOUND", "message": "not found"}})


class FakeExecutor:
    def __init__(self, backend: Backend):
        self.backend = backend
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], stdin_text: str, timeout: float):
        expected = ["bash", str(b2_probe.DEV_TOOL), "v1", "memory-http"]
        if argv != expected:
            raise AssertionError(f"unexpected adapter command: {argv!r}")
        self.calls.append(argv)
        payload = json.loads(stdin_text)
        envelope = b2_memory_client.handle_request(payload, opener=self.backend.opener())
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope), stderr="")


def edge_factory(origin: str, ca_file: str | None, timeout: float):
    return b2_probe.EdgeTransport(
        origin,
        ca_file,
        timeout,
        opener_factory=lambda jar: urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        ),
    )


class ProbeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = Backend()
        self.server = FakeHTTPServer(self.backend)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.tmp = Path("/tmp/opencode") / f"b2-probe-{uuid.uuid4().hex}"
        self.tmp.mkdir(parents=True)
        self.ca_file = self.tmp / "ca.crt"
        self.ca_file.write_text("test-ca", encoding="utf-8")
        self.input_path = str(self.tmp / "input.json")
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        for path in sorted(self.tmp.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        if self.tmp.exists():
            self.tmp.rmdir()

    def config(self, **overrides: object) -> dict[str, object]:
        config: dict[str, object] = {
            "edge_origin": self.origin,
            "ca_file": str(self.ca_file),
            "orgs": {
                "a": b2_probe.OrgConfig("a", PAT_A, ORG_A, AGENT_A),
                "b": b2_probe.OrgConfig("b", PAT_B, ORG_B, AGENT_B),
            },
            "timeout_seconds": 2.0,
            "poll_seconds": 0.05,
            "inventory_file": None,
        }
        config.update(overrides)
        return config

    def run_probe(self, **overrides: object) -> tuple[dict[str, object], FakeExecutor]:
        executor = FakeExecutor(self.backend)
        probe = b2_probe.Probe(
            self.config(**overrides),
            input_path=self.input_path,
            command="python3 infra/scripts/probes/b2_probe.py input.json",
            edge_factory=edge_factory,
            executor=executor,
            identity={
                "commit": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
                "dirty": False,
                "dirty_digest": None,
                "dirty_basis": "test",
            },
            evidence_root=self.tmp / "evidence",
        )
        evidence = probe.run()
        return evidence, executor

    def evidence_text(self, evidence: dict[str, object]) -> str:
        self.assertIsInstance(evidence["source"], dict)
        matches = list((self.tmp / "evidence").glob("*/run.json"))
        self.assertEqual(len(matches), 1)
        return matches[0].read_text(encoding="utf-8")

    # -- positives ------------------------------------------------------

    def test_complete_two_tenant_journey(self):
        evidence, executor = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        for name in ("write", "search", "chat", "console", "skip", "auth"):
            self.assertEqual(evidence["legs"][name]["status"], "pass", (name, evidence["legs"][name]))
        self.assertEqual(evidence["legs"]["write"]["unauthenticated_status"], 401)
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_status"], 403)
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_code"], "ORG_MISMATCH")
        self.assertTrue(evidence["legs"]["search"]["without_header_found"])
        self.assertEqual(evidence["legs"]["chat"]["final_rank"], 1)
        self.assertEqual(evidence["legs"]["console"]["foreign_status"], 404)
        self.assertGreaterEqual(evidence["legs"]["chat"]["memories_injected"], 1)
        self.assertEqual(
            executor.calls,
            [["bash", str(b2_probe.DEV_TOOL), "v1", "memory-http"]] * len(executor.calls),
        )
        self.assertTrue(executor.calls)
        raw = self.evidence_text(evidence)
        self.assertNotIn(PAT_A, raw)
        self.assertNotIn(PAT_B, raw)
        self.assertNotIn("blue ceramic mugs", raw)
        self.assertNotIn("red stapler", raw)
        self.assertNotIn(PAT_A, evidence["command"])
        self.assertTrue((self.tmp / "evidence").is_dir())

    # -- each negative --------------------------------------------------

    def test_unauthenticated_write_must_be_401(self):
        self.backend.write_without_token_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["legs"]["write"]["status"], "fail")
        self.assertIn("unauthenticated write returned 200", evidence["legs"]["write"]["message"])

    def test_org_mismatch_search_must_be_403(self):
        self.backend.search_org_mismatch_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["search"]["status"], "fail")
        self.assertIn("org-mismatch search returned 200", evidence["legs"]["search"]["message"])

    def test_control_search_without_header_must_find_the_memory(self):
        self.backend.search_without_header_status = 404
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["search"]["status"], "fail")
        self.assertIn("returned 404", evidence["legs"]["search"]["message"])

    def test_unauthenticated_chat_must_be_401(self):
        self.backend.unauth_chat_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["auth"]["status"], "fail")
        self.assertIn("unauthenticated chat returned 200", evidence["legs"]["auth"]["message"])

    def test_cross_org_agent_must_be_403(self):
        self.backend.cross_org_chat_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["auth"]["status"], "fail")
        self.assertIn("cross-org agent chat returned 200", evidence["legs"]["auth"]["message"])

    # -- poll and trace failures ---------------------------------------

    def test_missing_run_times_out_as_a_failure_not_zero(self):
        self.backend.trace_never_found = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("poll window", evidence["legs"]["chat"]["message"])
        self.assertGreaterEqual(self.backend.trace_list_calls, 1)

    def test_trace_list_503_retries_then_fails_not_zero(self):
        self.backend.trace_always_503 = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("503", evidence["legs"]["chat"]["message"])
        self.assertGreaterEqual(self.backend.trace_list_calls, 2)

    def test_positive_chat_without_a_candidate_fails(self):
        self.backend.omit_positive_candidate = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("included, ranked", evidence["legs"]["chat"]["message"])

    def test_skip_with_a_candidate_row_fails(self):
        self.backend.skip_candidates = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("carried candidates", evidence["legs"]["skip"]["message"])

    def test_foreign_404_payload_with_a_tenant_identifier_fails(self):
        self.backend.foreign_404_payload = {
            "error": {"code": "NOT_FOUND", "message": "Memory not found"},
            "agent_id": AGENT_B,
        }
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["console"]["status"], "fail")
        self.assertIn("agent id", evidence["legs"]["console"]["message"])

    # -- credential boundary and guard ---------------------------------

    def test_credentials_never_reach_argv_or_evidence(self):
        evidence, executor = self.run_probe()
        for argv in executor.calls:
            joined = " ".join(argv)
            self.assertNotIn(PAT_A, joined)
            self.assertNotIn(PAT_B, joined)
        raw = self.evidence_text(evidence)
        for secret in (PAT_A, PAT_B, "blue ceramic mugs", "red stapler", "ibex_session"):
            self.assertNotIn(secret, raw)
        self.assertNotIn(PAT_A, evidence["command"])



    # -- identity preflight --------------------------------------------

    def test_identity_mismatch_aborts_before_any_leg(self):
        self.backend.login_org_override = ORG_B
        evidence, executor = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "identity")
        self.assertEqual(evidence["legs"], {})
        self.assertEqual(executor.calls, [])
        self.assertEqual(self.backend.trace_list_calls, 0)

    # -- retry then success --------------------------------------------

    def test_trace_list_503_once_then_succeeds(self):
        self.backend.trace_503_once = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["chat"]["status"], "pass")
        self.assertGreaterEqual(evidence["legs"]["chat"]["trace_retries_503"], 1)
        self.assertGreaterEqual(evidence["legs"]["chat"]["trace_attempts"], 2)

    # -- evidence ------------------------------------------------------

    def test_evidence_records_run_md_and_elapsed(self):
        evidence, _ = self.run_probe()
        directory = next((self.tmp / "evidence").iterdir())
        self.assertTrue((directory / "run.json").is_file())
        markdown = (directory / "run.md").read_text(encoding="utf-8")
        self.assertIn("status: **complete**", markdown)
        self.assertIn("| write | pass |", markdown)
        self.assertGreaterEqual(evidence["elapsed_seconds"], 0)
        self.assertEqual(evidence["schema"], b2_probe.SCHEMA)

    def test_declared_inventory_is_recorded_with_its_digest(self):
        inventory = self.tmp / "images.json"
        inventory.write_text('{"services": [{"name": "memory"}]}', encoding="utf-8")
        evidence, _ = self.run_probe(inventory_file=str(inventory))
        self.assertEqual(evidence["image_inventory"]["status"], "declared")
        self.assertEqual(
            evidence["image_inventory"]["sha256"],
            __import__("hashlib").sha256(inventory.read_bytes()).hexdigest(),
        )
        self.assertEqual(evidence["image_inventory"]["contents"], {"services": [{"name": "memory"}]})
        self.assertIn("not observed", evidence["image_inventory"]["provenance"])
        self.assertEqual(evidence["runStatus"], "complete")

    def test_unreadable_inventory_aborts_before_any_leg(self):
        evidence, executor = self.run_probe(inventory_file=str(self.tmp / "absent.json"))
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "input")
        self.assertEqual(executor.calls, [])


class ConfigTests(unittest.TestCase):
    """The input file is the only credential channel; pin its contract."""

    def setUp(self) -> None:
        self.tmp = Path("/tmp/opencode") / f"b2-config-{uuid.uuid4().hex}"
        self.tmp.mkdir(parents=True)
        self.addCleanup(self._cleanup)
        self.pat_a = self.tmp / "a.pat"
        self.pat_b = self.tmp / "b.pat"
        self.pat_a.write_text(f"  {PAT_A}\n", encoding="utf-8")
        self.pat_b.write_text(PAT_B, encoding="utf-8")
        self.ca = self.tmp / "ca.crt"
        self.ca.write_text("test-ca", encoding="utf-8")

    def _cleanup(self) -> None:
        for path in sorted(self.tmp.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        if self.tmp.exists():
            self.tmp.rmdir()

    def write_input(self, **overrides: object) -> str:
        payload: dict[str, object] = {
            "edge_origin": "https://localhost:443",
            "ca_file": str(self.ca),
            "orgs": {
                "a": {"pat_file": str(self.pat_a), "org_id": ORG_A, "agent_id": AGENT_A},
                "b": {"pat_file": str(self.pat_b), "org_id": ORG_B, "agent_id": AGENT_B},
            },
        }
        payload.update(overrides)
        path = self.tmp / "input.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def test_loads_credentials_only_from_the_named_files(self):
        config = b2_probe.load_config(self.write_input())
        self.assertEqual(config["orgs"]["a"].pat, PAT_A)
        self.assertEqual(config["orgs"]["b"].pat, PAT_B)
        self.assertEqual(config["timeout_seconds"], b2_probe.DEFAULT_TIMEOUT_SECONDS)
        self.assertEqual(config["poll_seconds"], b2_probe.DEFAULT_POLL_SECONDS)
        self.assertIsNone(config["inventory_file"])

    def test_missing_required_field_is_an_input_error(self):
        path = self.write_input()
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        del payload["orgs"]["b"]["agent_id"]
        Path(path).write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(path)
        self.assertEqual(caught.exception.step, "input")
        self.assertIn("orgs.b.agent_id", caught.exception.message)

    def test_non_uuid_org_id_is_refused(self):
        path = self.write_input()
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        payload["orgs"]["a"]["org_id"] = "not-a-uuid"
        Path(path).write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(path)

    def test_empty_pat_file_is_refused(self):
        self.pat_b.write_text("   \n", encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("empty", caught.exception.message)

    def test_absent_pat_file_is_refused_without_echoing_the_path_contents(self):
        self.pat_b.unlink()
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("org b", caught.exception.message)

    def test_non_positive_timeout_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(timeout_seconds=0))

    def test_non_https_edge_origin_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input(edge_origin="http://localhost:443"))
        self.assertIn("https", caught.exception.message)

    def test_edge_origin_with_user_information_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(edge_origin="https://user:pw@localhost:443"))

    def test_missing_ca_file_is_refused_before_any_request(self):
        self.ca.unlink()
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("ca_file", caught.exception.message)

    def test_production_edge_transport_requires_https_and_a_readable_ca(self):
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("http://localhost:443", str(self.ca), 1.0)
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("https://localhost:443", str(self.tmp / "absent.crt"), 1.0)
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("https://user:pw@localhost:443", str(self.ca), 1.0)

    def test_non_string_inventory_file_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(inventory_file=7))


class SourceIdentityTests(unittest.TestCase):
    """The pure-Python git reader: no subprocess, and correct index framing."""

    def setUp(self) -> None:
        self.root = Path("/tmp/opencode") / f"b2-git-{uuid.uuid4().hex}"
        self.root.mkdir(parents=True)
        self.addCleanup(self._cleanup)
        (self.root / ".git").mkdir()
        self.commit = "1" * 40
        (self.root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (self.root / ".git" / "refs" / "heads").mkdir(parents=True)
        (self.root / ".git" / "refs" / "heads" / "main").write_text(self.commit + "\n", encoding="utf-8")

    def _cleanup(self) -> None:
        for path in sorted(self.root.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        if self.root.exists():
            self.root.rmdir()

    @staticmethod
    def _blob_sha(data: bytes) -> str:
        return __import__("hashlib").sha1(b"blob %d\0" % len(data) + data).hexdigest()

    @staticmethod
    def _entry(path: str, blob_sha: str) -> bytes:
        raw = path.encode("utf-8")
        flags = len(raw) & 0x0FFF
        fixed = b"\0" * 40 + bytes.fromhex(blob_sha) + flags.to_bytes(2, "big")
        assert len(fixed) == 62
        total = ((62 + len(raw) + 1 + 7) // 8) * 8
        return fixed + raw + b"\0" * (total - 62 - len(raw))

    def write_index(self, entries: list[tuple[str, str]]) -> None:
        body = b"".join(self._entry(path, sha) for path, sha in entries)
        header = b"DIRC" + (2).to_bytes(4, "big") + len(entries).to_bytes(4, "big")
        (self.root / ".git" / "index").write_bytes(header + body)

    def test_reads_a_commit_and_a_clean_tree(self):
        (self.root / "ab").write_text("one", encoding="utf-8")
        (self.root / "dir" / "file.txt").parent.mkdir()
        (self.root / "dir" / "file.txt").write_text("two", encoding="utf-8")
        self.write_index(
            [
                ("ab", self._blob_sha(b"one")),
                ("dir/file.txt", self._blob_sha(b"two")),
            ]
        )
        identity = b2_probe.source_identity(self.root)
        self.assertEqual(identity["commit"], self.commit)
        self.assertFalse(identity["dirty"])
        self.assertIsNone(identity["dirty_digest"])

    def test_index_framing_handles_a_path_whose_length_is_already_aligned(self):
        # ``ab`` makes 62 + 2 a multiple of eight, the case where a short path
        # costs a full eight-byte terminator. If the reader advanced by 64 the
        # second entry would be misread and the digest would change.
        (self.root / "ab").write_text("one", encoding="utf-8")
        (self.root / "second").write_text("two", encoding="utf-8")
        self.write_index(
            [
                ("ab", self._blob_sha(b"one")),
                ("second", self._blob_sha(b"two")),
            ]
        )
        identity = b2_probe.source_identity(self.root)
        self.assertFalse(identity["dirty"], identity)

    def test_modified_and_missing_tracked_files_are_dirty(self):
        (self.root / "ab").write_text("changed", encoding="utf-8")
        self.write_index([("ab", self._blob_sha(b"one")), ("gone", self._blob_sha(b"x"))])
        identity = b2_probe.source_identity(self.root)
        self.assertTrue(identity["dirty"])
        self.assertEqual(len(identity["dirty_digest"]), 64)

    def test_unreadable_repository_degrades_without_raising(self):
        (self.root / ".git" / "HEAD").unlink()
        identity = b2_probe.source_identity(self.root)
        self.assertIsNone(identity["commit"])
        self.assertTrue(identity["dirty_basis"].startswith("unavailable"))


class GuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = (INFRA / "scripts" / "probes" / "b2_probe.py").read_text(encoding="utf-8")
        self.tree = ast.parse(self.source)

    def test_no_lifecycle_verb_in_a_definition_or_assignment(self):
        verbs = {
            "build",
            "start",
            "stop",
            "restart",
            "backup",
            "restore",
            "reconcile",
            "recover",
            "arbitrate",
            "launch",
            "teardown",
            "destroy",
            "provision",
            "migrate",
            "bootstrap",
        }
        names: list[str] = []
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        names.append(target.id)
                    elif isinstance(target, ast.Attribute):
                        names.append(target.attr)
        for name in names:
            segments = [segment for segment in name.lower().split("_") if segment]
            overlap = verbs.intersection(segments)
            self.assertFalse(overlap, f"{name} contains a lifecycle verb {sorted(overlap)}")

    def test_the_only_subprocess_call_is_the_memory_adapter(self):
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(self.tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent
        subprocess_calls: list[str] = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            if not isinstance(function, ast.Attribute):
                continue
            owner = function.value
            if isinstance(owner, ast.Name) and owner.id == "subprocess":
                enclosing = node
                while enclosing in parents and not isinstance(
                    enclosing, (ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    enclosing = parents[enclosing]
                subprocess_calls.append(getattr(enclosing, "name", "<module>"))
        self.assertEqual(subprocess_calls, ["run"], self.source.count("subprocess"))

    def test_no_shell_execution_helpers(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                if isinstance(owner, ast.Name) and owner.id == "os":
                    self.assertNotIn(node.func.attr, {"system", "popen"})
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"Popen"})


if __name__ == "__main__":
    unittest.main()
