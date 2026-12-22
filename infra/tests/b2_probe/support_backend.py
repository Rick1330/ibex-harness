"""The fake installation's decisions.

``Backend`` is the scenario state machine: it decides what the edge, the Console
BFF and the memory service answer for each tenant, and every switch a falsifier
flips lives on it. Payload shapes come from ``support_payloads``; the HTTP
surface that publishes it is ``support_server``.
"""

from __future__ import annotations

import copy
import json
import uuid

from support_env import AGENT_A, AGENT_B, ORG_A, ORG_B, PAT_A, PAT_B
from support_http import FakeResponse, MemoryCall, skips_memory
from support_payloads import (
    SPAN_CONTEXT_ASSEMBLE,
    memory_result,
    override_field,
    override_nullable_field,
    trace_candidate,
    trace_detail,
    trace_envelope,
    trace_item,
)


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
        # None means a fresh UUID per write; a test may set a malformed value.
        self.write_id: str | None = None
        self.exact_similarity = 0.95
        self.detail_calls = 0
        # Scenario switches.
        self.write_without_token_status = 401
        self.search_org_mismatch_status = 403
        self.search_org_mismatch_code = "ORG_MISMATCH"
        self.search_org_mismatch_legacy_detail = False
        self.search_without_header_status = 200
        self.unauth_chat_status = 401
        self.cross_org_chat_status = 403
        self.omit_positive_candidate = False
        self.skip_candidates = False
        self.skip_candidate_second_poll = False
        self.skip_forbidden_headers: set[str] = set()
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
        self.list_trace_override: str | None = None
        self.detail_run_override: str | None = None
        self.detail_request_override: str | None = None
        self.detail_trace_override: str | None = None
        self.detail_agent_override: str | None = None
        self.detail_started_override: str | None = None
        self.detail_ended_override: str | None = None
        self.error_code_override: str | None = None
        self.evidence_schema_override: str | None = None
        self.capture_mode_override: str | None = None
        self.source_watermark_override: str | None = None
        self.omit_positive_assembly = False
        self.drop_context_span = False
        self.skip_context_span = False
        self.detail_always_503 = False
        self.search_cross_tenant_leak = False
        self.cross_search_body_mode: str | None = None
        self.cross_search_empty = False
        self.executor_exit_code = 0
        self.publication_state_override: str | None = None
        self.completeness_override: str | None = None
        self.sample_decision_override: str | None = None
        self.detail_status_override: str | None = None
        self.login_org_override: str | None = None
        self.skip_publication_transition = False
        self.skip_identity_change_on_second_read = False
        self.skip_capture_change_on_second_read = False
        self.transition_reads: dict[str, int] = {}
        self.transition_states: list[str] = []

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
        call = MemoryCall(request)
        if call.method == "POST" and call.path == "/v1/memories":
            return self._write_memory(call)
        if call.method == "POST" and call.path == "/v1/memories/search":
            return self._search_memory(call)
        return self._json(404, {"error": {"code": "NOT_FOUND"}})

    def _write_memory(self, call: MemoryCall) -> FakeResponse:
        principal = self._principal(call.header("authorization"))
        if principal is None:
            return self._unauthenticated_write()
        if call.payload["agent_id"] != principal["agent"]:
            return self._json(403, {"error": {"code": "AGENT_SCOPE_REQUIRED"}})
        memory_id = self.write_id if self.write_id is not None else str(uuid.uuid4())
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
            return self._json(401, {"error": {"code": "MISSING_TOKEN"}})
        return self._json(
            self.write_without_token_status,
            {
                "data": {"id": str(uuid.uuid4()), "org_id": ORG_A, "agent_id": AGENT_A, "content": "forced"},
                "meta": {},
            },
        )

    def _search_memory(self, call: MemoryCall) -> FakeResponse:
        principal = self._principal(call.header("authorization"))
        if principal is None:
            return self._json(401, {"error": {"code": "MISSING_TOKEN"}})
        forced = self._forced_search_response(call.header("x-ibex-org-id"), principal)
        if forced is not None:
            return forced
        if self._is_cross_tenant_query(call.payload, principal):
            if self.cross_search_body_mode is not None:
                return self._malformed_search(self.cross_search_body_mode)
            if self.cross_search_empty:
                return self._json(200, {"data": {"results": []}})
        return self._json(200, {"data": {"results": self._search_results(call.payload, principal)}})

    def _is_cross_tenant_query(self, payload, principal) -> bool:
        query = payload.get("query")
        return any(
            memory["content"] == query and memory["org"] != principal["org"]
            for memory in self.memories.values()
        )

    def _malformed_search(self, mode: str) -> FakeResponse:
        if mode == "html":
            return FakeResponse(
                200,
                b"<html><body>upstream error</body></html>",
                {"Content-Type": "text/html"},
            )
        payloads = {
            "empty-object": {},
            "no-results": {"data": {}},
            "results-not-list": {"data": {"results": "not-a-list"}},
        }
        return self._json(200, payloads[mode])

    def _forced_search_response(self, org_header, principal) -> FakeResponse | None:
        if org_header is None:
            if self.search_without_header_status == 200:
                return None
            return self._json(self.search_without_header_status, {"error": {"code": "FORCED"}})
        if org_header == principal["org"]:
            return None
        if self.search_org_mismatch_status != 403:
            return None
        body_key = "detail" if self.search_org_mismatch_legacy_detail else "error"
        return self._json(
            403,
            {
                body_key: {
                    "code": self.search_org_mismatch_code,
                    "message": "header does not match the token org",
                }
            },
        )

    def _search_results(self, payload, principal) -> list[dict[str, object]]:
        if self.search_cross_tenant_leak:
            for memory in self.memories.values():
                if memory["content"] == payload["query"] and memory["org"] != principal["org"]:
                    return [memory_result(memory, 0.99)]
        memory_id = self.latest.get(payload["agent_id"])
        if not memory_id:
            return []
        memory = self.memories[memory_id]
        similarity = self.exact_similarity if payload["query"] == memory["content"] else 0.82
        return [memory_result(memory, similarity)]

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
        return self._successful_chat(request_id, agent, skips_memory(headers))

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
        item = trace_item(request_id, run_id, agent)
        self._apply_list_overrides(item)
        detail = trace_detail(item, sections, candidates, skip)
        self._apply_detail_overrides(detail, skip)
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
        if self.list_trace_override is not None:
            item["trace_id"] = self.list_trace_override

    def _scenario_candidates(self, agent: str, skip: bool):
        latest = self.latest.get(agent)
        if skip:
            return self._skip_scenario(latest)
        candidates = [] if (latest is None or self.omit_positive_candidate) else [trace_candidate(latest)]
        sections = ["content", "events", "directives"]
        if not candidates:
            sections = ["content", "events", "candidates", "score_explanation", "assembly"]
        return candidates, sections

    def _skip_scenario(self, latest):
        candidates = [] if not self.skip_candidates or latest is None else [trace_candidate(latest)]
        sections = ["content", "events", "candidates", "score_explanation", "assembly"]
        if self.skip_candidates:
            sections = ["content", "events"]
        return candidates, sections

    def _apply_detail_overrides(self, detail: dict[str, object], skip: bool) -> None:
        """Apply one scenario's overrides, one concern per applier."""
        self._apply_detail_identity(detail)
        self._apply_detail_status(detail)
        self._apply_detail_timing(detail)
        self._apply_detail_spans(detail, skip)
        self._apply_detail_assembly(detail)
        self._apply_detail_delivery(detail)
        self._apply_detail_capture(detail)

    def _apply_detail_identity(self, detail: dict[str, object]) -> None:
        override_field(detail, "run_id", self.detail_run_override)
        override_field(detail, "request_id", self.detail_request_override)
        override_field(detail, "trace_id", self.detail_trace_override)
        override_nullable_field(detail, "agent_id", self.detail_agent_override)

    def _apply_detail_status(self, detail: dict[str, object]) -> None:
        override_field(detail, "error_code", self.error_code_override)
        override_field(detail, "status", self.detail_status_override)

    def _apply_detail_timing(self, detail: dict[str, object]) -> None:
        override_field(detail, "started_at", self.detail_started_override)
        override_field(detail, "ended_at", self.detail_ended_override)

    def _apply_detail_spans(self, detail: dict[str, object], skip: bool) -> None:
        if self.drop_context_span:
            detail["spans"] = [span for span in detail["spans"] if span["operation_kind"] != "context.assemble"]
        if skip and self.skip_context_span:
            detail["spans"] = [*detail["spans"], copy.deepcopy(SPAN_CONTEXT_ASSEMBLE)]

    def _apply_detail_assembly(self, detail: dict[str, object]) -> None:
        if self.omit_positive_assembly:
            detail["assembly"] = None

    def _apply_detail_delivery(self, detail: dict[str, object]) -> None:
        evidence = detail["evidence"]
        override_field(evidence, "publication_state", self.publication_state_override)
        override_field(evidence, "completeness", self.completeness_override)
        override_field(evidence, "sample_decision", self.sample_decision_override)

    def _apply_detail_capture(self, detail: dict[str, object]) -> None:
        evidence = detail["evidence"]
        override_field(evidence, "schema_version", self.evidence_schema_override)
        override_field(evidence, "capture_mode", self.capture_mode_override)
        override_field(evidence, "source_watermark", self.source_watermark_override)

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

    def _schema_version(self) -> str:
        return self.list_schema_override or "operator.trace-list.v1"

    def _trace_page(self, item, cursor):
        if self.trace_never_found or item is None:
            return trace_envelope([], False, None, self._schema_version())
        if cursor is None and self.truncated_no_cursor:
            return trace_envelope([], True, None, self._schema_version())
        if cursor is None and self.paginate_match:
            return trace_envelope([], True, "cursor-2", self._schema_version())
        return trace_envelope([item], False, None, self._schema_version())

    def run_detail(self, run_id: str) -> dict[str, object] | None:
        self.detail_calls += 1
        if self.detail_always_503:
            return "503"
        detail = self.details.get(run_id)
        if detail is None:
            return None
        body = copy.deepcopy(detail)
        self._apply_skip_read_scenario(run_id, body)
        if self.skip_candidate_second_poll:
            self._publish_second_poll(run_id, body)
        return body

    def _apply_skip_read_scenario(self, run_id: str, body: dict[str, object]) -> None:
        """Model a change between the skip leg's two reads, for falsifiers."""
        if not self._watches_skip_transition(run_id):
            return
        first = self._record_transition_read(run_id)
        self._apply_publication_transition(body, first)
        self._apply_identity_transition(body, first)
        self._apply_capture_transition(body, first)

    def _watches_skip_transition(self, run_id: str) -> bool:
        return run_id in self.skip_runs and any(
            (
                self.skip_publication_transition,
                self.skip_identity_change_on_second_read,
                self.skip_capture_change_on_second_read,
            )
        )

    def _record_transition_read(self, run_id: str) -> bool:
        reads = self.transition_reads.get(run_id, 0) + 1
        self.transition_reads[run_id] = reads
        return reads < 2

    def _apply_publication_transition(self, body: dict[str, object], first: bool) -> None:
        if not self.skip_publication_transition:
            return
        state = "pending" if first else "published"
        self.transition_states.append(state)
        evidence = body["evidence"]
        evidence["publication_state"] = state
        evidence["source_watermark"] = "not_provided" if first else "outbox:1"

    def _apply_identity_transition(self, body: dict[str, object], first: bool) -> None:
        if self.skip_identity_change_on_second_read and not first:
            body["run_id"] = str(uuid.uuid4())

    def _apply_capture_transition(self, body: dict[str, object], first: bool) -> None:
        if self.skip_capture_change_on_second_read and not first:
            body["unavailable_sections"] = [*body["unavailable_sections"], "tools"]

    def _publish_second_poll(self, run_id: str, body: dict[str, object]) -> None:
        if run_id not in self.skip_runs:
            return
        self.detail_reads[run_id] = self.detail_reads.get(run_id, 0) + 1
        if self.detail_reads[run_id] < 2:
            return
        latest = self.latest.get(str(body.get("agent_id")))
        if latest:
            body["candidates"] = [trace_candidate(latest)]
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


def _first(query: dict[str, list[str]], name: str):
    return (query.get(name) or [None])[0]


def _may_read(memory: dict[str, object] | None, principal: dict[str, str] | None) -> bool:
    if principal is None or memory is None:
        return False
    return memory["org"] == principal["org"]
