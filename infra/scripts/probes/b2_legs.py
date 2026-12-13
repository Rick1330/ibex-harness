"""The observation legs of the C2B probe.

Each leg receives the probe orchestrator and records one narrow observation. The
legs never start, stop or mutate the installation; they write probe memories and
chat turns through the published edge and the fixed memory adapter, then read the
trace evidence the platform produced for those requests.
"""

from __future__ import annotations

import json
import urllib.parse
import uuid
from dataclasses import dataclass
from datetime import timedelta, timezone
from typing import Any

import b2_constants as const
import b2_search
import b2_trace as trace
from b2_errors import ProbeFailure

def _require_uuid(value: str, step: str, field: str) -> None:
    """Refuse an identifier before it is interpolated into an edge path.

    The write path feeds ``data.id`` into ``/api/operator/memories/{id}``; the
    search path already requires a UUID for the same field. A non-UUID value
    would either address a different same-origin path or raise an uncaught URL
    error after the observation exists.
    """
    try:
        uuid.UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProbeFailure(step, f"{field} is not a UUID") from exc


SKIP_ABSENT_HEADERS = (
    ("X-IBEX-Memories-Injected", "x-ibex-memories-injected"),
    ("X-IBEX-Context-Tokens", "x-ibex-context-tokens"),
    ("X-IBEX-Context-Fallback", "x-ibex-context-fallback"),
)


def _iso(moment) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _write_memory(probe, org_key: str, content: str):
    org = probe.org(org_key)
    return probe.memory.call(
        "POST",
        "/v1/memories",
        headers={
            "Authorization": f"Bearer {org.pat}",
            "Content-Type": "application/json",
            "X-Idempotency-Key": str(uuid.uuid4()),
        },
        body={
            "agent_id": org.agent_id,
            "content": content,
            "category": "factual",
            "confidence": 0.9,
            "visibility": "agent",
            "tags": ["c2b-probe"],
        },
    )


def _search(probe, org_key: str, query: str, extra_headers: dict[str, str] | None = None):
    org = probe.org(org_key)
    headers = {
        "Authorization": f"Bearer {org.pat}",
        "Content-Type": "application/json",
    }
    headers.update(extra_headers or {})
    return probe.memory.call(
        "POST",
        "/v1/memories/search",
        headers=headers,
        body={"agent_id": org.agent_id, "query": query, "limit": 10},
    )


def _chat(probe, *headers: tuple[str, str], content: str):
    org = probe.org("a")
    merged = {
        "Authorization": f"Bearer {org.pat}",
        "X-IBEX-Agent-ID": org.agent_id,
        "Content-Type": "application/json",
    }
    merged.update(dict(headers))
    return probe.edge("a").call(
        "POST",
        "/v1/chat/completions",
        headers=merged,
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": content}]},
    )


def _memory_read(probe, org_key: str, memory_id: str):
    return probe.edge(org_key).call("GET", f"/api/operator/memories/{memory_id}")


def identity_step(probe) -> None:
    record: dict[str, Any] = {}
    for key in const.ORG_KEYS:
        record[key] = _identity_for_org(probe, key)
    probe.identity_record = record


def _identity_for_org(probe, key: str) -> dict[str, Any]:
    org = probe.org(key)
    try:
        transport = probe.edge_factory(
            probe.config["edge_origin"], probe.config["ca_file"], probe.config["timeout_seconds"]
        )
    except (ValueError, OSError) as exc:
        raise ProbeFailure("input", f"the edge transport could not be created: {type(exc).__name__}") from exc
    probe.transports[key] = transport
    login = transport.call(
        "POST",
        "/api/operator/session/login",
        headers={"Content-Type": "application/json"},
        body={"pat": org.pat},
    )
    probe.require(login.status == 200, "identity", f"org {key} login returned {login.status}")
    payload = login.json if isinstance(login.json, dict) else {}
    org_matches = str(payload.get("org_id", "")).lower() == org.org_id
    probe.require(org_matches, "identity", f"org {key} login identity does not match")
    context = transport.call("GET", "/api/operator/context")
    probe.require(context.status == 200, "identity", f"org {key} context returned {context.status}")
    agent = transport.call("GET", f"/api/operator/agents/{org.agent_id}")
    probe.require(agent.status == 200, "identity", f"org {key} agent read returned {agent.status}")
    agent_body = agent.json if isinstance(agent.json, dict) else {}
    agent_matches = str(agent_body.get("id", "")).lower() == org.agent_id
    probe.require(agent_matches, "identity", f"org {key} agent identity does not match")
    return {"org_id_matches": org_matches, "context_status": context.status, "agent_id_matches": agent_matches}


