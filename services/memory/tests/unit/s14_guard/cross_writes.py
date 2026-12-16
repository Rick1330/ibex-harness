"""Cross-module write invalidation for the S14 guard."""

from __future__ import annotations

import ast

from .ast_utils import (
    function_params,
    getattr_call_attr,
    import_module_name,
    is_import_builtins_call,
)
from .models import BUILTIN_MODULE, Module, ScanState, Scope
from .mutation_builtins import _expr_is_mutation_builtin
from .resolver import lookup_module, module_path
from .scopes import (
    Bindings,
    Frame,
    merge_frames,
    parents_map,
    visible_frames,
)


def module_bound_names(module: Module) -> set[str]:
    names = set(module.constants)
    names.update(module.functions)
    names.update(module.classes)
    names.update(module.import_bindings)
    names.update(module.module_aliases)
    return names


def _normalize_local_module(module: Module, raw: str) -> str | None:
    level = len(raw) - len(raw.lstrip("."))
    target = raw[level:] or None
    return import_module_name(module, target, level)


def _scope_owner(frames: list[Frame]) -> ast.AST | None:
    for boundary, _ in frames:
        if isinstance(
            boundary, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
        ):
            return boundary
    return None


class _CrossWriteCollector:
    def __init__(self, state: ScanState, module: Module) -> None:
        self.state = state
        self.module = module
        self._shadowed = False
        self._name_cache: dict[
            tuple[tuple[int, ...], str], tuple[frozenset[str], bool]
        ] = {}

    def collect(self) -> None:
        parents = parents_map(self.module.tree)
        cache: dict[ast.AST, Bindings] = {}
        for node in ast.walk(self.module.tree):
            frames = visible_frames(self.module, node, parents, cache)
            owner = _scope_owner(frames)
            scope = Scope(
                module=self.module,
                fn=owner,
                bindings=merge_frames(
                    frames,
                    include_parameters=True,
                    parameter_owner=owner,
                ),
            )
            self._process(node, scope, frames)

    def _process(self, node: ast.AST, scope: Scope, frames: list[Frame]) -> None:
        if isinstance(node, ast.Call):
            self._mark_call(node, scope, frames)
            return
        for target in _write_targets(node):
            self._mark_write(target, frames)

    def _mark_call(
        self, node: ast.Call, scope: Scope, frames: list[Frame]
    ) -> None:
        if _mutation_call_name(self.state, scope, node) is None:
            return
        if len(node.args) < 2 or isinstance(node.args[0], ast.Starred):
            return
        first, second = node.args[0], node.args[1]
        if not isinstance(second, ast.Constant) or not isinstance(second.value, str):
            return
        reference = _container_reference(first) or first
        self.mark_reference(reference, second.value, frames)

    def _mark_write(self, target: ast.AST, frames: list[Frame]) -> None:
        if isinstance(target, ast.Attribute):
            self.mark_reference(target.value, target.attr, frames)
            return
        if isinstance(target, ast.Subscript):
            self._mark_subscript_write(target, frames)
            return
        self._mark_unpacked_write(target, frames)

    def _mark_subscript_write(
        self, target: ast.Subscript, frames: list[Frame]
    ) -> None:
        key = _dict_subscript_key(target)
        if key is not None:
            self.mark_reference(key[0], key[1], frames)

    def _mark_unpacked_write(self, target: ast.AST, frames: list[Frame]) -> None:
        if isinstance(target, ast.Starred):
            self._mark_write(target.value, frames)
            return
        if isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._mark_write(element, frames)

    def _module_name_paths(self, name: str) -> set[str]:
        paths: set[str] = set()
        alias = self.module.module_aliases.get(name)
        if alias is not None:
            paths.add(alias)
        binding = self.module.import_bindings.get(name)
        if binding is not None:
            _, imported_module, original, _ = binding
            candidate = (
                f"{imported_module}.{original}" if imported_module else original
            )
            paths.add(candidate)
        return paths

    def _local_import_paths(self, kind: str) -> set[str]:
        payload = kind.split(":", 1)[1]
        raw, separator, original = payload.partition(":")
        if not separator:
            return set()
        normalized = _normalize_local_module(self.module, raw)
        if normalized is None:
            return {f"<invalid_relative:{raw}>.{original}"}
        if normalized:
            return {f"{normalized}.{original}"}
        return {original}

    def _entry_paths(
        self,
        frames: list[Frame],
        entry: tuple[ast.AST | None, str],
        active: set[str],
    ) -> set[str]:
        rhs, kind = entry
        if kind.startswith("local_module:"):
            return {kind.split(":", 1)[1]}
        if kind.startswith("local_import:"):
            return self._local_import_paths(kind)
        if kind not in {"assign", "ann", "unpack_assign"}:
            return set()
        if rhs is None:
            return set()
        return self._expression_module_paths(frames, rhs, active)

    def _entries_paths(
        self,
        frames: list[Frame],
        entries: list[tuple[ast.AST | None, str]],
        active: set[str],
    ) -> set[str]:
        paths: set[str] = set()
        for entry in entries:
            paths |= self._entry_paths(frames, entry, active)
        return paths

    def _mark_shadowed(self, name: str, outer_frames: list[Frame]) -> None:
        if name in module_bound_names(self.module):
            self._shadowed = True
            return
        for _, bindings in outer_frames:
            if name in bindings:
                self._shadowed = True
                return

    def _global_paths(
        self, frames: list[Frame], binding: tuple, active: set[str]
    ) -> set[str]:
        _, entries, name = binding
        module_frame = frames[-1]
        paths = self._entries_paths(
            frames, module_frame[1].get(name, []), active
        )
        paths |= self._entries_paths(frames, entries, active)
        if paths:
            return paths
        return self._module_name_paths(name)

    def _nonlocal_paths(
        self, frames: list[Frame], binding: tuple, active: set[str]
    ) -> set[str]:
        index, entries, name = binding
        outer = frames[index + 1 :]
        paths = self._name_expression_paths(outer, name, active)
        paths |= self._entries_paths(frames, entries, active)
        return paths

    def _declared_paths(
        self, frames: list[Frame], binding: tuple, active: set[str]
    ) -> set[str] | None:
        _, entries, _ = binding
        kinds = {kind for _, kind in entries}
        if "global" in kinds:
            return self._global_paths(frames, binding, active)
        if "nonlocal" in kinds:
            return self._nonlocal_paths(frames, binding, active)
        return None

    def _name_expression_paths(
        self, frames: list[Frame], name: str, active: set[str]
    ) -> set[str]:
        key = (tuple(id(bindings) for _, bindings in frames), name)
        cached = self._name_cache.get(key)
        if cached is not None:
            paths, shadowed = cached
            self._shadowed = self._shadowed or shadowed
            return set(paths)
        paths = self._resolve_name_expression_paths(frames, name, active)
        self._name_cache[key] = (frozenset(paths), self._shadowed)
        return paths

    def _resolve_name_expression_paths(
        self, frames: list[Frame], name: str, active: set[str]
    ) -> set[str]:
        for index, (boundary, bindings) in enumerate(frames):
            token = f"{id(bindings)}:{name}"
            if token in active:
                return set()
            next_active = active | {token}
            if _parameter_shadow(boundary, name):
                self._mark_shadowed(name, frames[index + 1 :])
                return set()
            entries = bindings.get(name)
            if not entries:
                continue
            binding = (index, entries, name)
            declared = self._declared_paths(frames, binding, next_active)
            if declared is not None:
                return declared
            paths = self._entries_paths(frames, entries, next_active)
            if paths:
                return paths
            self._mark_shadowed(name, frames[index + 1 :])
            return set()
        return self._module_name_paths(name)

    def _attribute_expression_paths(
        self,
        frames: list[Frame],
        expr: ast.Attribute,
        active: set[str],
    ) -> set[str]:
        paths: set[str] = set()
        for base in self._expression_module_paths(frames, expr.value, active):
            paths.add(f"{base}.{expr.attr}")
        return paths

    def _union_paths(
        self,
        frames: list[Frame],
        expressions: list[ast.AST],
        active: set[str],
    ) -> set[str]:
        paths: set[str] = set()
        for expression in expressions:
            paths |= self._expression_module_paths(frames, expression, active)
        return paths

    def _subscript_expression_paths(
        self, frames: list[Frame], expr: ast.Subscript, active: set[str]
    ) -> set[str]:
        container = expr.value
        if isinstance(container, (ast.Tuple, ast.List)):
            return self._union_paths(frames, list(container.elts), active)
        if isinstance(container, ast.Dict):
            values = [value for value in container.values if value is not None]
            return self._union_paths(frames, values, active)
        self._shadowed = True
        return set()

    def _compound_expression_paths(
        self,
        frames: list[Frame],
        expr: ast.AST,
        active: set[str],
    ) -> set[str]:
        if isinstance(expr, ast.IfExp):
            return self._union_paths(frames, [expr.body, expr.orelse], active)
        if isinstance(expr, ast.BoolOp):
            return self._union_paths(frames, expr.values, active)
        if isinstance(expr, ast.Subscript):
            return self._subscript_expression_paths(frames, expr, active)
        return set()

    def _expression_module_paths(
        self, frames: list[Frame], expr: ast.AST, active: set[str]
    ) -> set[str]:
        if isinstance(expr, ast.Name):
            return self._name_expression_paths(frames, expr.id, active)
        if isinstance(expr, ast.Attribute):
            return self._attribute_expression_paths(frames, expr, active)
        return self._compound_expression_paths(frames, expr, active)

    def _mark_module_attribute(self, target: Module, attribute: str) -> None:
        if attribute in module_bound_names(target):
            target.ambiguous.add(attribute)

    def _invalidate_all_modules(self, attribute: str) -> None:
        for target in self.state.by_relative.values():
            self._mark_module_attribute(target, attribute)

    def mark_reference(
        self,
        reference: ast.AST,
        attribute: str,
        frames: list[Frame],
    ) -> None:
        self._shadowed = False
        self._name_cache = {}
        if self.module.dynamic_globals:
            self._invalidate_all_modules(attribute)
            return
        paths = self._expression_module_paths(frames, reference, set())
        if self._shadowed:
            self._invalidate_all_modules(attribute)
            return
        for path in paths:
            target = lookup_module(self.state, path)
            if target is not None:
                self._mark_module_attribute(target, attribute)


