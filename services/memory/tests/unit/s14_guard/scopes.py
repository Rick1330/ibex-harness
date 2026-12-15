"""Lexical scope frames for guard checks."""

from __future__ import annotations

import ast

from .ast_utils import bindings_map, function_params
from .models import Module

Bindings = dict[str, list[tuple[ast.AST | None, str]]]
Frame = tuple[ast.AST | None, Bindings]

_SCOPE_BOUNDARY_TYPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Lambda,
    ast.ClassDef,
)
_FUNCTION_BOUNDARY_TYPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Lambda,
)


def parents_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    return parents


def _is_function_boundary(boundary: ast.AST) -> bool:
    return isinstance(boundary, _FUNCTION_BOUNDARY_TYPES)


def _function_header_nodes(parent: ast.AST) -> list[ast.AST]:
    nodes = [parent.args]  # type: ignore[attr-defined]
    if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
        nodes.extend(parent.decorator_list)
        if parent.returns is not None:
            nodes.append(parent.returns)
    return nodes


def _class_header_nodes(parent: ast.ClassDef) -> list[ast.AST]:
    return [*parent.bases, *parent.keywords, *parent.decorator_list]


def _is_header_child(child: ast.AST, parent: ast.AST) -> bool:
    if isinstance(parent, _FUNCTION_BOUNDARY_TYPES):
        return child in _function_header_nodes(parent)
    if isinstance(parent, ast.ClassDef):
        return child in _class_header_nodes(parent)
    return False


def _should_add_boundary(node: ast.AST, child: ast.AST | None) -> bool:
    if not isinstance(node, _SCOPE_BOUNDARY_TYPES):
        return False
    if child is None:
        return True
    return not _is_header_child(child, node)


def _scope_boundaries(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> list[ast.AST]:
    boundaries: list[ast.AST] = []
    child: ast.AST | None = None
    current: ast.AST | None = node
    while current is not None:
        if _should_add_boundary(current, child):
            boundaries.append(current)
        child = current
        current = parents.get(current)
    return boundaries


def _is_visible_boundary(
    boundary: ast.AST, seen_function: bool, seen_class: bool
) -> bool:
    if _is_function_boundary(boundary):
        return True
    if isinstance(boundary, ast.ClassDef):
        return not any((seen_function, seen_class))
    return True


def _visible_boundaries(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> list[ast.AST]:
    visible: list[ast.AST] = []
    seen_function = False
    seen_class = False
    for boundary in _scope_boundaries(node, parents):
        if _is_visible_boundary(boundary, seen_function, seen_class):
            visible.append(boundary)
        seen_function = seen_function or _is_function_boundary(boundary)
        seen_class = seen_class or isinstance(boundary, ast.ClassDef)
    return visible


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
    frames = [
        (boundary, _frame_bindings(boundary, module, cache))
        for boundary in _visible_boundaries(node, parents)
    ]
    frames.append((None, _frame_bindings(None, module, cache)))
    return frames


def scope_cache_key(
    module: Module, node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> ast.AST:
    boundaries = _visible_boundaries(node, parents)
    return boundaries[0] if boundaries else module.tree


def _frame_parameters(boundary: ast.AST | None) -> list[str]:
    if boundary is None:
        return []
    if not _is_function_boundary(boundary):
        return []
    return function_params(boundary)


def _frame_parameters_for(
    boundary: ast.AST | None,
    include_parameters: bool,
    parameter_owner: ast.AST | None,
) -> list[str]:
    if not include_parameters:
        return []
    if boundary is parameter_owner:
        return []
    return _frame_parameters(boundary)


def _merge_frame(
    merged: Bindings,
    boundary: ast.AST | None,
    bindings: Bindings,
    parameters: list[str],
) -> None:
    for name, entries in bindings.items():
        merged[name] = list(entries)
    for param in parameters:
        merged[param] = [(None, "parameter")]


def merge_frames(
    frames: list[Frame],
    *,
    include_parameters: bool = False,
    parameter_owner: ast.AST | None = None,
) -> Bindings:
    merged: Bindings = {}
    for boundary, bindings in reversed(frames):
        parameters = _frame_parameters_for(
            boundary, include_parameters, parameter_owner
        )
        _merge_frame(merged, boundary, bindings, parameters)
    return merged