def _trace_query(probe, request_id: str) -> dict[str, str]:
    return {
        "request_id": request_id,
        "started_after": _iso(probe.started_at - timedelta(seconds=60)),
        "started_before": _iso(probe.utcnow() + timedelta(seconds=60)),
        "limit": "100",
    }


def _with_cursor(query: dict[str, str], cursor: str | None) -> dict[str, str]:
    if cursor is None:
        return query
    return {**query, "cursor": cursor}


def _list_page(probe, step: str, query: dict[str, str]):
    response = probe.edge("a").call("GET", f"/api/operator/traces?{urllib.parse.urlencode(query)}")
    if response.status == 503:
        raise trace.TraceListUnavailable()
    if response.status != 200:
        raise ProbeFailure(step, f"trace list returned {response.status}")
    return response.json


def _poll_trace(probe, step: str, query: dict[str, str]):
    try:
        item = trace.scan_pages(
            lambda cursor: _list_page(probe, step, _with_cursor(query, cursor)),
            query["request_id"],
            probe.org("a").agent_id,
            step,
        )
    except trace.TraceListUnavailable:
        return None, 1
    return item, 0


def _backoff_delay(probe, retries: int) -> float:
    """Bounded exponential backoff with jitter for a 503 retry."""
    exponent = min(max(retries - 1, 0), 5)
    capped = min(const.POLL_INTERVAL_SECONDS * (2 ** exponent), const.MAX_BACKOFF_SECONDS)
    return capped * (0.5 + 0.5 * probe.jitter())


def _wait_for_next_attempt(probe, step: str, deadline: float, retries_503: int) -> None:
    remaining = deadline - probe.monotonic()
    if remaining <= 0:
        if retries_503:
            raise ProbeFailure(step, "trace list kept returning 503 until the poll window elapsed")
        raise ProbeFailure(step, "the trace was not observable before the poll window elapsed")
    delay = _backoff_delay(probe, retries_503) if retries_503 else const.POLL_INTERVAL_SECONDS
    probe.sleep(min(delay, remaining))


def wait_for_trace(probe, step: str, request_id: str) -> dict[str, Any]:
    """Poll the bounded trace list until exactly one matching item appears."""
    query = _trace_query(probe, request_id)
    deadline = probe.monotonic() + float(probe.config["poll_seconds"])
    attempts = 0
    retries_503 = 0
    while True:
        attempts += 1
        item, retried = _poll_trace(probe, step, query)
        retries_503 += retried
        if item is not None:
            return {"item": item, "attempts": attempts, "retries_503": retries_503}
        _wait_for_next_attempt(probe, step, deadline, retries_503)


def _trace_detail(probe, step: str, run_id: str) -> Any:
    deadline = probe.monotonic() + float(probe.config["poll_seconds"])
    retries = 0
    while True:
        response = probe.edge("a").call("GET", f"/api/operator/traces/runs/{run_id}")
        if response.status == 503:
            retries += 1
            remaining = deadline - probe.monotonic()
            if remaining <= 0:
                raise ProbeFailure(step, "trace detail kept returning 503 until the poll window elapsed")
            probe.sleep(min(_backoff_delay(probe, retries), remaining))
            continue
        if response.status != 200:
            raise ProbeFailure(step, f"trace detail returned {response.status}")
        return response.json


def _expected_trace(probe, item: dict[str, Any]) -> trace.ExpectedTrace:
    return trace.ExpectedTrace(
        run_id=item["run_id"],
        request_id=item["request_id"],
        trace_id=item["trace_id"],
        agent_id=probe.org("a").agent_id,
    )


def _validated_detail(probe, step: str, item: dict[str, Any]) -> dict[str, Any]:
    detail = trace.validate_detail(_trace_detail(probe, step, item["run_id"]), step)
    trace.require_finished(detail, _expected_trace(probe, item), step)
    return detail


