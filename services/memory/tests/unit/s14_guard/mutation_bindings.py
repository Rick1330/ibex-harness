"""Generic binding lookup helpers for mutation alias analysis."""

from __future__ import annotations

import ast

from .models import Scope

_VALUE_BINDING_KINDS = {
    "assign",
    "ann",
    "unpack_assign",
    "unpack_ref",
    "loop",
    "comprehension",
    "call_arg",
    "walrus",
}
_ALIAS_DEPTH_LIMIT = 48
_ALIAS_WORK_LIMIT = 4096


class _LookupSeen(set):
    """Active alias path shared across one lookup traversal."""

    def __init__(
        self,
        values=(),
        *,
        visited: set[object] | None = None,
        work: list[int] | None = None,
    ) -> None:
        super().__init__(values)
        self.visited: set[object] = (
            visited if visited is not None else set()
        )
        self.work: list[int] = work if work is not None else [0]

    def fork(self, extra=()) -> _LookupSeen:
        return _LookupSeen(
            (*self, *extra),
            visited=self.visited,
            work=self.work,
        )


def _as_lookup_seen(seen: set[object] | None) -> _LookupSeen:
    if isinstance(seen, _LookupSeen):
        return seen
    return _LookupSeen(seen or ())


def _entry_scope(scope: Scope, entry: tuple[ast.AST | None, str]) -> Scope:
    _, kind = entry
    if kind == "call_arg":
        origin = scope.entry_origins.get(id(entry))
        if origin is not None:
            return origin
    return scope


def _binding_entries(scope: Scope, name: str):
    for entry in scope.bindings.get(name, []):
        rhs, kind = entry
        if kind not in _VALUE_BINDING_KINDS or rhs is None:
            continue
        yield rhs, entry


def _binding_key(scope: Scope, name: str) -> tuple[object, ...]:
    return (
        "binding",
        id(scope.module),
        id(scope.fn),
        id(scope.entry_origins),
        name,
    )


def _find_binding(
    scope: Scope,
    name: str,
    probe,
    seen: set[str] | None = None,
):
    state = _as_lookup_seen(seen)
    key = _binding_key(scope, name)
    if key in state or key in state.visited:
        return None
    if len(state) >= _ALIAS_DEPTH_LIMIT:
        return None
    state.work[0] += 1
    if state.work[0] > _ALIAS_WORK_LIMIT:
        return None
    state.add(key)
    try:
        for rhs, entry in _binding_entries(scope, name):
            result = probe(rhs, _entry_scope(scope, entry), state)
            if result is not None:
                return result
        return None
    finally:
        state.discard(key)
        state.visited.add(key)


def _name_expression_matches(
    scope: Scope, name: str, seen: set[str] | None, checker
) -> bool:
    if seen is not None and len(seen) >= _ALIAS_DEPTH_LIMIT:
        return True

    def probe(
        rhs: ast.AST, rhs_scope: Scope, nested_seen: set[str]
    ) -> bool | None:
        return True if checker(rhs, rhs_scope, nested_seen) else None

    return _find_binding(scope, name, probe, seen) is not None
