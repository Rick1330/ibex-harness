"""Validation of the memory-service search response the probe observes.

The probe may conclude that a memory is absent only after the whole
``SearchResponse`` envelope has been validated: the response object, the result
bound, every result item, and every field of the ``SearchMemoryHit`` each item
carries. A malformed 200 is an observation failure, never an absence.

One function per object level keeps every check small and named after the thing
it validates.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any

import b2_constants as const
from b2_errors import ProbeFailure

UUID_FIELDS = ("id", "agent_id", "org_id")
TEXT_FIELDS = ("content", "category", "status")
TIMESTAMP_FIELDS = ("created_at", "updated_at")


def find_hit(response, memory_id: str, step: str) -> dict[str, Any] | None:
    """Return the validated result for ``memory_id``, or ``None`` when absent."""
    for item in validated_results(response, step):
        if str(item["memory"]["id"]).lower() == str(memory_id).lower():
            return item
    return None


def validated_results(response, step: str) -> list[dict[str, Any]]:
    """Return ``data.results`` only if the whole envelope is the real contract."""
    return _validated_items(_results_of(response.json, step), step)


def validate_result(item: Any, step: str) -> None:
    """Check one ``SearchResultItem`` against the documented response contract."""
    if not isinstance(item, dict):
        raise ProbeFailure(step, "search result item is not an object")
    validate_memory(item.get("memory"), step)
    _require_number(item.get("similarity"), step, "similarity")
    _require_index(item.get("rank"), step, "rank")
    _require_text(item.get("source"), step, "source")


def validate_memory(memory: Any, step: str) -> None:
    """Check one ``SearchMemoryHit`` before any hit or absence is concluded."""
    if not isinstance(memory, dict):
        raise ProbeFailure(step, "search result has no memory object")
    for field in UUID_FIELDS:
        _require_uuid(memory.get(field), step, f"memory.{field}")
    for field in TEXT_FIELDS:
        _require_text(memory.get(field), step, f"memory.{field}")
    _require_number(memory.get("confidence"), step, "memory.confidence")
    for field in TIMESTAMP_FIELDS:
        _require_timestamp(memory.get(field), step, f"memory.{field}")
    _require_revision(memory.get("lifecycle_revision"), step)
    _require_conflict_groups(memory.get("conflict_groups"), step)


def _results_of(body: Any, step: str) -> list[Any]:
    if not isinstance(body, dict):
        raise ProbeFailure(step, "search response is not a JSON object")
    data = body.get("data")
    if not isinstance(data, dict):
        raise ProbeFailure(step, "search response has no data object")
    results = data.get("results")
    if not isinstance(results, list):
        raise ProbeFailure(step, "search response data.results is not a list")
    return results


def _validated_items(results: list[Any], step: str) -> list[dict[str, Any]]:
    if len(results) > const.MAX_LIST_ITEMS:
        raise ProbeFailure(step, "search response returned more results than the schema allows")
    for item in results:
        validate_result(item, step)
    return results


def _require_uuid(value: Any, step: str, label: str) -> None:
    if not isinstance(value, str) or not value:
        raise ProbeFailure(step, f"search result {label} is missing or malformed")
    try:
        uuid.UUID(value)
    except ValueError as exc:
        raise ProbeFailure(step, f"search result {label} is not a UUID") from exc


def _require_text(value: Any, step: str, label: str) -> None:
    if not isinstance(value, str):
        raise ProbeFailure(step, f"search result {label} is missing or not a string")


def _require_number(value: Any, step: str, label: str) -> None:
    if not _is_number(value):
        raise ProbeFailure(step, f"search result {label} is missing or not a number")
    try:
        number = float(value)
    except (OverflowError, ValueError) as exc:
        # A JSON integer beyond the float range passes the type check but would
        # raise later in the leg, after the write exists and before evidence.
        raise ProbeFailure(step, f"search result {label} is not a finite number") from exc
    if not math.isfinite(number):
        raise ProbeFailure(step, f"search result {label} is not a finite number")


def _require_index(value: Any, step: str, label: str) -> None:
    if not _is_index(value):
        raise ProbeFailure(step, f"search result {label} is missing or malformed")


def _require_revision(value: Any, step: str) -> None:
    if not _is_integer(value):
        raise ProbeFailure(step, "search result memory.lifecycle_revision is missing or not an integer")


def _require_timestamp(value: Any, step: str, label: str) -> None:
    if not isinstance(value, str) or not value:
        raise ProbeFailure(step, f"search result {label} is missing or malformed")
    parsed = _parse_timestamp(value, step, label)
    if parsed.tzinfo is None:
        raise ProbeFailure(step, f"search result {label} is not timezone-aware")


def _require_conflict_groups(groups: Any, step: str) -> None:
    if not isinstance(groups, list):
        raise ProbeFailure(step, "search result memory.conflict_groups is missing or not a list")
    for index, group in enumerate(groups):
        _require_uuid(group, step, f"memory.conflict_groups[{index}]")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_index(value: Any) -> bool:
    return _is_integer(value) and value >= 0


def _parse_timestamp(value: str, step: str, label: str) -> datetime:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProbeFailure(step, f"search result {label} is not a timestamp") from exc
