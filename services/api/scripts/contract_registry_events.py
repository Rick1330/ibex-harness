"""The event surface: derived event names and the ``events`` registry rows.

Event names are declared in code as string constants, so the registry derives
them the same mechanical way the gRPC and MCP surfaces are derived:

- Go sources: every ``EventType...`` constant value (the evidence outbox and
  revocation event discriminators, and the Redis invalidation event families:
  directive, billing, ratelimit, and modelpolicy);
- Python sources: a constant prefix scoped to the registered source — ``worker``
  recognizes every ``TASK_...`` constant value (the stable Celery task names
  shared by routing and tests), ``memory-lifecycle`` recognizes every
  ``LIFECYCLE_EVENT_...`` constant value (the durable per-memory lifecycle
  outbox event names declared in ``services/memory/app/lifecycle.py``), and
  ``operator-events`` recognizes every ``OPERATOR_EVIDENCE_...`` constant value
  (the operator SSE wire event name declared in
  ``services/api/app/sse/operator_events.py``). A Python source with no
  registered prefix is an unsupported event source.

One row per ``<source>/<event name>`` key. The contract ID is
``event.<source>.<event-kebab>.v1``, where the kebab folds every run of ``.``,
``_``, and whitespace to one ``-`` and lowercases. A row may only name a
declared event, and a declared event must have a row, so the registry cannot
drift from the code in either direction.

Standard library only; reads the declared source files.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

from contract_registry_derive import is_valid_contract_id
from contract_registry_model import (
    EVENT_FIELDS,
    CheckContext,
    display_path,
)
from contract_registry_rows import (
    row_enum_failures,
    row_evidence_failures,
    row_key,
    row_scaffold_failures,
    row_shape_failures,
)

EVENT_KEY_SEPARATOR: Final = "/"
# Declaration-aware: an optional `const`, an optional `string` type, and any
# whitespace must not hide a declaration from the coverage check.
_GO_EVENT_CONST: Final = re.compile(
    r'^\s*(?:const\s+)?EventType[A-Za-z0-9_]*(?:\s+string)?\s*=\s*"([^"]+)"',
    re.MULTILINE,
)
# Python: the prefix is a property of the registered source, so a cross-family
# constant in the wrong file is ignored. An optional annotation and single- or
# double-quoted values are accepted; the value is group 2 (double quotes) or
# group 3 (single quotes).
_PY_SOURCE_PREFIXES: Final = {
    "worker": "TASK",
    "memory-lifecycle": "LIFECYCLE_EVENT",
    "operator-events": "OPERATOR_EVIDENCE",
}
_PY_EVENT_CONST_TEMPLATE: Final = (
    r"^({prefix}_[A-Z0-9_]*)\s*(?::[^=\n]+)?=\s*(?:\"([^\"]*)\"|'([^']*)')"
)
_PY_EVENT_CONST: Final = {
    source: re.compile(_PY_EVENT_CONST_TEMPLATE.format(prefix=prefix), re.MULTILINE)
    for source, prefix in _PY_SOURCE_PREFIXES.items()
}
_GO_BLOCK_COMMENT: Final = re.compile(r"/\*.*?\*/", re.DOTALL)
_GO_LINE_COMMENT: Final = re.compile(r"^\s*//[^\n]*$", re.MULTILINE)
_PY_LINE_COMMENT: Final = re.compile(r"^\s*#[^\n]*$", re.MULTILINE)


def event_key(source: str, event: str) -> str:
    return f"{source}{EVENT_KEY_SEPARATOR}{event}"


def event_parts(key: str) -> tuple[str, str] | None:
    if key.count(EVENT_KEY_SEPARATOR) != 1:
        return None
    source, event = key.split(EVENT_KEY_SEPARATOR)
    if not source:
        return None
    if not event:
        return None
    return source, event


def _event_kebab(event: str) -> str:
    """Fold every run of ``.``, ``_``, and whitespace to one ``-``; lowercase."""
    return re.sub(r"[._\s]+", "-", event.strip().lower())


def event_contract_id(source: str, event: str) -> str:
    """``evidence-outbox``/``evidence.run.committed`` -> ``event.evidence-outbox.evidence-run-committed.v1``."""
    return f"event.{source}.{_event_kebab(event)}.v1"


def _strip_source_comments(text: str, suffix: str) -> str:
    """Drop commented-out declarations so a retired constant reads as retired.

    Event names never contain comment markers, so a textual strip is exact for
    these sources; only line-leading line comments and Go block comments count,
    which is where a commented-out declaration lives.
    """
    if suffix == ".go":
        return _GO_LINE_COMMENT.sub("", _GO_BLOCK_COMMENT.sub("", text))
    if suffix == ".py":
        return _PY_LINE_COMMENT.sub("", text)
    return text


def _py_declared(text: str, pattern: re.Pattern[str]) -> frozenset[str]:
    return frozenset(
        match.group(2) if match.group(2) is not None else match.group(3)
        for match in pattern.finditer(text)
    )


def _go_declared(text: str, pattern: re.Pattern[str]) -> frozenset[str]:
    return frozenset(match.group(1) for match in pattern.finditer(text))


def _declared_in(path: Path, pattern: re.Pattern[str]) -> frozenset[str]:
    text = _strip_source_comments(path.read_text(encoding="utf-8"), path.suffix)
    if path.suffix == ".py":
        return _py_declared(text, pattern)
    return _go_declared(text, pattern)


def _pattern_for(path: Path, source: str) -> re.Pattern[str] | None:
    if path.suffix == ".go":
        return _GO_EVENT_CONST
    if path.suffix == ".py":
        return _PY_EVENT_CONST.get(source)
    return None


def _source_events(path: Path, source: str) -> tuple[frozenset[str], list[str]]:
    pattern = _pattern_for(path, source)
    if pattern is None:
        return frozenset(), [f"unsupported-event-source: {source} ({display_path(path)})"]
    if not path.is_file():
        return frozenset(), [f"missing-event-source: {source} ({display_path(path)})"]
    return _declared_in(path, pattern), []


def load_event_sources(
    sources: tuple[tuple[str, Path], ...],
) -> tuple[dict[str, tuple[Path, frozenset[str]]], list[str]]:
    """Read each declared source into ``source -> (path, event names)``."""
    events: dict[str, tuple[Path, frozenset[str]]] = {}
    failures: list[str] = []
    for source, path in sources:
        names, source_failures = _source_events(path, source)
        failures.extend(source_failures)
        if not source_failures:
            events[source] = (path, names)
    return events, failures


def event_row_failures(row: object, index: int, context: CheckContext) -> list[str]:
    """One ``events`` row: shape, enums, scaffold, evidence, key, and derived contract ID."""
    label = f"events[{index}]"
    if not isinstance(row, dict):
        return [f"invalid-row: {label} is not a JSON object"]
    key = row_key(row)
    if key:
        label = key
    failures = row_shape_failures(row, label, EVENT_FIELDS)
    if not key:
        return failures + [f'invalid-key: {label} needs a non-empty "key"']
    parts = event_parts(key)
    if parts is None:
        return failures + [f'invalid-key: {key} must be "<source>/<event>"']
    failures.extend(row_enum_failures(row, key))
    failures.extend(row_scaffold_failures(row, key))
    failures.extend(row_evidence_failures(row, key, context))
    failures.extend(_contract_failures(row, key, parts))
    return failures


def _contract_failures(
    row: dict[str, object], key: str, parts: tuple[str, str]
) -> list[str]:
    source, event = parts
    expected = event_contract_id(source, event)
    if not is_valid_contract_id(expected):
        return [f"invalid-contract-id: {key} derives {expected!r}, which is not a contract ID"]
    contract_id = row.get("contract_id")
    if contract_id == expected:
        return []
    return [
        (
            f"contract-id-mismatch: {key} declares {contract_id!r}; "
            f"the documented derivation gives {expected!r}"
        )
    ]


def _derived_keys(sources: dict[str, tuple[Path, frozenset[str]]]) -> frozenset[str]:
    return frozenset(
        event_key(source, event) for source, (_path, names) in sources.items() for event in names
    )


def _registered_keys(registry: dict[str, object]) -> frozenset[str]:
    rows = registry.get("events")
    if not isinstance(rows, list):
        return frozenset()
    keys = (row_key(row) for row in rows)
    return frozenset(key for key in keys if key)


def event_coverage_failures(
    registry: dict[str, object],
    sources: dict[str, tuple[Path, frozenset[str]]],
) -> list[str]:
    """Both directions: a declared event needs a row, and a row needs a declared event."""
    derived = _derived_keys(sources)
    registered = _registered_keys(registry)
    missing = sorted(derived - registered)
    stale = sorted(registered - derived)
    failures = [
        f"missing-registration: event {key} is declared in code but has no events row"
        for key in missing
    ]
    failures.extend(
        f"stale-registration: event {key} has a row but is no longer declared in code"
        for key in stale
    )
    return failures
