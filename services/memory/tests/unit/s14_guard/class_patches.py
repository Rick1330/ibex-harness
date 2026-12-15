"""Post-class initializer patch detection."""

from __future__ import annotations

import ast

from .models import Module, ScanState
from .resolver import lookup_module

_INITIALIZER_NAMES = {"__init__", "__new__"}


def _imported_class(
    state: ScanState, module: Module, name: str
) -> tuple[Module, str] | None:
    binding = module.import_bindings.get(name)
    if binding is None:
        return None
    _, imported_module, original, _ = binding
    candidate = f"{imported_module}.{original}" if imported_module else original
    target = lookup_module(state, candidate)
    if target is None or original not in target.classes:
        return None
    return target, original


def _resolve_name_class(
    state: ScanState, module: Module, name: str
) -> tuple[Module, str] | None:
    if name in module.classes:
        return module, name
    return _imported_class(state, module, name)


def _module_for_name(
    state: ScanState, module: Module, name: str
) -> Module | None:
    alias = module.module_aliases.get(name)
    if alias is not None:
        return lookup_module(state, alias)
    binding = module.import_bindings.get(name)
    if binding is None:
        return None
    _, imported_module, original, _ = binding
    candidate = f"{imported_module}.{original}" if imported_module else original
    return lookup_module(state, candidate)


def _module_for_attribute(
    state: ScanState, module: Module, expr: ast.AST
) -> Module | None:
    if isinstance(expr, ast.Name):
        return _module_for_name(state, module, expr.id)
    if isinstance(expr, ast.Attribute):
        return _module_for_attribute(state, module, expr.value)
    return None


def _resolve_attribute_class(
    state: ScanState, module: Module, expr: ast.Attribute
) -> tuple[Module, str] | None:
    target_module = _module_for_attribute(state, module, expr.value)
    if target_module is None or expr.attr not in target_module.classes:
        return None
    return target_module, expr.attr


def _resolve_class_reference(
    state: ScanState, module: Module, expr: ast.AST
) -> tuple[Module, str] | None:
    if isinstance(expr, ast.Name):
        return _resolve_name_class(state, module, expr.id)
    if isinstance(expr, ast.Attribute):
        return _resolve_attribute_class(state, module, expr)
    return None


def _mark_patched_class(
    state: ScanState, module: Module, reference: ast.AST
) -> None:
    resolved = _resolve_class_reference(state, module, reference)
    if resolved is None:
        return
    target_module, class_name = resolved
    target_module.unsupported_classes.add(class_name)


def _is_initializer_name(value: ast.AST) -> bool:
    if not isinstance(value, ast.Constant):
        return False
    if not isinstance(value.value, str):
        return False
    return value.value in _INITIALIZER_NAMES


def _mark_patch_call(state: ScanState, module: Module, node: ast.Call) -> None:
    direct = isinstance(node.func, ast.Name) and node.func.id == "setattr"
    dunder = isinstance(node.func, ast.Attribute) and node.func.attr == "__setattr__"
    if not direct and not dunder:
        return
    if len(node.args) < 2:
        return
    if not _is_initializer_name(node.args[1]):
        return
    _mark_patched_class(state, module, node.args[0])


def _patch_targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        return list(node.targets)
    if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        return [node.target]
    return []


def _mark_class_patch_node(state: ScanState, module: Module, node: ast.AST) -> None:
    if isinstance(node, ast.Call):
        _mark_patch_call(state, module, node)
        return
    for target in _patch_targets(node):
        if isinstance(target, ast.Attribute) and target.attr in _INITIALIZER_NAMES:
            _mark_patched_class(state, module, target.value)


def collect_class_patches(state: ScanState) -> None:
    for module in state.by_relative.values():
        for node in ast.walk(module.tree):
            _mark_class_patch_node(state, module, node)
