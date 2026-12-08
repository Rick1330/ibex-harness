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
import b2_trace as trace
from b2_errors import ProbeFailure


def _iso(moment) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _find_hit(response, memory_id: str) -> dict[str, Any] | None:
    data = response.json.get("data") if isinstance(response.json, dict) else None
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return None
    for item in results:
        if not isinstance(item, dict):
            continue
        memory = item.get("memory") if isinstance(item.get("memory"), dict) else {}
        if str(memory.get("id", "")).lower() == memory_id:
            return item
    return None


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


def _search(probe, query: str, extra_headers: dict[str, str] | None = None):
    org = probe.org("a")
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


def _wait_for_next_attempt(probe, step: str, deadline: float, retries_503: int) -> None:
    remaining = deadline - probe.monotonic()
    if remaining > 0:
        probe.sleep(min(const.POLL_INTERVAL_SECONDS, remaining))
        return
    if retries_503:
        raise ProbeFailure(step, "trace list kept returning 503 until the poll window elapsed")
    raise ProbeFailure(step, "the trace was not observable before the poll window elapsed")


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
    while True:
        response = probe.edge("a").call("GET", f"/api/operator/traces/runs/{run_id}")
        if response.status == 503:
            remaining = deadline - probe.monotonic()
            if remaining <= 0:
                raise ProbeFailure(step, "trace detail kept returning 503 until the poll window elapsed")
            probe.sleep(min(const.POLL_INTERVAL_SECONDS, remaining))
            continue
        if response.status != 200:
            raise ProbeFailure(step, f"trace detail returned {response.status}")
        return response.json


