"""Resolve functools.partial callees through module-aware imports and aliases."""

from __future__ import annotations

import ast

from .ast_utils import import_module_name
from .models import Module, ScanState, Scope, Symbol
from .resolver import (
    callee_symbol,
    module_path,
    resolve_from_binding,
    symbol,
)


def _symbol_is_partial(value: Symbol | None) -> bool:
    if value is None or value.kind != "external":
        return False
    return (
        value.external_module == "functools" and value.name == "partial"
    )


def _local_import_is_partial(
    state: ScanState, module: Module, raw: str, original: str
) -> bool:
    level = len(raw) - len(raw.lstrip("."))
    target = raw[level:] or None
    normalized = import_module_name(module, target, level)
    if normalized is None:
        return False
    return _symbol_is_partial(
        resolve_from_binding(state, normalized, original, 0)
    )


class _PartialResolver:
    def __init__(self, state: ScanState) -> None:
        self.state = state
        self._cache: dict[tuple[int, str], bool] = {}

    def _entry_is_partial(
        self,
        scope: Scope,
        entry: tuple[ast.AST | None, str],
        active: set[str],
    ) -> bool:
        rhs, kind = entry
        if kind in {"assign", "ann", "unpack_assign"} and rhs is not None:
            return self._is_partial(scope, rhs, active)
        if not kind.startswith("local_import:"):
            return False
        payload = kind.split(":", 1)[1]
        raw, separator, original = payload.partition(":")
        if not separator:
            return False
        return _local_import_is_partial(
            self.state, scope.module, raw, original
        )

    def _name_is_partial(
        self, scope: Scope, name: str, active: set[str]
    ) -> bool:
        if name in active:
            return False
        key = (id(scope.bindings), name)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        entries = scope.bindings.get(name)
        if entries is not None:
            next_active = active | {name}
            result = any(
                self._entry_is_partial(scope, entry, next_active)
                for entry in entries
            )
        else:
            result = _symbol_is_partial(
                symbol(self.state, scope.module, name)
            )
        self._cache[key] = result
        return result

    def _attribute_is_partial(
        self, scope: Scope, expr: ast.Attribute
    ) -> bool:
        if _symbol_is_partial(callee_symbol(self.state, scope, expr)):
            return True
        path = module_path(self.state, scope, expr.value)
        return path == "functools" and expr.attr == "partial"

    def _is_partial(
        self, scope: Scope, expr: ast.AST, active: set[str]
    ) -> bool:
        if isinstance(expr, ast.IfExp):
            return self._is_partial(
                scope, expr.body, active
            ) or self._is_partial(scope, expr.orelse, active)
        if isinstance(expr, ast.BoolOp):
            return any(
                self._is_partial(scope, value, active)
                for value in expr.values
            )
        if isinstance(expr, ast.Name):
            return self._name_is_partial(scope, expr.id, active)
        if isinstance(expr, ast.Attribute):
            return self._attribute_is_partial(scope, expr)
        return False

    def is_partial(self, scope: Scope, expr: ast.AST) -> bool:
        return self._is_partial(scope, expr, set())


def is_partial_expression(
    state: ScanState, scope: Scope, expr: ast.AST
) -> bool:
    return _PartialResolver(state).is_partial(scope, expr)


def is_partial_call_expression(
    state: ScanState, scope: Scope, node: ast.AST
) -> bool:
    if not isinstance(node, ast.Call) or not node.args:
        return False
    return is_partial_expression(state, scope, node.func)