def leg_write(probe) -> dict[str, Any]:
    org = probe.org("a")
    response = _write_memory(probe, "a", probe.marker)
    probe.require(response.status == 201, "write", f"write returned {response.status}")
    data = response.json.get("data") if isinstance(response.json, dict) else None
    if not isinstance(data, dict):
        raise ProbeFailure("write", "write response has no data object")
    memory_id = data.get("id")
    probe.require(isinstance(memory_id, str) and bool(memory_id), "write", "write returned no data.id")
    _require_uuid(memory_id, "write", "data.id")
    org_matches = str(data.get("org_id", "")).lower() == org.org_id
    agent_matches = str(data.get("agent_id", "")).lower() == org.agent_id
    probe.require(org_matches, "write", "write echoed an unexpected org_id")
    probe.require(agent_matches, "write", "write echoed an unexpected agent_id")
    probe.memory_id = memory_id
    unauthenticated = probe.memory.call(
        "POST",
        "/v1/memories",
        headers={"Content-Type": "application/json"},
        body={"agent_id": org.agent_id, "content": "unauthenticated probe write", "category": "factual"},
    )
    probe.require(
        unauthenticated.status == 401, "write", f"unauthenticated write returned {unauthenticated.status}"
    )
    return {
        "http_status": response.status,
        "memory_id": memory_id,
        "org_id_matches": org_matches,
        "agent_id_matches": agent_matches,
        "unauthenticated_status": unauthenticated.status,
    }


def leg_search(probe) -> dict[str, Any]:
    probe.require(probe.memory_id is not None, "search", "the write leg produced no memory id")
    memory_id = probe.memory_id
    paraphrase = "Where are the blue ceramic mugs kept in the office kitchen?"
    response = _search(probe, "a", paraphrase)
    probe.require(response.status == 200, "search", f"search returned {response.status}")
    hit = b2_search.find_hit(response, memory_id, "search")
    probe.require(hit is not None, "search", "paraphrase search did not return the written memory")
    rank = hit.get("rank")
    probe.require(rank == 1, "search", f"paraphrase hit rank was {rank}, expected 1")
    similarity = hit.get("similarity")
    probe.require(isinstance(similarity, (int, float)), "search", "paraphrase hit has no similarity")
    similarity = float(similarity)
    probe.require(
        0.5 < similarity < 0.999, "search", f"paraphrase similarity {similarity} is outside (0.5, 0.999)"
    )
    control = _search(probe, "a", probe.marker)
    probe.require(control.status == 200, "search", f"control search returned {control.status}")
    control_hit = b2_search.find_hit(control, memory_id, "search")
    control_record = {
        "found": control_hit is not None,
        "rank": control_hit.get("rank") if control_hit else None,
        "similarity": round(float(control_hit.get("similarity")), 4)
        if control_hit and isinstance(control_hit.get("similarity"), (int, float))
        else None,
    }
    mismatch = _search(probe, "a", paraphrase, {"X-Ibex-Org-Id": str(uuid.uuid4())})
    probe.require(mismatch.status == 403, "search", f"org-mismatch search returned {mismatch.status}")
    mismatch_body = mismatch.json if isinstance(mismatch.json, dict) else {}
    detail = mismatch_body.get("detail") if isinstance(mismatch_body.get("detail"), dict) else {}
    probe.require(detail.get("code") == "ORG_MISMATCH", "search", "org-mismatch search did not report ORG_MISMATCH")
    without_header = _search(probe, "a", paraphrase)
    probe.require(
        without_header.status == 200, "search", f"search without the org header returned {without_header.status}"
    )
    found_without_header = b2_search.find_hit(without_header, memory_id, "search") is not None
    probe.require(found_without_header, "search", "search without the org header did not find the memory")
    return {
        "http_status": response.status,
        "paraphrase_rank": rank,
        "paraphrase_similarity": round(similarity, 4),
        "control": control_record,
        "org_mismatch_status": mismatch.status,
        "org_mismatch_code": detail.get("code"),
        "without_header_status": without_header.status,
        "without_header_found": found_without_header,
    }


