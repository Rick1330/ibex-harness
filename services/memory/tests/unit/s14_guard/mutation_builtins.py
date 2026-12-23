"""Builtin resolution helpers for mutation alias analysis."""

from __future__ import annotations

import ast

from .ast_utils import (
    getattr_call_attr_shape,
    is_import_builtins_call,
)
from .models import BUILTIN_MODULE, ScanState, Scope, Symbol
from .mutation_bindings import _find_binding
from .resolver import (
    builtin_available,
    local_from_import,
    module_path,
    symbol,
)


def _is_builtin_mutation_symbol(symbol_value: Symbol) -> bool:
    if symbol_value.kind != "external":
        return False
    if symbol_value.external_module != BUILTIN_MODULE:
        return False
    return symbol_value.name in {"setattr", "delattr"}




_TRACKED_BUILTINS = {"setattr", "delattr", "getattr", "vars"}


def _module_builtin_name(
    state: ScanState, scope: Scope, name: str
) -> str | None:
    resolved = symbol(state, scope.module, name)
    if resolved is None:
        return None
    if resolved.kind != "external":
        return None
    if resolved.external_module != BUILTIN_MODULE:
        return None
    if resolved.name not in _TRACKED_BUILTINS:
        return None
    return resolved.name


def _name_resolves_builtin(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> str | None:
    local = local_from_import(scope, name)
    if local is not None and local[0] == BUILTIN_MODULE:
        return local[1]
    if name in _TRACKED_BUILTINS and builtin_available(scope, name):
        return name
    resolved = _find_binding(
        scope,
        name,
        lambda rhs, rhs_scope, nested: _expr_resolves_builtin(
            state, rhs_scope, rhs, nested
        ),
        seen,
    )
    if resolved is not None:
        return resolved
    return _module_builtin_name(state, scope, name)


def _name_mutation_builtin(
    state: ScanState, scope: Scope, expr: ast.Name, seen: set[str]
) -> str | None:
    resolved = _name_resolves_builtin(state, scope, expr.id, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None


def _attribute_builtin_name(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> str | None:
    if expr.attr not in _TRACKED_BUILTINS:
        return None
    if module_path(state, scope, expr.value) in {BUILTIN_MODULE, "operator"}:
        return expr.attr
    if is_import_builtins_call(expr.value):
        return expr.attr
    return None


def _call_builtin_name(
    state: ScanState,
    scope: Scope,
    expr: ast.Call,
    seen: set[str] | None = None,
) -> str | None:
    if not isinstance(expr.func, ast.Name):
        return None
    if _name_resolves_builtin(
        state, scope, expr.func.id, seen
    ) != "getattr":
        return None
    attr = getattr_call_attr_shape(expr)
    if attr not in _TRACKED_BUILTINS:
        return None
    if len(expr.args) < 1:
        return None
    first = expr.args[0]
    if module_path(state, scope, first) in {BUILTIN_MODULE, "operator"}:
        return attr
    if is_import_builtins_call(first):
        return attr
    return None


def _expr_resolves_builtin(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> str | None:
    if isinstance(expr, ast.Name):
        return _name_resolves_builtin(state, scope, expr.id, seen)
    if isinstance(expr, ast.Attribute):
        return _attribute_builtin_name(state, scope, expr)
    if isinstance(expr, ast.Call):
        return _call_builtin_name(state, scope, expr, seen)
    return None


def _expr_is_mutation_builtin(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> str | None:
    resolved = _expr_resolves_builtin(state, scope, expr, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None


def _name_is_mutation_builtin(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> str | None:
    resolved = _name_resolves_builtin(state, scope, name, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None
