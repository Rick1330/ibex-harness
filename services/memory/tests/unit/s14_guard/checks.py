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
from .scopes import (
    Bindings,
    Frame,
    ScopeBuildOptions,
    build_scope,
    parents_map,
    scope_cache_key,
    visible_frames,
)
from .value_sources import (
    fail_closed_call_parameters,
    record_call_receiver_parameters,
)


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
    cache: dict[object, Bindings],
) -> Scope:
    frames = visible_frames(module, node, parents, cache)
    fn = _scope_owner(frames)
    options = ScopeBuildOptions(
        fn=fn,
        include_parameters=True,
        parameter_owner=fn,
        cache=cache,
    )
    return build_scope(module, frames[:-1], options)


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


class _ScopeCache:
    def __init__(self) -> None:
        self.frames: dict[object, Bindings] = {}
        self.scopes: dict[object, Scope] = {}


def _cached_scope(
    module: Module,
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    store: _ScopeCache,
) -> Scope:
    key = scope_cache_key(module, node, parents)
    scope = store.scopes.get(key)
    if scope is None:
        scope = _scope_for(module, node, parents, store.frames)
        store.scopes[key] = scope
    return scope


_RECEIVER_PROPAGATION_PASSES = 32


def _call_sites(
    state: ScanState,
) -> tuple[
    list[tuple[Scope, ast.Call]],
    dict[str, tuple[dict[ast.AST, ast.AST], _ScopeCache]],
]:
    sites: list[tuple[Scope, ast.Call]] = []
    prepared: dict[
        str, tuple[dict[ast.AST, ast.AST], _ScopeCache]
    ] = {}
    for module in state.by_relative.values():
        parents = parents_map(module.tree)
        store = _ScopeCache()
        prepared[module.relative] = (parents, store)
        for node in ast.walk(module.tree):
            if not isinstance(node, ast.Call):
                continue
            scope = _cached_scope(module, node, parents, store)
            sites.append((scope, node))
    return sites, prepared


def _propagate_pass(
    state: ScanState,
    sites: list[tuple[Scope, ast.Call]],
    *,
    finalize: bool = False,
) -> bool:
    results = [
        record_call_receiver_parameters(
            state, scope, call, finalize=finalize
        )
        for scope, call in sites
    ]
    return any(results)


def _propagation_limit(sites: list[tuple[Scope, ast.Call]]) -> int:
    return max(
        _RECEIVER_PROPAGATION_PASSES,
        len(sites) * 2 + _RECEIVER_PROPAGATION_PASSES,
    )


def _run_propagation(
    state: ScanState,
    sites: list[tuple[Scope, ast.Call]],
    *,
    finalize: bool = False,
) -> bool:
    for _ in range(_propagation_limit(sites)):
        if not _propagate_pass(state, sites, finalize=finalize):
            return True
    return False


def _fail_closed_all(
    state: ScanState, sites: list[tuple[Scope, ast.Call]]
) -> None:
    for scope, call in sites:
        fail_closed_call_parameters(state, scope, call)


def _propagate_call_receivers(
    state: ScanState, sites: list[tuple[Scope, ast.Call]]
) -> None:
    if not _run_propagation(state, sites):
        _fail_closed_all(state, sites)
        return
    if not _run_propagation(state, sites, finalize=True):
        _fail_closed_all(state, sites)


def run_checks(state: ScanState) -> None:
    for module in state.by_relative.values():
        _report_contracts(state, module)
    sites, prepared = _call_sites(state)
    _propagate_call_receivers(state, sites)
    for module in state.by_relative.values():
        parents, store = prepared[module.relative]
        for node in ast.walk(module.tree):
            scope = _cached_scope(module, node, parents, store)
            _check_node(state, scope, node)

