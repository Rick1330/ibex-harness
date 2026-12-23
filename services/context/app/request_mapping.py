"""Proto <-> domain mapping helpers for the context assembly service."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final
from uuid import UUID

from app.assemble import AssembleRequest, AssemblyOptions, AssemblyResult
from app.budget import Message
from app.config import MAX_ASSEMBLY_OPTION_MEMORIES
from app.principal import VerifiedPrincipal

# Request-field bounds (AGENTS.md §5.2); transport limits remain defense in depth.
_MAX_QUERY_CHARS = 8_192
_MAX_MODEL_CHARS = 256
_MAX_RECENT_MESSAGES = 100
_MAX_ROLE_CHARS = 64
_MAX_CONTENT_CHARS = 32_768
_HEX: Final[frozenset[str]] = frozenset("0123456789abcdef")


def _request_from_proto(
    request: object,
    verified: VerifiedPrincipal,
) -> AssembleRequest:
    """Build the domain request from the verified principal, never the selectors."""
    model = _bounded_text(
        getattr(request, "model", ""),
        label="model",
        max_chars=_MAX_MODEL_CHARS,
        required=True,
    )
    query = _bounded_text(
        getattr(request, "query", ""),
        label="query",
        max_chars=_MAX_QUERY_CHARS,
        required=False,
    )
    raw_messages = getattr(request, "recent_messages", ()) or ()
    if len(raw_messages) > _MAX_RECENT_MESSAGES:
        raise ValueError(f"recent_messages exceeds {_MAX_RECENT_MESSAGES} items")
    return AssembleRequest(
        org_id=verified.org_id,
        agent_id=verified.agent_id,
        query=query,
        model=model,
        recent_messages=_messages_from_proto(raw_messages),
        session_id=_optional_uuid(
            getattr(request, "session_id", ""),
            label="session_id",
        ),
        directive_version_id=_optional_uuid(
            getattr(request, "directive_version_id", ""),
            label="directive_version_id",
        ),
        request_id=_optional_uuid(
            getattr(request, "request_id", ""),
            label="request_id",
        ),
        trace_id=_optional_w3c_trace_id(getattr(request, "trace_id", "")),
        span_id=_optional_w3c_span_id(getattr(request, "span_id", "")),
        available_tokens=_available_tokens_from_proto(request),
        options=_options_from_proto(getattr(request, "options", None)),
        authz_snapshot_id=verified.authz_snapshot_id,
        authz_snapshot_digest=verified.authz_snapshot_digest,
        policy_epoch=verified.policy_epoch,
    )


def _available_tokens_from_proto(request: object) -> int:
    raw = int(getattr(request, "available_tokens", 0) or 0)
    if raw < 0:
        raise ValueError(f"available_tokens must be >= 0, got {raw}")
    # Bound to a sane upper ceiling (model windows are << this).
    if raw > 10_000_000:
        raise ValueError(f"available_tokens exceeds 10000000, got {raw}")
    return raw


def _bounded_text(
    raw: object,
    *,
    label: str,
    max_chars: int,
    required: bool,
) -> str:
    text = str(raw or "").strip() if required else str(raw or "")
    if required and not text:
        raise ValueError(f"{label} is required")
    if len(text) > max_chars:
        raise ValueError(f"{label} exceeds {max_chars} characters")
    return text


def _options_from_proto(options_msg: object | None) -> AssemblyOptions:
    if options_msg is None:
        return AssemblyOptions()
    max_memories = int(getattr(options_msg, "max_memories", 0) or 0)
    if max_memories < 0 or max_memories > MAX_ASSEMBLY_OPTION_MEMORIES:
        raise ValueError(
            f"max_memories must be in 0..{MAX_ASSEMBLY_OPTION_MEMORIES}, "
            f"got {max_memories}"
        )
    return AssemblyOptions(
        skip_cold_memories=bool(getattr(options_msg, "skip_cold_memories", False)),
        skip_hot_memories=bool(getattr(options_msg, "skip_hot_memories", False)),
        max_memories=max_memories,
    )


def _messages_from_proto(raw: Sequence[object]) -> list[Message]:
    out: list[Message] = []
    for item in raw:
        role = _bounded_text(
            getattr(item, "role", ""),
            label="message.role",
            max_chars=_MAX_ROLE_CHARS,
            required=False,
        )
        content = _bounded_text(
            getattr(item, "content", ""),
            label="message.content",
            max_chars=_MAX_CONTENT_CHARS,
            required=False,
        )
        out.append(Message(role=role, content=content))
    return out


def _memories_used_proto(pb2: object, used: Sequence[object]) -> list[object]:
    return [
        pb2.MemoryUsed(  # type: ignore[attr-defined]
            memory_id=getattr(m, "memory_id", ""),
            composite_score=getattr(m, "composite_score", 0.0),
            relevance_score=getattr(m, "relevance_score", 0.0),
            recency_score=getattr(m, "recency_score", 0.0),
            usefulness_score=getattr(m, "usefulness_score", 0.0),
            rank=getattr(m, "rank", 0),
            category=getattr(m, "category", ""),
            exclusion=getattr(m, "exclusion", ""),
            similarity=getattr(m, "similarity", 0.0),
            confidence=getattr(m, "confidence", 0.0),
            token_estimate=getattr(m, "token_estimate", 0),
        )
        for m in used
    ]


def _metrics_proto(pb2: object, metrics: object) -> object:
    return pb2.AssemblyMetrics(  # type: ignore[attr-defined]
        budget_calculation_ms=getattr(metrics, "budget_calculation_ms", 0.0),
        directive_load_ms=getattr(metrics, "directive_load_ms", 0.0),
        hot_memory_retrieval_ms=getattr(metrics, "hot_memory_retrieval_ms", 0.0),
        cold_memory_retrieval_ms=getattr(metrics, "cold_memory_retrieval_ms", 0.0),
        ranking_ms=getattr(metrics, "ranking_ms", 0.0),
        packing_ms=getattr(metrics, "packing_ms", 0.0),
        formatting_ms=getattr(metrics, "formatting_ms", 0.0),
        total_ms=getattr(metrics, "total_ms", 0.0),
        candidates_evaluated=getattr(metrics, "candidates_evaluated", 0),
    )


def _response_to_proto(pb2: object, result: AssemblyResult) -> object:
    return pb2.AssembleContextResponse(  # type: ignore[attr-defined]
        assembled_context=result.formatted.assembled_context,
        tokens_used=int(result.tokens_used),
        memories_included=int(result.formatted.memories_included),
        memories_used=_memories_used_proto(pb2, result.memories_used),
        directive_tokens=int(result.budget.directive_tokens),
        history_tokens=int(result.budget.messages_tokens),
        memory_tokens=int(result.packed.total_tokens),
        metrics=_metrics_proto(pb2, result.metrics),
        request_id=result.request_id,
        trace_id=result.trace_id,
        span_id=result.span_id,
        score_schema=result.score_schema,
    )


def _optional_uuid(raw: object, *, label: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return str(UUID(text))
    except ValueError as exc:
        raise ValueError(f"{label} must be a UUID") from exc


def _is_w3c_hex(text: str, length: int) -> bool:
    return len(text) == length and all(c in _HEX for c in text)


def _optional_w3c_trace_id(raw: object) -> str:
    return _optional_w3c_hex_id(raw, label="trace_id", length=32)


def _optional_w3c_span_id(raw: object) -> str:
    return _optional_w3c_hex_id(raw, label="span_id", length=16)


def _optional_w3c_hex_id(raw: object, *, label: str, length: int) -> str:
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    if not _is_w3c_hex(text, length):
        raise ValueError(
            f"{label} must be a {length}-character hexadecimal W3C {label}"
        )
    if text == "0" * length:
        raise ValueError(f"{label} must be nonzero")
    return text
