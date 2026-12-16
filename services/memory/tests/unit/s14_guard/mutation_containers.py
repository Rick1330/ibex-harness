"""Shared container and wrapper helpers for mutation alias analysis."""

from __future__ import annotations

import ast
import builtins

from .ast_utils import target_bound_names
from .models import ScanState, Scope
from .resolver import builtin_available

_CONTAINER_WRAPPER_NAMES = {
    "iter",
    "list",
    "tuple",
    "set",
    "frozenset",
    "reversed",
    "enumerate",
    "zip",
    "sorted",
}
_COMPREHENSION_TYPES = (
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)


def _builtin_callable_available(scope: Scope, name: str) -> bool:
    return builtin_available(scope, name) and hasattr(builtins, name)


def _wrapper_call_available(
    state: ScanState, scope: Scope, expr: ast.Call
) -> bool:
    del state
    func = expr.func
    if not isinstance(func, ast.Name):
        return False
    if func.id not in _CONTAINER_WRAPPER_NAMES:
        return False
    return _builtin_callable_available(scope, func.id)


def _wrapper_call_matches(
    state: ScanState,
    scope: Scope,
    expr: ast.Call,
    predicate,
) -> bool | None:
    if not _wrapper_call_available(state, scope, expr):
        return None
    children = [*expr.args, *(kw.value for kw in expr.keywords)]
    return any(predicate(child) for child in children)


def _comprehension_children(expr: ast.AST) -> list[ast.AST]:
    if isinstance(expr, ast.DictComp):
        children = [expr.key, expr.value]
    else:
        children = [expr.elt]  # type: ignore[attr-defined]
    for generator in expr.generators:  # type: ignore[attr-defined]
        children.append(generator.iter)
        children.extend(generator.ifs)
    return children


def _container_children(expr: ast.AST) -> list[ast.AST]:
    if isinstance(expr, ast.Dict):
        return [
            child
            for pair in zip(expr.keys, expr.values, strict=True)
            for child in pair
            if child is not None
        ]
    if isinstance(expr, _COMPREHENSION_TYPES):
        return _comprehension_children(expr)
    return list(expr.elts)  # type: ignore[attr-defined]


def _comprehension_scope(expr: ast.AST, scope: Scope) -> Scope:
    bindings = dict(scope.bindings)
    for generator in expr.generators:  # type: ignore[attr-defined]
        for name in target_bound_names(generator.target):
            bindings[name] = [(generator.iter, "comprehension")]
    return Scope(
        scope.module,
        scope.fn,
        bindings,
        scope.depth,
        scope.origins,
        scope.entry_origins,
    )


def _container_children_with_scopes(
    expr: ast.AST, scope: Scope
) -> list[tuple[ast.AST, Scope]]:
    if not isinstance(expr, _COMPREHENSION_TYPES):
        return [(child, scope) for child in _container_children(expr)]
    body_scope = _comprehension_scope(expr, scope)
    if isinstance(expr, ast.DictComp):
        children = [
            (expr.key, body_scope),
            (expr.value, body_scope),
        ]
    else:
        children = [(expr.elt, body_scope)]  # type: ignore[attr-defined]
    for index, generator in enumerate(expr.generators):
        iter_scope = scope if index == 0 else body_scope
        children.append((generator.iter, iter_scope))
        children.extend(
            (condition, body_scope) for condition in generator.ifs
        )
    return children
