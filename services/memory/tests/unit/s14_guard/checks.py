"""Orchestration for the S14 guard checks."""

from __future__ import annotations

import ast

from .call_checks import check_call
from .contracts import class_contract, class_is_exception
from .models import Module, ScanState, Scope
from .mutation_checks import (
    check_mutation_assignment,
    check_mutation_comprehension,
    check_mutation_for,
    check_mutation_with,
)
from .raise_checks import check_raise
from .scopes import Bindings, Frame, merge_frames, parents_map, visible_frames


def _report_contracts(state: ScanState, module: Module) -> None:
    for name, classes in module.classes.items():
        if len(classes) != 1:
            continue
        if class_is_exception(state, module.relative, name, set()):
            class_contract(state, module.relative, name)


def _scope_owner(frames: list[Frame]) -> ast.AST | None:
    for boundary, _ in frames:
        if isinstance(
            boundary, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
        ):
            return boundary
    return None


def _scope_for(
    module: Module,
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    cache: dict[ast.AST, Bindings],
) -> Scope:
    frames = visible_frames(module, node, parents, cache)
    fn = _scope_owner(frames)
    bindings = merge_frames(
        frames[:-1], include_parameters=True, parameter_owner=fn
    )
    return Scope(module=module, fn=fn, bindings=bindings)


def _check_node(state: ScanState, scope: Scope, node: ast.AST) -> None:
    if isinstance(node, ast.Call):
        check_call(state, scope, node)
    elif isinstance(node, ast.Raise):
        check_raise(state, scope, node)
    elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        check_mutation_assignment(state, scope, node)
    elif isinstance(node, (ast.For, ast.AsyncFor)):
        check_mutation_for(state, scope, node)
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        check_mutation_with(state, scope, node)
    elif isinstance(node, ast.comprehension):
        check_mutation_comprehension(state, scope, node)


def run_checks(state: ScanState) -> None:
    for module in state.by_relative.values():
        _report_contracts(state, module)
        parents = parents_map(module.tree)
        cache: dict[ast.AST, Bindings] = {}
        for node in ast.walk(module.tree):
            scope = _scope_for(module, node, parents, cache)
            _check_node(state, scope, node)

