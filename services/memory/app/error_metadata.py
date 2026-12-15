"""Runtime-checked metadata formatters for S14 exception messages.

Exception messages must not stringify untrusted objects, annotations, request
content, upstream values or exception texts.  These helpers keep a small set
of operational diagnostics in message text by validating the runtime value
first: anything unexpected becomes the fixed ``"unknown"`` fallback.
"""

from __future__ import annotations

from uuid import UUID

# A bounded set of internal field names / permission labels that may appear in
# diagnostic messages.  They are plain schema labels, never tenant content.
_ALLOWED_FIELD_LABELS: frozenset[str] = frozenset(
    {
        "access_frequency",
        "agent_id",
        "backend",
        "confidence",
        "content",
        "content_hash",
        "documents",
        "ef_search",
        "embedding",
        "embedding_dim",
        "embedding_model",
        "expected_revision",
        "feedback",
        "floor",
        "frequency",
        "k",
        "labels",
        "lifecycle_revision",
        "limit",
        "max_depth",
        "memory:read",
        "memory:write",
        "metadata",
        "min_confidence",
        "min_similarity",
        "model_id",
        "name",
        "persistence",
        "query",
        "query_embedding",
        "ranked",
        "recency",
        "dimensions",
        "ranking_a",
        "ranking_b",
        "relevance",
        "status",
        "tags",
        "usefulness",
    }
)

_INT_MIN = -(1 << 63)
_INT_MAX = (1 << 63) - 1


def uuid_metadata_label(value: object) -> str:
    """Return canonical lowercase UUID only for an exact, valid UUID value.

    Subclasses, raw strings, malformed UUID state and arbitrary objects return
    the fixed fallback; their ``__str__``/``__repr__``/``__format__`` are never
    called.
    """
    if type(value) is not UUID:
        return "unknown"
    try:
        number = value.int
    except AttributeError:
        return "unknown"
    if type(number) is not int or not 0 <= number < (1 << 128):
        return "unknown"
    return str(UUID(int=number))


def int_metadata_label(value: object) -> str:
    """Return canonical bounded integer text only for an exact 64-bit int."""
    if type(value) is not int or not _INT_MIN <= value <= _INT_MAX:
        return "unknown"
    return str(value)


def field_metadata_label(value: object) -> str:
    """Return a closed-vocabulary field label; anything else is ``"unknown"``."""
    if type(value) is not str or value not in _ALLOWED_FIELD_LABELS:
        return "unknown"
    return value
