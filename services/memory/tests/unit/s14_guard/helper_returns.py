"""Verified helper-return validation for raise sites."""

from __future__ import annotations

import ast

from .ast_utils import bindings_map, iter_scope_nodes
from .contracts import is_exception_symbol
from .models import ScanState, Scope, Symbol
from .resolver import callee_symbol


def _return_expressions(fn: ast.AST) -> list[ast.AST]:
    returns: list[ast.AST] = []
    for node in iter_scope_nodes(fn):
        if isinstance(node, ast.Return):
            returns.append(
                node.value if node.value is not None else ast.Constant(value=None)
            )
    return returns


def _return_key(symbol_value: Symbol) -> str | None:
    if symbol_value.kind != "function":
        return None
    if symbol_value.node is None:
        return None
    return f"{symbol_value.module}:{symbol_value.name}:{id(symbol_value.node)}"


class _ReturnValidator:
    """Check that a helper's return paths construct only exception objects."""

    def __init__(self, state: ScanState) -> None:
        self.state = state
        self._name_cache: dict[tuple[int, str], bool] = {}

    def returns_exceptions(
        self, symbol_value: Symbol, seen: set[str] | None = None
    ) -> bool:
        key = _return_key(symbol_value)
        if key is None:
            return False
        if key in self.state.exception_return_cache:
            return self.state.exception_return_cache[key]
        if seen is None:
            seen = set()
        if key in seen:
            return False
        seen.add(key)
        result = self._check_function(symbol_value, seen)
        self.state.exception_return_cache[key] = result
        return result

    def _check_function(self, symbol_value: Symbol, seen: set[str]) -> bool:
        module = self.state.by_relative.get(symbol_value.module)
        fn = symbol_value.node
        if module is None or fn is None:
            return False
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return False
        scope = Scope(module=module, fn=fn, bindings=bindings_map(fn))
        return all(
            self._expr_safe(scope, expr, seen, set())
            for expr in _return_expressions(fn)
        )

    def _expr_safe(
        self,
        scope: Scope,
        expr: ast.AST | None,
        seen: set[str],
        active: set[str],
    ) -> bool:
        if expr is None:
            return True
        if isinstance(expr, ast.Constant):
            return expr.value is None
        if isinstance(expr, ast.Call):
            return self._call_safe(scope, expr, seen)
        if isinstance(expr, ast.Name):
            return self._name_safe(scope, expr, seen, active)
        return False

    def _call_safe(self, scope: Scope, expr: ast.Call, seen: set[str]) -> bool:
        callee = callee_symbol(self.state, scope, expr.func)
        if callee is None:
            return False
        if is_exception_symbol(self.state, callee):
            return True
        return self.returns_exceptions(callee, seen)

    def _entry_safe(
        self,
        scope: Scope,
        entry: tuple[ast.AST | None, str],
        seen: set[str],
        active: set[str],
    ) -> bool:
        rhs, kind = entry
        if kind not in {"assign", "ann"} or rhs is None:
            return False
        return self._expr_safe(scope, rhs, seen, active)

    def _name_safe(
        self,
        scope: Scope,
        expr: ast.Name,
        seen: set[str],
        active: set[str],
    ) -> bool:
        if expr.id in active:
            return False
        key = (id(scope.fn), expr.id)
        cached = self._name_cache.get(key)
        if cached is not None:
            return cached
        entries = scope.bindings.get(expr.id, [])
        if not entries:
            return False
        next_active = active | {expr.id}
        result = all(
            self._entry_safe(scope, entry, seen, next_active)
            for entry in entries
        )
        self._name_cache[key] = result
        return result


def _helper_returns_exceptions(state: ScanState, symbol_value: Symbol) -> bool:
    return _ReturnValidator(state).returns_exceptions(symbol_value)