def leg_chat(probe) -> dict[str, Any]:
    request_id = str(uuid.uuid4())
    response = _chat(
        probe,
        ("X-Request-ID", request_id),
        ("Idempotency-Key", str(uuid.uuid4())),
        content="What did the team note about the mugs kept in the office kitchen?",
    )
    probe.require(response.status == 200, "chat", f"chat returned {response.status}")
    probe.require(response.header("x-request-id") == request_id, "chat", "chat did not echo the request id")
    probe.require(
        response.header("x-ibex-context-fallback") == "false",
        "chat",
        f"chat reported context fallback {response.header('x-ibex-context-fallback')!r}",
    )
    probe.require(
        _injected(response) >= 1, "chat", f"chat injected {_injected(response)} memories, expected at least 1"
    )
    observed = wait_for_trace(probe, "chat", request_id)
    detail = _validated_detail(probe, "chat", observed["item"])
    probe.require(probe.memory_id is not None, "chat", "the write leg produced no memory id")
    candidate = trace.included_candidate(detail, probe.memory_id)
    probe.require(candidate is not None, "chat", "the written memory was not an included, ranked trace candidate")
    trace.require_positive_assembly(detail, "chat")
    return {
        "http_status": response.status,
        "request_id_echoed": True,
        "context_fallback": response.header("x-ibex-context-fallback"),
        "memories_injected": _injected(response),
        "run_id": observed["item"]["run_id"],
        "trace_id": observed["item"]["trace_id"],
        "trace_attempts": observed["attempts"],
        "trace_retries_503": observed["retries_503"],
        "attributed_candidates": 1,
        "final_rank": candidate["final_rank"],
        "assembly_total_ms": detail["assembly"]["total_ms"],
        "spans": [span["operation_kind"] for span in detail["spans"]],
        "delivery": detail["evidence"]["publication_state"],
        "freshness": detail["evidence"]["freshness"],
        "retention": detail["evidence"]["retention"],
        "source_watermark": detail["evidence"]["source_watermark"],
    }


def _injected(response) -> int:
    try:
        return int(response.header("x-ibex-memories-injected") or "-1")
    except ValueError:
        return -1


def _own_identity(body: Any, expected_id: str, expected_agent: str) -> bool:
    if not isinstance(body, dict):
        return False
    return (
        str(body.get("id", "")).lower() == expected_id
        and str(body.get("agent_id", "")).lower() == expected_agent
        and body.get("tombstoned") is False
    )


@dataclass(frozen=True)
class LeakCheck:
    """One response field to scan for identifiers that belong to another tenant."""

    step: str
    request_path: str
    forbidden: tuple[str, ...]


def _assert_no_foreign_identifiers(probe, response, check: LeakCheck) -> None:
    """Allow the top-level request-url echo; scan every other key and value for ids."""
    allowed_url = {
        check.request_path,
        probe.config["edge_origin"].rstrip("/") + check.request_path,
    }
    parsed = _parse_body(response.text)
    if parsed is _NON_JSON:
        _scan_text(probe, response.text, check)
        return
    if isinstance(parsed, dict):
        _scan_mapping(probe, parsed, allowed_url, check)
        return
    _scan_text(probe, json.dumps(parsed), check)


def _scan_mapping(probe, parsed: dict[str, Any], allowed_url: set[str], check: LeakCheck) -> None:
    for key, value in parsed.items():
        _scan_text(probe, key, check)
        if not _is_allowed_url_echo(key, value, allowed_url):
            _scan_text(probe, json.dumps(value, sort_keys=True), check)


def _is_allowed_url_echo(key: str, value: Any, allowed_url: set[str]) -> bool:
    if key != "url":
        return False
    return isinstance(value, str) and value in allowed_url


class _NonJson:
    pass


_NON_JSON = _NonJson()


def _parse_body(text: str) -> Any:
    try:
        return json.loads(text) if text else None
    except ValueError:
        return _NON_JSON


def _scan_text(probe, text: str, check: LeakCheck) -> None:
    lowered = text.lower()
    for identifier in check.forbidden:
        probe.require(
            identifier not in lowered,
            check.step,
            f"the response leaked a foreign identifier {identifier[:8]}…",
        )


def leg_console(probe) -> dict[str, Any]:
    probe.require(probe.memory_id is not None, "console", "the write leg produced no memory id")
    b_org, b_id = _console_fixture(probe)
    b_own_status = _console_own_read(probe, b_id, b_org.agent_id)
    b_own_search_status = _console_own_search(probe, b_id)
    b_cross_search_status = _console_cross_search(probe)
    foreign_status = _console_foreign_refusal(probe, b_id, b_org)
    a_own_status = _console_a_own_read(probe)
    b_reread_status = _console_b_reread(probe, b_id, b_org.agent_id)
    return {
        "b_fixture_org_matches": True,
        "b_fixture_agent_matches": True,
        "b_own_status": b_own_status,
        "b_own_identity_matches": True,
        "b_own_search_status": b_own_search_status,
        "b_own_search_found": True,
        "b_cross_search_status": b_cross_search_status,
        "b_cross_search_found_a": False,
        "foreign_status": foreign_status,
        "foreign_leaked_identifiers": False,
        "a_own_status": a_own_status,
        "a_own_identity_matches": True,
        "b_reread_status": b_reread_status,
    }


