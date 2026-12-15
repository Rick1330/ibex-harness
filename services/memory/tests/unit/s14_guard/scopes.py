"""Lexical scope frames for guard checks."""

from __future__ import annotations

import ast

from .ast_utils import bindings_map, function_params
from .models import Module

Bindings = dict[str, list[tuple[ast.AST | None, str]]]
Frame = tuple[ast.AST | None, Bindings]


def parents_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _scope_boundaries(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> list[ast.AST]:
    boundaries: list[ast.AST] = []
    current: ast.AST | None = node
    while current is not None:
        if isinstance(
            current,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.Lambda,
                ast.ClassDef,
            ),
        ):
            boundaries.append(current)
        current = parents.get(current)
    return boundaries


def _is_function_boundary(boundary: ast.AST) -> bool:
    return isinstance(
        boundary, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    )


def _frame_bindings(
    boundary: ast.AST | None, module: Module, cache: dict[ast.AST, Bindings]
) -> Bindings:
    key = module.tree if boundary is None else boundary
    bindings = cache.get(key)
    if bindings is not None:
        return bindings
    bindings = _raw_frame_bindings(boundary, module, key)
    cache[key] = bindings
    return bindings


def _raw_frame_bindings(
    boundary: ast.AST | None, module: Module, key: ast.AST
) -> Bindings:
    raw = bindings_map(key)
    bindings = {name: list(entries) for name, entries in raw.items()}
    if boundary is None:
        for name, entries in module.global_bindings.items():
            bindings.setdefault(name, []).extend(entries)
        return bindings
    return bindings


def visible_frames(
    module: Module,
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    cache: dict[ast.AST, Bindings],
) -> list[Frame]:
    frames: list[Frame] = []
    seen_function = False
    for boundary in _scope_boundaries(node, parents):
        if _is_function_boundary(boundary):
            seen_function = True
        elif seen_function:
            continue
        frames.append((boundary, _frame_bindings(boundary, module, cache)))
    frames.append((None, _frame_bindings(None, module, cache)))
    return frames


def _frame_parameters(boundary: ast.AST) -> list[str]:
    if not isinstance(
        boundary, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    ):
        return []
    return function_params(boundary)


def outer_parameter_bindings(
    frames: list[Frame], owner: ast.AST | None
) -> Bindings:
    bindings: Bindings = {}
    for boundary, _ in frames:
        if boundary is owner or boundary is None:
            continue
        for param in _frame_parameters(boundary):
            bindings.setdefault(param, []).append((None, "parameter"))
    return bindings


def _add_parameter_bindings(
    merged: Bindings, frames: list[Frame], owner: ast.AST | None
) -> None:
    parameters = outer_parameter_bindings(frames, owner)
    for name, entries in parameters.items():
        merged.setdefault(name, []).extend(entries)


def merge_frames(
    frames: list[Frame],
    *,
    include_parameters: bool = False,
    parameter_owner: ast.AST | None = None,
) -> Bindings:
    merged: Bindings = {}
    for _, bindings in reversed(frames):
        for name, entries in bindings.items():
            merged.setdefault(name, []).extend(entries)
    if include_parameters:
        _add_parameter_bindings(merged, frames, parameter_owner)
    return merged
