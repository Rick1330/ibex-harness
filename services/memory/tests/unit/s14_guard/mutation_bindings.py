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


def _find_binding(
    scope: Scope,
    name: str,
    probe,
    seen: set[str] | None = None,
):
    if seen is None:
        seen = set()
    if name in seen:
        return None
    if len(seen) >= _ALIAS_DEPTH_LIMIT:
        return None
    seen.add(name)
    for rhs, entry in _binding_entries(scope, name):
        result = probe(rhs, _entry_scope(scope, entry), seen)
        if result is not None:
            return result
    return None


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