def _console_fixture(probe):
    """Write the org B fixture memory and return the org and its memory id."""
    b_org = probe.org("b")
    b_fixture = _write_memory(probe, "b", probe.b_marker)
    probe.require(b_fixture.status == 201, "console", f"tenant B fixture write returned {b_fixture.status}")
    b_id = _fixture_echo(probe, b_fixture, b_org)
    probe.b_memory_id = b_id
    return b_org, b_id


def _fixture_echo(probe, b_fixture, b_org) -> str:
    """The fixture write must echo the identity of the tenant that wrote it."""
    fixture_data = b_fixture.json.get("data") if isinstance(b_fixture.json, dict) else None
    if not isinstance(fixture_data, dict):
        raise ProbeFailure("console", "tenant B fixture response has no data object")
    b_id = fixture_data.get("id")
    probe.require(isinstance(b_id, str) and bool(b_id), "console", "tenant B fixture has no id")
    _require_uuid(b_id, "console", "tenant B fixture id")
    probe.require(
        str(fixture_data.get("org_id", "")).lower() == b_org.org_id,
        "console",
        "tenant B fixture write echoed an unexpected org_id",
    )
    probe.require(
        str(fixture_data.get("agent_id", "")).lower() == b_org.agent_id,
        "console",
        "tenant B fixture write echoed an unexpected agent_id",
    )
    return b_id


def _console_own_read(probe, b_id: str, b_agent_id: str) -> int:
    """Org B reads its own memory through its own session."""
    b_own = _memory_read(probe, "b", b_id)
    probe.require(b_own.status == 200, "console", f"org B own-memory read returned {b_own.status}")
    probe.require(
        _own_identity(b_own.json, b_id, b_agent_id),
        "console",
        "org B own-memory read did not match its identity",
    )
    return b_own.status


def _console_own_search(probe, b_id: str) -> int:
    """Org B's own search finds the memory org B just wrote."""
    b_own_search = _search(probe, "b", probe.b_marker)
    probe.require(b_own_search.status == 200, "console", f"org B own search returned {b_own_search.status}")
    probe.require(
        b2_search.find_hit(b_own_search, b_id, "console") is not None,
        "console",
        "org B own search did not return its own memory",
    )
    return b_own_search.status


def _console_cross_search(probe) -> int:
    """Org B's search for org A's marker must not return org A's memory."""
    b_cross_search = _search(probe, "b", probe.marker)
    probe.require(b_cross_search.status == 200, "console", f"org B cross search returned {b_cross_search.status}")
    probe.require(
        b2_search.find_hit(b_cross_search, probe.memory_id, "console") is None,
        "console",
        "org B search returned org A's memory; tenant isolation is broken",
    )
    return b_cross_search.status


def _console_foreign_refusal(probe, b_id: str, b_org) -> int:
    """Org A reading org B's memory is refused without leaking an identifier."""
    foreign_path = f"/api/operator/memories/{b_id}"
    foreign = _memory_read(probe, "a", b_id)
    probe.require(foreign.status == 404, "console", f"org A read of org B memory returned {foreign.status}")
    check = LeakCheck(
        step="console",
        request_path=foreign_path,
        forbidden=(b_org.org_id, b_org.agent_id, b_id.lower()),
    )
    _assert_no_foreign_identifiers(probe, foreign, check)
    return foreign.status


def _console_a_own_read(probe) -> int:
    """Org A still reads its own memory through its own session."""
    a_own = _memory_read(probe, "a", probe.memory_id)
    probe.require(a_own.status == 200, "console", f"org A own-memory read returned {a_own.status}")
    probe.require(
        _own_identity(a_own.json, probe.memory_id, probe.org("a").agent_id),
        "console",
        "org A own-memory read did not match its identity",
    )
    return a_own.status


def _console_b_reread(probe, b_id: str, b_agent_id: str) -> int:
    """Org B's second read of its own memory is unchanged."""
    b_again = _memory_read(probe, "b", b_id)
    probe.require(b_again.status == 200, "console", f"org B own-memory re-read returned {b_again.status}")
    probe.require(
        _own_identity(b_again.json, b_id, b_agent_id),
        "console",
        "org B own-memory re-read did not match its identity",
    )
    return b_again.status


