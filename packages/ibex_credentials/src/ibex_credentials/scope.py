"""Strict served-scope declarations for process credential selection.

The raw value is a JSON list of objects naming the exact ``(org_id, agent_id)``
pairs a context or worker process serves:

    [{"org_id": "<uuid>", "agent_id": "<uuid>"}]

Only canonical lowercase UUIDs are accepted, pairs may not repeat, and an
explicit empty list is refused (fail-closed) rather than meaning "serve all".
A blank value means the variable is unset. Error messages name the environment
variable, entry index, and field only; they never echo raw input.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from uuid import UUID

from .parsing import decode_json_list, parse_canonical_uuid, require_raw_size

MAX_SCOPE_ENTRIES = 256
_MAX_RAW_BYTES = 128 * 1024
_ENTRY_KEYS = frozenset({"org_id", "agent_id"})


@dataclass(frozen=True, slots=True)
class ServedScope:
    """Exact set of ``(org_id, agent_id)`` pairs a process may serve."""

    _pairs: frozenset[tuple[UUID, UUID]] = field(default_factory=frozenset, repr=False)

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[UUID, UUID]]) -> ServedScope:
        return cls(frozenset(pairs))

    def __bool__(self) -> bool:
        return bool(self._pairs)

    def __len__(self) -> int:
        return len(self._pairs)

    def allows(self, org_id: UUID, agent_id: UUID) -> bool:
        return (org_id, agent_id) in self._pairs

    def pairs(self) -> frozenset[tuple[UUID, UUID]]:
        return self._pairs


def parse_served_scopes(raw: str, env_var: str) -> ServedScope | None:
    """Parse the JSON served-scope list for ``env_var``.

    A blank value means unset (returns ``None``). A configured value must be a
    non-empty JSON list; an explicit empty list is refused so a process cannot
    accidentally serve every org/agent by declaring no scope.
    """
    text = raw.strip()
    if not text:
        return None
    require_raw_size(text, env_var, _MAX_RAW_BYTES)
    payload = decode_json_list(text, env_var)
    _require_entry_count(payload, env_var)
    pairs: set[tuple[UUID, UUID]] = set()
    for index, item in enumerate(payload):
        pair = _parse_pair(item, index, env_var)
        if pair in pairs:
            raise ValueError(f"{env_var} entry {index} repeats an org_id/agent_id pair")
        pairs.add(pair)
    return ServedScope.from_pairs(pairs)


def resolve_served_scope(
    raw: str,
    env_var: str,
    map_keys: Iterable[tuple[UUID, UUID]],
    map_env_var: str,
) -> ServedScope | None:
    """Resolve the effective served scope against configured map keys.

    An unset scope defaults to the exact map keys (or ``None`` for legacy
    unrestricted mode when the map is empty). An explicit scope must contain
    every map key; the error names the map env var, entry index, and scope env
    var only, never key values or tokens.
    """
    keys = tuple(map_keys)
    scope = parse_served_scopes(raw, env_var)
    if scope is not None:
        _require_keys_within_scope(keys, scope, map_env_var, env_var)
        return scope
    if keys:
        return ServedScope.from_pairs(keys)
    return None


def _require_keys_within_scope(
    keys: tuple[tuple[UUID, UUID], ...],
    scope: ServedScope,
    map_env_var: str,
    scope_env_var: str,
) -> None:
    for index, (org_id, agent_id) in enumerate(keys):
        if not scope.allows(org_id, agent_id):
            raise ValueError(
                f"{map_env_var} entry {index} org_id/agent_id is outside "
                f"{scope_env_var}"
            )


def _require_entry_count(payload: list[object], env_var: str) -> None:
    if not payload:
        raise ValueError(f"{env_var} must contain at least one org_id/agent_id pair")
    if len(payload) > MAX_SCOPE_ENTRIES:
        raise ValueError(
            f"{env_var} must contain at most {MAX_SCOPE_ENTRIES} entries"
        )


def _parse_pair(
    item: object, index: int, env_var: str
) -> tuple[UUID, UUID]:
    if not isinstance(item, dict) or set(item.keys()) != _ENTRY_KEYS:
        raise ValueError(
            f"{env_var} entry {index} must contain exactly org_id and agent_id"
        )
    org_id = parse_canonical_uuid(item["org_id"], index, "org_id", env_var)
    agent_id = parse_canonical_uuid(item["agent_id"], index, "agent_id", env_var)
    return org_id, agent_id