def _is_function_boundary(boundary: ast.AST | None) -> bool:
    return isinstance(
        boundary, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
    )


def _parameter_shadow(boundary: ast.AST | None, name: str) -> bool:
    if not _is_function_boundary(boundary):
        return False
    return name in function_params(boundary)


def _attr_container_reference(base: ast.Attribute) -> ast.AST | None:
    if base.attr != "__dict__":
        return None
    return base.value


def _call_container_reference(base: ast.Call) -> ast.AST | None:
    attr = getattr_call_attr(base)
    if attr == "__dict__" and len(base.args) == 2:
        return base.args[0]
    if not isinstance(base.func, ast.Name) or base.func.id != "vars":
        return None
    if len(base.args) != 1:
        return None
    return base.args[0]


def _container_reference(base: ast.AST) -> ast.AST | None:
    if isinstance(base, ast.Attribute):
        return _attr_container_reference(base)
    if isinstance(base, ast.Call):
        return _call_container_reference(base)
    return None


def _dict_subscript_key(target: ast.Subscript) -> tuple[ast.AST, str] | None:
    slice_value = target.slice
    if not isinstance(slice_value, ast.Constant):
        return None
    if not isinstance(slice_value.value, str):
        return None
    reference = _container_reference(target.value)
    if reference is None:
        return None
    return reference, slice_value.value


def _mutation_call_name(
    state: ScanState, scope: Scope, node: ast.Call
) -> str | None:
    mutation = _expr_is_mutation_builtin(state, scope, node.func, set())
    if mutation is not None:
        return mutation
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr not in {"setattr", "delattr", "setitem"}:
        return None
    if module_path(state, scope, func.value) in {BUILTIN_MODULE, "operator"}:
        return func.attr
    if is_import_builtins_call(func.value):
        return func.attr
    return None


def _write_targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        return list(node.targets)
    if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        return [node.target]
    if isinstance(node, (ast.For, ast.AsyncFor)):
        return [node.target]
    if isinstance(node, ast.comprehension):
        return [node.target]
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return [
            item.optional_vars
            for item in node.items
            if item.optional_vars is not None
        ]
    return []


def collect_cross_module_writes(state: ScanState) -> None:
    for module in state.by_relative.values():
        _CrossWriteCollector(state, module).collect()