def _skip_signature(detail: dict[str, Any]) -> tuple:
    """The immutable capture and identity of one skip observation.

    Delivery state, watermark, freshness, retention and the read timestamp are
    deliberately excluded: they are observations, not capture identity, and a
    legitimate pending-to-published transition must not make an unchanged
    capture look like a different one. Everything that decides the zero is
    compared.
    """
    evidence = detail["evidence"]
    return (
        detail["run_id"],
        detail["request_id"],
        detail["trace_id"],
        detail["agent_id"],
        detail["status"],
        detail["error_code"],
        tuple(candidate["memory_id"] for candidate in detail["candidates"]),
        detail["assembly"],
        tuple(sorted(detail["unavailable_sections"])),
        tuple(sorted(span["operation_kind"] for span in detail["spans"])),
        evidence["completeness"],
        evidence["capture_mode"],
        evidence["sample_decision"],
        evidence["source"],
    )


def leg_skip(probe) -> dict[str, Any]:
    identity = probe.identity_record or {}
    probe.require(
        identity.get("a", {}).get("org_id_matches") is True,
        "skip",
        "the expected org session was not validated before the skip leg",
    )
    request_id = str(uuid.uuid4())
    response = _chat(
        probe,
        ("X-Request-ID", request_id),
        ("Idempotency-Key", str(uuid.uuid4())),
        ("X-IBEX-Skip-Memory", "true"),
        content="This turn must not include any stored memory.",
    )
    probe.require(response.status == 200, "skip", f"skip chat returned {response.status}")
    probe.require(response.header("x-request-id") == request_id, "skip", "skip chat did not echo the request id")
    for name, lookup in SKIP_ABSENT_HEADERS:
        probe.require(
            response.header(lookup) is None,
            "skip",
            f"skip response carried {name}, which a skip request omits",
        )
    observed = wait_for_trace(probe, "skip", request_id)
    first = _validated_detail(probe, "skip", observed["item"])
    trace.require_complete_capture(first, "skip")
    trace.assert_skip_zero(first, "skip")
    second = _validated_detail(probe, "skip", observed["item"])
    trace.require_complete_capture(second, "skip")
    trace.assert_skip_zero(second, "skip")
    probe.require(
        _skip_signature(first) == _skip_signature(second),
        "skip",
        "the two reads did not observe the same atomic capture",
    )
    evidence = second["evidence"]
    return {
        "http_status": response.status,
        "request_id_echoed": True,
        "headers_absent": [name for name, _lookup in SKIP_ABSENT_HEADERS],
        "run_id": observed["item"]["run_id"],
        "trace_id": observed["item"]["trace_id"],
        "trace_attempts": observed["attempts"],
        "trace_retries_503": observed["retries_503"],
        "candidates": 0,
        "assembly": None,
        "rechecked_empty": True,
        "unavailable_sections": sorted(second["unavailable_sections"]),
        "spans": [span["operation_kind"] for span in second["spans"]],
        "delivery": evidence["publication_state"],
        "freshness": evidence["freshness"],
        "retention": evidence["retention"],
        "source_watermark": evidence["source_watermark"],
    }


def leg_auth(probe) -> dict[str, Any]:
    unauthenticated = probe.edge("a").call(
        "POST",
        "/v1/chat/completions",
        headers={
            "X-IBEX-Agent-ID": probe.org("a").agent_id,
            "X-Request-ID": str(uuid.uuid4()),
            "Idempotency-Key": str(uuid.uuid4()),
            "Content-Type": "application/json",
        },
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": "unauthenticated probe"}]},
    )
    probe.require(
        unauthenticated.status == 401, "auth", f"unauthenticated chat returned {unauthenticated.status}"
    )
    cross_org = probe.edge("a").call(
        "POST",
        "/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {probe.org('a').pat}",
            "X-IBEX-Agent-ID": probe.org("b").agent_id,
            "X-Request-ID": str(uuid.uuid4()),
            "Idempotency-Key": str(uuid.uuid4()),
            "Content-Type": "application/json",
        },
        body={"model": "gpt-4o", "messages": [{"role": "user", "content": "cross-org agent probe"}]},
    )
    probe.require(cross_org.status == 403, "auth", f"cross-org agent chat returned {cross_org.status}")
    own_agent = _chat(
        probe,
        ("X-Request-ID", str(uuid.uuid4())),
        ("Idempotency-Key", str(uuid.uuid4())),
        content="own agent probe",
    )
    probe.require(own_agent.status == 200, "auth", f"own-agent chat returned {own_agent.status}")
    return {
        "unauthenticated_status": unauthenticated.status,
        "cross_org_status": cross_org.status,
        "own_agent_status": own_agent.status,
    }
