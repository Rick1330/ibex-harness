"""Trace-contract validation for the C2B probe.

The operator trace DTOs (``services/api/app/schemas/operator_traces.py``) and the
evidence-run schema in ``infra/migrations/postgres/000036_evidence_plane.up.sql``
are the contracts this module enforces. A trace observation is accepted only when
the envelope, every list item, the detail, every span, every candidate and the
assembly metrics match those contracts, and when exactly one item carries the
request id the probe sent.

Capture is validated separately from publication. The supported evidence relay
is default-off, so a ``pending`` publication with a ``not_provided`` watermark is
a legitimate observation: delivery, freshness and retention are recorded as
observed values, never used as gates on what the platform captured. Pagination is
followed within a fixed page cap; a truncated page without a cursor, or an
exhausted page budget, is inconclusive rather than absent.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

import b2_constants as const
from b2_errors import ProbeFailure

LIST_SCHEMA = "operator.trace-list.v1"
DETAIL_SCHEMA = "operator.trace-detail.v1"
QUERY_GRAMMAR = "operator.trace-query.v1"
EVIDENCE_SCHEMA = "evidence.v1"
EVIDENCE_SOURCE = "postgres.evidence_runs"
EVIDENCE_POLICY = "operator.trace-read.v1"
EXPECTED_CAPTURE_MODE = "metadata"
# Absence may only be concluded from a capture that was deliberately included;
# an excluded or unknown sample decision leaves the turn unobserved.
EXPECTED_SAMPLE_DECISION = "included"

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
SPAN_KINDS = frozenset({"proxy.chat", "context.assemble"})
SPAN_STATUSES = frozenset({"ok", "error"})
ASSEMBLY_FIELDS = (
    "budget_calculation_ms",
    "directive_load_ms",
    "hot_memory_retrieval_ms",
    "cold_memory_retrieval_ms",
    "ranking_ms",
    "packing_ms",
    "formatting_ms",
    "total_ms",
    "candidates_evaluated",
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


def _timestamp(value: Any, label: str, step: str, *, optional: bool = False) -> str | None:
    if value is None:
        return _absent_timestamp(label, step, optional)
    if not isinstance(value, str):
        raise ProbeFailure(step, f"trace {label} is not a timestamp")
    _require_aware(value, label, step)
    return value


def _absent_timestamp(label: str, step: str, optional: bool) -> None:
    if optional:
        return None
    raise ProbeFailure(step, f"trace {label} is missing")


def _require_aware(value: str, label: str, step: str) -> None:
    try:
        parsed = _parsed_timestamp(value)
    except ValueError as exc:
        raise ProbeFailure(step, f"trace {label} is not a timestamp") from exc
    if parsed.tzinfo is None:
        raise ProbeFailure(step, f"trace {label} is not timezone-aware")


def _parsed_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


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
        "observed_at": _timestamp(raw.get("observed_at"), "evidence.observed_at", step),
    }
    _require(
        evidence["schema_version"] == EVIDENCE_SCHEMA,
        step,
        f"trace evidence schema_version is not {EVIDENCE_SCHEMA}",
    )
    _require(evidence["source"] == EVIDENCE_SOURCE, step, "trace evidence source is not the evidence-runs table")
    if "policy_version" in raw:
        _require(raw["policy_version"] == EVIDENCE_POLICY, step, "trace evidence policy_version is not recognised")
    return evidence


def _optional_duration(raw: Any, step: str) -> int | None:
    if raw is None:
        return None
    _require(isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0, step, "trace duration_ms is malformed")
    return raw


def validate_list_item(raw: Any, step: str) -> dict[str, Any]:
    """Validate one list item against ``OperatorTraceListItem``."""
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace list item is not an object")
    agent_raw = raw.get("agent_id")
    agent_id = None if agent_raw is None else _uuid_str(agent_raw, "agent_id", step)
    error_code = raw.get("error_code")
    _require(
        error_code is None or _is_bounded_text(error_code, 128),
        step,
        "trace error_code is malformed",
    )
    return {
        "trace_id": _nonempty(raw.get("trace_id"), "trace_id", step),
        "run_id": _uuid_str(raw.get("run_id"), "run_id", step),
        "request_id": _nonempty(raw.get("request_id"), "request_id", step),
        "agent_id": agent_id,
        "status": _enum(raw.get("status"), TRACE_STATUS, "status", step),
        "error_code": error_code,
        "started_at": _timestamp(raw.get("started_at"), "started_at", step),
        "ended_at": _timestamp(raw.get("ended_at"), "ended_at", step, optional=True),
        "duration_ms": _optional_duration(raw.get("duration_ms"), step),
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
        final_rank is None or (isinstance(final_rank, int) and not isinstance(final_rank, bool) and final_rank >= 0),
        step,
        "trace candidate final_rank is malformed",
    )
    retrieval_rank = raw.get("retrieval_rank")
    _require(
        isinstance(retrieval_rank, int) and not isinstance(retrieval_rank, bool) and retrieval_rank >= 0,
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


def validate_span(raw: Any, step: str) -> dict[str, Any]:
    """Validate one span against ``OperatorTraceSpan`` and the allowlisted kinds."""
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace span is not an object")
    parent = raw.get("parent_span_id")
    if parent is not None and not _is_bounded_text(parent, 64):
        raise ProbeFailure(step, "trace span parent_span_id is malformed")
    return {
        "span_id": _nonempty(raw.get("span_id"), "span.span_id", step, 64),
        "parent_span_id": parent,
        "operation_kind": _enum(raw.get("operation_kind"), SPAN_KINDS, "span.operation_kind", step),
        "status": _enum(raw.get("status"), SPAN_STATUSES, "span.status", step),
        "started_at": _timestamp(raw.get("started_at"), "span.started_at", step),
        "ended_at": _timestamp(raw.get("ended_at"), "span.ended_at", step, optional=True),
    }


def _validate_spans(raw: Any, step: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ProbeFailure(step, "trace detail has no spans array")
    _require(len(raw) <= 500, step, "trace detail returned too many spans")
    return [validate_span(span, step) for span in raw]


def _validate_assembly(raw: Any, step: str) -> dict[str, int] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ProbeFailure(step, "trace assembly is not an object")
    assembly: dict[str, int] = {}
    for field in ASSEMBLY_FIELDS:
        value = raw.get(field)
        _require(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0,
            step,
            f"trace assembly {field} is malformed",
        )
        assembly[field] = value
    return assembly


def validate_detail(payload: Any, step: str) -> dict[str, Any]:
    """Validate a run-detail response against ``OperatorTraceDetailResponse``."""
    detail = validate_list_item(payload, step)
    _require(
        payload.get("schema_version") == DETAIL_SCHEMA,
        step,
        "trace detail schema_version is not recognised",
    )
    sections = payload.get("unavailable_sections")
    _require(
        isinstance(sections, list)
        and all(isinstance(section, str) and section in UNAVAILABLE_SECTIONS for section in sections),
        step,
        "trace detail has an unrecognised unavailable section",
    )
    _require(len(set(sections)) == len(sections), step, "trace detail repeats an unavailable section")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        raise ProbeFailure(step, "trace detail has no candidates array")
    _require(len(candidates) <= const.MAX_CANDIDATES, step, "trace detail returned too many candidates")
    detail["unavailable_sections"] = list(sections)
    detail["spans"] = _validate_spans(payload.get("spans"), step)
    detail["assembly"] = _validate_assembly(payload.get("assembly"), step)
    detail["candidates"] = [validate_candidate(candidate, step) for candidate in candidates]
    return detail


@dataclass(frozen=True)
class ExpectedTrace:
    """The identifiers a detail must echo back for this probe run."""

    run_id: str
    request_id: str
    trace_id: str
    agent_id: str


def require_finished(detail: dict[str, Any], expected: ExpectedTrace, step: str) -> None:
    """Require the detail to be the finished, ``ok`` observation we sent.

    Publication state is deliberately not gated here: capture and publication are
    separate, and the supported relay is default-off.
    """
    _require(detail["run_id"] == expected.run_id, step, "trace detail run_id does not match the listed run")
    _require(
        detail["request_id"] == expected.request_id,
        step,
        "trace detail request_id does not match the request sent",
    )
    _require(
        detail["trace_id"] == expected.trace_id,
        step,
        "trace detail trace_id does not match the listed trace",
    )
    _require(detail["agent_id"] is not None, step, "trace detail agent_id does not match the expected agent")
    _require(
        detail["agent_id"] == expected.agent_id,
        step,
        "trace detail agent_id does not match the expected agent",
    )
    _require(detail["status"] == "ok", step, "trace run status is not ok")
    _require(detail["error_code"] is None, step, "trace run status is ok but carries an error_code")
    _require(detail["ended_at"] is not None, step, "trace run has no completed ended_at")
    _require(
        _parsed_timestamp(detail["ended_at"]) >= _parsed_timestamp(detail["started_at"]),
        step,
        "trace run ended_at is before started_at",
    )


def require_complete_capture(detail: dict[str, Any], step: str) -> None:
    """Prove absence needs a complete metadata capture of the expected org."""
    evidence = detail["evidence"]
    completeness = evidence["completeness"]
    _require(
        completeness == "complete",
        step,
        f"trace capture completeness is {completeness}; absence cannot be proven from it",
    )
    _require(
        evidence["capture_mode"] == EXPECTED_CAPTURE_MODE,
        step,
        f"trace capture_mode is {evidence['capture_mode']}, not {EXPECTED_CAPTURE_MODE}",
    )
    _require(
        evidence["sample_decision"] == EXPECTED_SAMPLE_DECISION,
        step,
        f"trace sample_decision is {evidence['sample_decision']}; absence cannot be proven unless the turn was included",
    )


def included_candidate(detail: dict[str, Any], memory_id: str) -> dict[str, Any] | None:
    """Return the included, ranked candidate for ``memory_id`` if present."""
    for candidate in detail["candidates"]:
        if candidate["memory_id"] == memory_id and candidate["exclusion"] == "included":
            if candidate["final_rank"] is not None:
                return candidate
    return None


def _has_span(detail: dict[str, Any], operation_kind: str) -> bool:
    return any(span["operation_kind"] == operation_kind for span in detail["spans"])


def _require_sections_available(detail: dict[str, Any], sections: tuple[str, ...], step: str) -> None:
    present = set(detail["unavailable_sections"])
    marked = sorted(section for section in sections if section in present)
    _require(
        not marked,
        step,
        f"trace detail marks {marked} unavailable while carrying data for it",
    )


def require_positive_assembly(detail: dict[str, Any], step: str) -> None:
    """A positive turn must carry real assembly metrics and both spans."""
    _require(detail["assembly"] is not None, step, "positive trace has no assembly metrics")
    _require(_has_span(detail, "proxy.chat"), step, "positive trace has no proxy.chat span")
    _require(_has_span(detail, "context.assemble"), step, "positive trace has no context.assemble span")
    _require_sections_available(detail, ("spans", "assembly"), step)


def assert_skip_zero(detail: dict[str, Any], step: str) -> None:
    """Require an empty, atomically captured observation whose assembly did not run."""
    _require(not detail["candidates"], step, "skip trace detail carried candidates")
    _require(detail["assembly"] is None, step, "skip trace detail carried assembly metrics")
    sections = set(detail["unavailable_sections"])
    missing = {"candidates", "score_explanation", "assembly"} - sections
    _require(
        not missing,
        step,
        f"skip trace did not mark {sorted(missing)} unavailable (assembly run means assembly is not skipped)",
    )
    _require_sections_available(detail, ("spans",), step)
    _require(_has_span(detail, "proxy.chat"), step, "skip trace has no valid proxy.chat span")
    _require(
        not _has_span(detail, "context.assemble"),
        step,
        "skip trace carries a context.assemble span; assembly was not skipped",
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
