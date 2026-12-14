"""The payloads the fake installation returns, and the builders behind them.

Every builder here is pure: it takes the values that vary between scenarios and
returns the body the real endpoint would send. Scenario switches and stored
state live in ``support_backend``; this module never reads them.
"""

from __future__ import annotations

import copy

TS = "2026-01-01T00:00:00+00:00"
EVIDENCE = {
    "schema_version": "evidence.v1",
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

SPAN_PROXY_CHAT = {
    "span_id": "0123456789abcdef",
    "parent_span_id": None,
    "operation_kind": "proxy.chat",
    "status": "ok",
    "started_at": TS,
    "ended_at": TS,
}
SPAN_CONTEXT_ASSEMBLE = {
    "span_id": "fedcba9876543210",
    "parent_span_id": "0123456789abcdef",
    "operation_kind": "context.assemble",
    "status": "ok",
    "started_at": TS,
    "ended_at": TS,
}
ASSEMBLY = {
    "budget_calculation_ms": 1,
    "directive_load_ms": 1,
    "hot_memory_retrieval_ms": 1,
    "cold_memory_retrieval_ms": 1,
    "ranking_ms": 1,
    "packing_ms": 1,
    "formatting_ms": 1,
    "total_ms": 7,
    "candidates_evaluated": 1,
}


def evidence(**overrides: object) -> dict[str, object]:
    return {**copy.deepcopy(EVIDENCE), **overrides}


def override_field(target: dict[str, object], field: str, value: object | None) -> None:
    if value is not None:
        target[field] = value


def override_nullable_field(target: dict[str, object], field: str, value: object | None) -> None:
    if value is not None:
        target[field] = None if value == "__null__" else value


def memory_result(memory: dict[str, object], similarity: float) -> dict[str, object]:
    """One ranked search hit for a memory the fake store holds."""
    return {
        "memory": {
            "id": memory["id"],
            "agent_id": memory["agent_id"],
            "org_id": memory["org"],
            "content": memory["content"],
            "category": "factual",
            "confidence": 0.9,
            "status": "active",
            "created_at": TS,
            "updated_at": TS,
            "lifecycle_revision": 1,
            "conflict_groups": [],
        },
        "similarity": similarity,
        "rank": 1,
        "source": "vector",
    }


def trace_item(request_id: str, run_id: str, agent: str) -> dict[str, object]:
    """One trace-list item for a chat the fake edge just answered."""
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
        "evidence": evidence(),
    }


def trace_detail(
    item: dict[str, object], sections: list[str], candidates: list[dict[str, object]], skip: bool
):
    """The detail body for one trace item, with the sections a scenario claims."""
    return {
        **copy.deepcopy(item),
        "schema_version": "operator.trace-detail.v1",
        "unavailable_sections": sections,
        "spans": [copy.deepcopy(SPAN_PROXY_CHAT)]
        if skip
        else [copy.deepcopy(SPAN_PROXY_CHAT), copy.deepcopy(SPAN_CONTEXT_ASSEMBLE)],
        "assembly": None if skip else copy.deepcopy(ASSEMBLY),
        "candidates": candidates,
        "directive": None,
        "tools": [],
        "score_schema_note": None,
    }


def trace_candidate(memory_id: str) -> dict[str, object]:
    """One injected candidate the detail reports for a memory."""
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


def trace_envelope(
    items: list[dict[str, object]],
    truncated: bool,
    next_cursor: str | None,
    schema_version: str,
):
    """One trace-list page envelope."""
    return {
        "schema_version": schema_version,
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
