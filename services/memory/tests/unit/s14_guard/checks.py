"""Orchestration for the S14 guard checks."""

from __future__ import annotations

import ast

from .ast_utils import bindings_map
from .call_checks import check_call
from .contracts import class_contract, class_is_exception
from .models import Module, ScanState, Scope
from .mutation_checks import check_mutation_assignment
from .raise_checks import check_raise

Bindings = dict[str, list[tuple[ast.AST | None, str]]]


def _report_contracts(state: ScanState, module: Module) -> None:
    for name, classes in module.classes.items():
        if len(classes) != 1:
            continue
        if class_is_exception(state, module.relative, name, set()):
            class_contract(state, module.relative, name)


def _parents_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _enclosing_function(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.AST | None:
    current: ast.AST | None = node
    while current is not None:
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current
        current = parents.get(current)
    return None


def _scope_for(
    module: Module,
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    cache: dict[ast.AST, Bindings],
) -> Scope:
    fn = _enclosing_function(node, parents)
    if fn is None:
        return Scope(module=module, fn=None, bindings={})
    bindings = cache.get(fn)
    if bindings is None:
        bindings = bindings_map(fn)
        cache[fn] = bindings
    return Scope(module=module, fn=fn, bindings=bindings)


def _check_node(state: ScanState, scope: Scope, node: ast.AST) -> None:
    if isinstance(node, ast.Call):
        check_call(state, scope, node)
    elif isinstance(node, ast.Raise):
        check_raise(state, scope, node)
    elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        check_mutation_assignment(state, scope, node)


def run_checks(state: ScanState) -> None:
    for module in state.by_relative.values():
        _report_contracts(state, module)
        parents = _parents_map(module.tree)
        cache: dict[ast.AST, Bindings] = {}
        for node in ast.walk(module.tree):
            scope = _scope_for(module, node, parents, cache)
            _check_node(state, scope, node)

