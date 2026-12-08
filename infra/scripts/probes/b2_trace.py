"""Trace-contract validation for the C2B probe.

The operator trace DTOs (``services/api/app/schemas/operator_traces.py``) are the
contract this module enforces. A trace observation is accepted only when the
envelope, every list item, the detail and every candidate match the DTO, when
exactly one item carries the request id the probe sent, and when the run is a
finished, published, ``ok`` observation. Pagination is followed within a fixed
page cap; a truncated page without a cursor, or an exhausted page budget, is
inconclusive rather than absent.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Callable

import b2_constants as const
from b2_errors import ProbeFailure

LIST_SCHEMA = "operator.trace-list.v1"
DETAIL_SCHEMA = "operator.trace-detail.v1"
QUERY_GRAMMAR = "operator.trace-query.v1"
EVIDENCE_SOURCE = "postgres.evidence_runs"
EVIDENCE_POLICY = "operator.trace-read.v1"

TRACE_STATUS = frozenset({"ok", "error"})
EVIDENCE_STATES = frozenset(
    {"complete", "partial", "sampled", "late", "redacted", "expired", "deleted", "simulated"}
)
PUBLICATION_STATES = frozenset({"published", "partial", "pending", "failed", "poison", "unavailable"})
FRESHNESS_STATES = frozenset({"fresh", "stale", "unknown"})
RETENTION_STATES = frozenset({"expired", "deleted", "unknown"})
UNAVAILABLE_SECTIONS = frozenset(
    {"spans", "candidates", "score_explanation", "directives", "tools", "content", "events", "assembly"}
)


class TraceListUnavailable(Exception):
    """The trace list endpoint answered 503; the caller may retry in-window."""


def _require(condition: bool, step: str, message: str) -> None:
    if not condition:
        raise ProbeFailure(step, message)


def _uuid_str(value: Any, label: str, step: str) -> str:
    if not isinstance(value, str) or not value:
        raise ProbeFailure(step, f"trace {label} is missing or not a string")
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ProbeFailure(step, f"trace {label} is not a UUID") from exc


def _nonempty(value: Any, label: str, step: str, limit: int = 256) -> str:
    if not _is_bounded_text(value, limit):
        raise ProbeFailure(step, f"trace {label} is missing or malformed")
    return value


def _is_bounded_text(value: Any, limit: int) -> bool:
    if not isinstance(value, str):
        return False
    return bool(value) and len(value) <= limit


def _enum(value: Any, allowed: frozenset[str], label: str, step: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ProbeFailure(step, f"trace {label} has an unrecognised value")
    return value


def validate_evidence(raw: Any, step: str) -> dict[str, Any]:
    """Validate one trace-evidence object against ``TraceEvidenceState``."""
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace evidence is not an object")
    evidence = {
        "schema_version": _nonempty(raw.get("schema_version"), "evidence.schema_version", step, 64),
        "capture_mode": _nonempty(raw.get("capture_mode"), "evidence.capture_mode", step, 32),
        "completeness": _enum(raw.get("completeness"), EVIDENCE_STATES, "evidence.completeness", step),
        "sample_decision": _nonempty(raw.get("sample_decision"), "evidence.sample_decision", step, 32),
        "freshness": _enum(raw.get("freshness"), FRESHNESS_STATES, "evidence.freshness", step),
        "retention": _enum(raw.get("retention"), RETENTION_STATES, "evidence.retention", step),
        "source": raw.get("source"),
        "source_watermark": _nonempty(raw.get("source_watermark"), "evidence.source_watermark", step, 128),
        "publication_state": _enum(
            raw.get("publication_state"), PUBLICATION_STATES, "evidence.publication_state", step
        ),
        "observed_at": _nonempty(raw.get("observed_at"), "evidence.observed_at", step, 64),
    }
    _require(evidence["source"] == EVIDENCE_SOURCE, step, "trace evidence source is not the evidence-runs table")
    if "policy_version" in raw:
        _require(raw["policy_version"] == EVIDENCE_POLICY, step, "trace evidence policy_version is not recognised")
    return evidence


def validate_list_item(raw: Any, step: str) -> dict[str, Any]:
    """Validate one list item against ``OperatorTraceListItem``."""
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace list item is not an object")
    agent_raw = raw.get("agent_id")
    agent_id = None if agent_raw is None else _uuid_str(agent_raw, "agent_id", step)
    return {
        "trace_id": _nonempty(raw.get("trace_id"), "trace_id", step),
        "run_id": _uuid_str(raw.get("run_id"), "run_id", step),
        "request_id": _nonempty(raw.get("request_id"), "request_id", step),
        "agent_id": agent_id,
        "status": _enum(raw.get("status"), TRACE_STATUS, "status", step),
        "evidence": validate_evidence(raw.get("evidence"), step),
    }


def _require_list_versions(payload: dict[str, Any], step: str) -> None:
    _require(payload.get("schema_version") == LIST_SCHEMA, step, "trace list schema_version is not recognised")
    _require(
        payload.get("query_grammar_version") == QUERY_GRAMMAR,
        step,
        "trace list query_grammar_version is not recognised",
    )


def _list_items(payload: dict[str, Any], step: str) -> list[Any]:
    items = payload.get("items")
    if not isinstance(items, list):
        raise ProbeFailure(step, "trace list response has no items array")
    _require(len(items) <= const.MAX_LIST_ITEMS, step, "trace list returned more items than its limit allows")
    returned_count = payload.get("returned_count")
    if not isinstance(returned_count, int):
        raise ProbeFailure(step, "trace list returned_count does not match the items array")
    _require(returned_count == len(items), step, "trace list returned_count does not match the items array")
    return items


def _truncated(payload: dict[str, Any], step: str) -> bool:
    truncated = payload.get("truncated")
    if not isinstance(truncated, bool):
        raise ProbeFailure(step, "trace list has no boolean truncated flag")
    return truncated


def _next_cursor(payload: dict[str, Any], step: str) -> str | None:
    next_cursor = payload.get("next_cursor")
    if next_cursor is None:
        return None
    _require(
        isinstance(next_cursor, str) and bool(next_cursor),
        step,
        "trace list next_cursor is malformed",
    )
    return next_cursor


def validate_list_envelope(payload: Any, step: str) -> dict[str, Any]:
    """Validate the list envelope and every item it carries."""
    if not isinstance(payload, dict):
        raise ProbeFailure(step, "trace list response is not a JSON object")
    _require_list_versions(payload, step)
    items = _list_items(payload, step)
    return {
        "items": [validate_list_item(item, step) for item in items],
        "truncated": _truncated(payload, step),
        "next_cursor": _next_cursor(payload, step),
    }


def validate_candidate(raw: Any, step: str) -> dict[str, Any]:
    """Validate one candidate against ``OperatorTraceCandidate``."""
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace candidate is not an object")
    final_rank = raw.get("final_rank")
    _require(
        final_rank is None or (isinstance(final_rank, int) and final_rank >= 0),
        step,
        "trace candidate final_rank is malformed",
    )
    retrieval_rank = raw.get("retrieval_rank")
    _require(
        isinstance(retrieval_rank, int) and retrieval_rank >= 0,
        step,
        "trace candidate retrieval_rank is malformed",
    )
    return {
        "memory_id": _uuid_str(raw.get("memory_id"), "candidate.memory_id", step),
        "retrieval_rank": retrieval_rank,
        "final_rank": final_rank,
        "exclusion": _nonempty(raw.get("exclusion"), "candidate.exclusion", step, 32),
        "score_schema": _nonempty(raw.get("score_schema"), "candidate.score_schema", step, 64),
    }


def validate_detail(payload: Any, step: str) -> dict[str, Any]:
    """Validate a run-detail response against ``OperatorTraceDetailResponse``."""
    detail = validate_list_item(payload, step)
    _require(
        payload.get("schema_version") == DETAIL_SCHEMA,
        step,
        "trace detail schema_version is not recognised",
    )
    sections = payload.get("unavailable_sections")
    if not isinstance(sections, list):
        raise ProbeFailure(step, "trace detail has no unavailable_sections array")
    _require(
        all(isinstance(section, str) and section in UNAVAILABLE_SECTIONS for section in sections),
        step,
        "trace detail has an unrecognised unavailable section",
    )
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        raise ProbeFailure(step, "trace detail has no candidates array")
    _require(len(candidates) <= const.MAX_CANDIDATES, step, "trace detail returned too many candidates")
    detail["unavailable_sections"] = list(sections)
    detail["candidates"] = [validate_candidate(candidate, step) for candidate in candidates]
    return detail


@dataclass(frozen=True)
class ExpectedTrace:
    """The three identifiers a detail must echo back for this probe run."""

    run_id: str
    request_id: str
    agent_id: str


def require_finished(detail: dict[str, Any], expected: ExpectedTrace, step: str) -> None:
    """Require the detail to be the finished, published observation we sent."""
    _require(detail["run_id"] == expected.run_id, step, "trace detail run_id does not match the listed run")
    _require(
        detail["request_id"] == expected.request_id,
        step,
        "trace detail request_id does not match the request sent",
    )
    _require(detail["agent_id"] is not None, step, "trace detail agent_id does not match the expected agent")
    _require(
        detail["agent_id"] == expected.agent_id,
        step,
        "trace detail agent_id does not match the expected agent",
    )
    _require(detail["status"] == "ok", step, "trace run status is not ok")
    publication = detail["evidence"]["publication_state"]
    _require(publication == "published", step, f"trace run publication_state is {publication}, not published")


def require_complete_capture(detail: dict[str, Any], step: str) -> None:
    """Prove absence needs a complete capture; a sampled/partial run cannot."""
    completeness = detail["evidence"]["completeness"]
    _require(
        completeness == "complete",
        step,
        f"trace capture completeness is {completeness}; absence cannot be proven from it",
    )


def included_candidate(detail: dict[str, Any], memory_id: str) -> dict[str, Any] | None:
    """Return the included, ranked candidate for ``memory_id`` if present."""
    for candidate in detail["candidates"]:
        if candidate["memory_id"] == memory_id and candidate["exclusion"] == "included":
            if candidate["final_rank"] is not None:
                return candidate
    return None


def assert_skip_zero(detail: dict[str, Any], step: str) -> None:
    """Require an empty observation whose assembly did not run."""
    _require(not detail["candidates"], step, "skip trace detail carried candidates")
    sections = set(detail["unavailable_sections"])
    missing = {"candidates", "score_explanation", "assembly"} - sections
    _require(
        not missing,
        step,
        f"skip trace did not mark {sorted(missing)} unavailable (assembly run means assembly is not skipped)",
    )


def select_single(matches: list[dict[str, Any]], expected_agent: str, step: str) -> dict[str, Any] | None:
    """Return the one matching item, or ``None`` if no page matched yet."""
    if len(matches) > 1:
        raise ProbeFailure(step, "trace list returned more than one matching item")
    if not matches:
        return None
    item = matches[0]
    _require(
        item["agent_id"] is not None and item["agent_id"] == expected_agent,
        step,
        "trace item agent_id does not match the expected agent",
    )
    return item


def scan_pages(
    fetch_page: Callable[[str | None], Any],
    request_id: str,
    expected_agent: str,
    step: str,
) -> dict[str, Any] | None:
    """Walk list pages within the page cap and return the single match.

    ``fetch_page`` returns a 200 JSON payload or raises ``TraceListUnavailable``.
    Every item on every page is validated, not just the one we look for.
    """
    matches: list[dict[str, Any]] = []
    cursor: str | None = None
    for _page in range(const.MAX_TRACE_PAGES):
        page = validate_list_envelope(fetch_page(cursor), step)
        matches.extend(item for item in page["items"] if item["request_id"] == request_id)
        if not page["truncated"]:
            return select_single(matches, expected_agent, step)
        if not page["next_cursor"]:
            raise ProbeFailure(step, "trace list is truncated without a next_cursor; absence is inconclusive")
        cursor = page["next_cursor"]
    raise ProbeFailure(step, "trace list pagination exceeded the page cap; absence is inconclusive")