def _validated_detail(probe, step: str, run_id: str, request_id: str) -> dict[str, Any]:
    detail = trace.validate_detail(_trace_detail(probe, step, run_id), step)
    expected = trace.ExpectedTrace(run_id=run_id, request_id=request_id, agent_id=probe.org("a").agent_id)
    trace.require_finished(detail, expected, step)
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
    response = _search(probe, paraphrase)
    probe.require(response.status == 200, "search", f"search returned {response.status}")
    hit = _find_hit(response, memory_id)
    probe.require(hit is not None, "search", "paraphrase search did not return the written memory")
    rank = hit.get("rank")
    probe.require(rank == 1, "search", f"paraphrase hit rank was {rank}, expected 1")
    similarity = hit.get("similarity")
    probe.require(isinstance(similarity, (int, float)), "search", "paraphrase hit has no similarity")
    similarity = float(similarity)
    probe.require(
        0.5 < similarity < 0.999, "search", f"paraphrase similarity {similarity} is outside (0.5, 0.999)"
    )
    control = _search(probe, probe.marker)
    probe.require(control.status == 200, "search", f"control search returned {control.status}")
    control_hit = _find_hit(control, memory_id)
    control_record = {
        "found": control_hit is not None,
        "rank": control_hit.get("rank") if control_hit else None,
        "similarity": round(float(control_hit.get("similarity")), 4)
        if control_hit and isinstance(control_hit.get("similarity"), (int, float))
        else None,
    }
    mismatch = _search(probe, paraphrase, {"X-Ibex-Org-Id": str(uuid.uuid4())})
    probe.require(mismatch.status == 403, "search", f"org-mismatch search returned {mismatch.status}")
    mismatch_body = mismatch.json if isinstance(mismatch.json, dict) else {}
    detail = mismatch_body.get("detail") if isinstance(mismatch_body.get("detail"), dict) else {}
    probe.require(detail.get("code") == "ORG_MISMATCH", "search", "org-mismatch search did not report ORG_MISMATCH")
    without_header = _search(probe, paraphrase)
    probe.require(
        without_header.status == 200, "search", f"search without the org header returned {without_header.status}"
    )
    found_without_header = _find_hit(without_header, memory_id) is not None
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
    run_id = observed["item"]["run_id"]
    detail = _validated_detail(probe, "chat", run_id, request_id)
    probe.require(probe.memory_id is not None, "chat", "the write leg produced no memory id")
    candidate = trace.included_candidate(detail, probe.memory_id)
    probe.require(candidate is not None, "chat", "the written memory was not an included, ranked trace candidate")
    return {
        "http_status": response.status,
        "request_id_echoed": True,
        "context_fallback": response.header("x-ibex-context-fallback"),
        "memories_injected": _injected(response),
        "run_id": run_id,
        "trace_attempts": observed["attempts"],
        "trace_retries_503": observed["retries_503"],
        "attributed_candidates": 1,
        "final_rank": candidate["final_rank"],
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
    """Allow the top-level request-url echo; scan every other field for ids."""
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
    b_org = probe.org("b")
    b_fixture = _write_memory(probe, "b", probe.b_marker)
    probe.require(b_fixture.status == 201, "console", f"tenant B fixture write returned {b_fixture.status}")
    fixture_data = b_fixture.json.get("data") if isinstance(b_fixture.json, dict) else None
    if not isinstance(fixture_data, dict):
        raise ProbeFailure("console", "tenant B fixture response has no data object")
    b_id = fixture_data.get("id")
    probe.require(isinstance(b_id, str) and bool(b_id), "console", "tenant B fixture has no id")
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
    probe.b_memory_id = b_id

    b_own = _memory_read(probe, "b", b_id)
    probe.require(b_own.status == 200, "console", f"org B own-memory read returned {b_own.status}")
    probe.require(
        _own_identity(b_own.json, b_id, b_org.agent_id),
        "console",
        "org B own-memory read did not match its identity",
    )

    foreign_path = f"/api/operator/memories/{b_id}"
    foreign = _memory_read(probe, "a", b_id)
    probe.require(foreign.status == 404, "console", f"org A read of org B memory returned {foreign.status}")
    check = LeakCheck(
        step="console",
        request_path=foreign_path,
        forbidden=(b_org.org_id, b_org.agent_id, b_id.lower()),
    )
    _assert_no_foreign_identifiers(probe, foreign, check)

    a_org = probe.org("a")
    a_own = _memory_read(probe, "a", probe.memory_id)
    probe.require(a_own.status == 200, "console", f"org A own-memory read returned {a_own.status}")
    probe.require(
        _own_identity(a_own.json, probe.memory_id, a_org.agent_id),
        "console",
        "org A own-memory read did not match its identity",
    )

    b_again = _memory_read(probe, "b", b_id)
    probe.require(b_again.status == 200, "console", f"org B own-memory re-read returned {b_again.status}")
    probe.require(
        _own_identity(b_again.json, b_id, b_org.agent_id),
        "console",
        "org B own-memory re-read did not match its identity",
    )
    return {
        "b_fixture_org_matches": True,
        "b_fixture_agent_matches": True,
        "b_own_status": b_own.status,
        "b_own_identity_matches": True,
        "foreign_status": foreign.status,
        "foreign_leaked_identifiers": False,
        "a_own_status": a_own.status,
        "a_own_identity_matches": True,
        "b_reread_status": b_again.status,
    }


def leg_skip(probe) -> dict[str, Any]:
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
    injected_header = response.header("x-ibex-memories-injected")
    if injected_header is not None:
        probe.require(_injected(response) == 0, "skip", f"skip chat reported {injected_header} memories injected")
    observed = wait_for_trace(probe, "skip", request_id)
    run_id = observed["item"]["run_id"]
    first = _validated_detail(probe, "skip", run_id, request_id)
    trace.require_complete_capture(first, "skip")
    trace.assert_skip_zero(first, "skip")
    probe.sleep(probe.skip_recheck_seconds)
    second = _validated_detail(probe, "skip", run_id, request_id)
    trace.require_complete_capture(second, "skip")
    trace.assert_skip_zero(second, "skip")
    return {
        "http_status": response.status,
        "request_id_echoed": True,
        "memories_injected": 0 if injected_header is None else _injected(response),
        "run_id": run_id,
        "trace_attempts": observed["attempts"],
        "trace_retries_503": observed["retries_503"],
        "candidates": 0,
        "rechecked_empty": True,
        "unavailable_sections": sorted(second["unavailable_sections"]),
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
