"""Post-class initializer patch detection."""

from __future__ import annotations

import ast

from .ast_utils import import_module_name, unparse
from .models import Module, ScanState, Scope, Site, Symbol
from .mutation_builtins import _expr_is_mutation_builtin
from .partials import is_partial_call_expression
from .resolver import (
    callee_symbol,
    lookup_module,
    module_path,
    resolve_from_binding,
    symbol,
)
from .scopes import (
    Bindings,
    Frame,
    merge_frames,
    parents_map,
    scope_cache_key,
    visible_frames,
)

_INITIALIZER_NAMES = {"__init__", "__new__"}
_ClassRef = tuple[str, str]
_MUTATION_NAMES = {"setattr", "delattr"}


class _ClassResolver:
    def __init__(self, state: ScanState, module: Module) -> None:
        self.state = state
        self.module = module
        self._candidate_cache: dict[
            tuple[int, str], set[_ClassRef]
        ] = {}
        self._mutation_cache: dict[
            tuple[int, str], frozenset[str]
        ] = {}

    def _symbol_class(self, value: Symbol | None) -> set[_ClassRef]:
        if value is None or value.kind != "class":
            return set()
        module = self.state.by_relative.get(value.module)
        if module is None or value.name not in module.classes:
            return set()
        return {(value.module, value.name)}

    def _module_class_named(
        self, module: Module, name: str
    ) -> set[_ClassRef]:
        if name in module.classes:
            return {(module.relative, name)}
        return set()

    def _local_import_symbol(
        self, raw: str, original: str
    ) -> Symbol | None:
        level = len(raw) - len(raw.lstrip("."))
        target = raw[level:] or None
        normalized = import_module_name(self.module, target, level)
        if normalized is None:
            return None
        return resolve_from_binding(self.state, normalized, original, 0)

    def _lookup_name(self, name: str) -> Symbol | None:
        return symbol(self.state, self.module, name)

    def _name_candidates(
        self, scope: Scope, name: str, active: set[str]
    ) -> set[_ClassRef]:
        if name in active:
            return set()
        key = (id(scope.bindings), name)
        cached = self._candidate_cache.get(key)
        if cached is not None:
            return set(cached)
        entries = scope.bindings.get(name)
        if entries:
            candidates = self._binding_candidates(
                scope.bindings, entries, active | {name}
            )
            if candidates:
                self._candidate_cache[key] = set(candidates)
                return candidates
        resolved = self._symbol_class(self._lookup_name(name))
        if resolved:
            self._candidate_cache[key] = set(resolved)
            return resolved
        fallback = self._module_class_named(self.module, name)
        self._candidate_cache[key] = set(fallback)
        return fallback

    def _binding_candidates(
        self,
        bindings: Bindings,
        entries: list[tuple[ast.AST | None, str]],
        active: set[str],
    ) -> set[_ClassRef]:
        candidates: set[_ClassRef] = set()
        local_scope = Scope(module=self.module, fn=None, bindings=bindings)
        for rhs, kind in entries:
            candidates |= self._entry_candidates(
                local_scope, rhs, kind, active
            )
        return candidates

    def _entry_candidates(
        self,
        scope: Scope,
        rhs: ast.AST | None,
        kind: str,
        active: set[str],
    ) -> set[_ClassRef]:
        if kind.startswith("local_import:"):
            payload = kind.split(":", 1)[1]
            raw, separator, original = payload.partition(":")
            if not separator:
                return set()
            return self._symbol_class(self._local_import_symbol(raw, original))
        if kind in {"assign", "ann", "unpack_assign"} and rhs is not None:
            return self.candidates(scope, rhs, active)
        return set()

    def _attribute_candidates(
        self, scope: Scope, expr: ast.Attribute
    ) -> set[_ClassRef]:
        resolved = self._symbol_class(callee_symbol(self.state, scope, expr))
        if resolved:
            return resolved
        path = module_path(self.state, scope, expr.value)
        target = lookup_module(self.state, path) if path is not None else None
        if target is not None:
            return self._module_class_named(target, expr.attr)
        return set()

    def _union_candidates(
        self,
        scope: Scope,
        expressions: list[ast.AST],
        active: set[str],
    ) -> set[_ClassRef]:
        candidates: set[_ClassRef] = set()
        for expression in expressions:
            candidates |= self.candidates(scope, expression, active)
        return candidates

    def _compound_candidates(
        self, scope: Scope, expr: ast.AST, active: set[str]
    ) -> set[_ClassRef]:
        if isinstance(expr, ast.IfExp):
            return self._union_candidates(
                scope, [expr.body, expr.orelse], active
            )
        if isinstance(expr, ast.BoolOp):
            return self._union_candidates(scope, expr.values, active)
        return set()

    def candidates(
        self, scope: Scope, expr: ast.AST, active: set[str]
    ) -> set[_ClassRef]:
        if isinstance(expr, ast.Name):
            return self._name_candidates(scope, expr.id, active)
        if isinstance(expr, ast.Attribute):
            return self._attribute_candidates(scope, expr)
        return self._compound_candidates(scope, expr, active)

    def _fallback(self, leaf: str | None) -> set[_ClassRef]:
        if leaf is None:
            return set()
        return {
            (module.relative, leaf)
            for module in self.state.by_relative.values()
            if leaf in module.classes
        }

    def _report_unresolved(
        self, reference: ast.AST, scope: Scope
    ) -> None:
        function = (
            getattr(scope.fn, "name", "<lambda>")
            if scope.fn is not None
            else "<module>"
        )
        site = Site(
            file=self.module.relative,
            line=getattr(reference, "lineno", 0),
            kind="class_patch_unresolved",
            function=function,
        )
        self.state.report(
            site.violation(
                unparse(reference)[:200], ("class_patch_target",)
            )
        )

    def mark_patched(self, reference: ast.AST, scope: Scope) -> None:
        self._candidate_cache = {}
        candidates = self.candidates(scope, reference, set())
        if not candidates:
            candidates = self._fallback(_leaf_name(reference))
        if not candidates:
            self._report_unresolved(reference, scope)
            return
        for relative, class_name in candidates:
            target_module = self.state.by_relative.get(relative)
            if target_module is not None:
                target_module.unsupported_classes.add(class_name)

    def _mutation_names(
        self, scope: Scope, expr: ast.AST, active: set[str]
    ) -> set[str]:
        if isinstance(expr, ast.IfExp):
            return self._union_mutation_names(
                scope, [expr.body, expr.orelse], active
            )
        if isinstance(expr, ast.BoolOp):
            return self._union_mutation_names(scope, expr.values, active)
        if isinstance(expr, ast.Name):
            return self._name_mutation_names(scope, expr, active)
        return self._mutation_expr_names(scope, expr)

    def _union_mutation_names(
        self,
        scope: Scope,
        expressions: list[ast.AST],
        active: set[str],
    ) -> set[str]:
        names: set[str] = set()
        for expression in expressions:
            names |= self._mutation_names(scope, expression, active)
        return names

    def _name_mutation_names(
        self, scope: Scope, expr: ast.Name, active: set[str]
    ) -> set[str]:
        if expr.id in active:
            return set()
        key = (id(scope.bindings), expr.id)
        cached = self._mutation_cache.get(key)
        if cached is not None:
            return set(cached)
        entries = scope.bindings.get(expr.id)
        if entries:
            names = self._binding_mutation_names(
                scope, entries, active | {expr.id}
            )
        else:
            names = self._mutation_expr_names(scope, expr)
        self._mutation_cache[key] = frozenset(names)
        return names

    def _mutation_expr_names(
        self, scope: Scope, expr: ast.AST
    ) -> set[str]:
        mutation = _expr_is_mutation_builtin(self.state, scope, expr, set())
        if mutation in _MUTATION_NAMES:
            return {mutation}
        return self._symbol_mutation_names(
            callee_symbol(self.state, scope, expr)
        )

    def _symbol_mutation_names(self, value: Symbol | None) -> set[str]:
        if value is None or value.kind != "external":
            return set()
        if value.external_module not in {"builtins", "operator"}:
            return set()
        if value.name in _MUTATION_NAMES:
            return {value.name}
        return set()

    def _binding_mutation_names(
        self,
        scope: Scope,
        entries: list[tuple[ast.AST | None, str]],
        active: set[str],
    ) -> set[str]:
        names: set[str] = set()
        for rhs, kind in entries:
            if kind in {"assign", "ann", "unpack_assign"} and rhs is not None:
                names |= self._mutation_names(scope, rhs, active)
                continue
            if kind.startswith("local_import:"):
                names |= self._local_import_mutation_names(kind)
        return names

    def _local_import_mutation_names(self, kind: str) -> set[str]:
        payload = kind.split(":", 1)[1]
        raw, separator, original = payload.partition(":")
        if not separator:
            return set()
        return self._symbol_mutation_names(
            self._local_import_symbol(raw, original)
        )

    def mutation_names(self, scope: Scope, expr: ast.AST) -> set[str]:
        return self._mutation_names(scope, expr, set())

    def _mark_partial_args(
        self,
        setter: ast.AST,
        args: list[ast.AST],
        scope: Scope,
    ) -> None:
        if len(args) < 2:
            return
        if not _is_initializer_name(args[1]):
            return
        names = self.mutation_names(scope, setter)
        if not names & _MUTATION_NAMES:
            return
        self.mark_patched(args[0], scope)

    def _partial_shape_args(
        self, node: ast.Call, scope: Scope
    ) -> tuple[ast.AST, list[ast.AST]] | None:
        if len(node.args) < 3 or isinstance(node.args[0], ast.Starred):
            return None
        if not _is_initializer_name(node.args[2]):
            return None
        if not self.mutation_names(scope, node.args[0]) & _MUTATION_NAMES:
            return None
        return node.args[0], list(node.args[1:])

    def _bound_partial_shape(
        self, node: ast.Call, scope: Scope
    ) -> tuple[ast.AST, list[ast.AST]] | None:
        func = node.func
        if not isinstance(func, ast.Call) or len(func.args) < 2:
            return None
        full = [*func.args[1:], *node.args]
        if len(full) < 2 or not _is_initializer_name(full[1]):
            return None
        if not self.mutation_names(scope, func.args[0]) & _MUTATION_NAMES:
            return None
        return func.args[0], full

    def _direct_partial_args(
        self, node: ast.Call, scope: Scope
    ) -> tuple[ast.AST, list[ast.AST]] | None:
        if is_partial_call_expression(self.state, scope, node):
            return node.args[0], list(node.args[1:])
        func = node.func
        if isinstance(func, ast.Call) and is_partial_call_expression(
            self.state, scope, func
        ):
            return func.args[0], [*func.args[1:], *node.args]
        return None

    def _shape_partial_args(
        self, node: ast.Call, scope: Scope
    ) -> tuple[ast.AST, list[ast.AST]] | None:
        func = node.func
        if not _known_ordinary_callee(self, scope, func):
            shape = self._partial_shape_args(node, scope)
            if shape is not None:
                return shape
        if not isinstance(func, ast.Call):
            return None
        if _known_ordinary_callee(self, scope, func.func):
            return None
        return self._bound_partial_shape(node, scope)

    def mark_partial_patch(self, node: ast.Call, scope: Scope) -> bool:
        found = self._direct_partial_args(node, scope)
        if found is None:
            found = self._shape_partial_args(node, scope)
        if found is None:
            return False
        self._mark_partial_args(found[0], found[1], scope)
        return True


def _leaf_name(reference: ast.AST) -> str | None:
    if isinstance(reference, ast.Name):
        return reference.id
    if isinstance(reference, ast.Attribute):
        return reference.attr
    return None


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
    owner = _scope_owner(frames)
    return Scope(
        module=module,
        fn=owner,
        bindings=merge_frames(
            frames, include_parameters=True, parameter_owner=owner
        ),
    )


def _is_initializer_name(value: ast.AST) -> bool:
    if not isinstance(value, ast.Constant):
        return False
    if not isinstance(value.value, str):
        return False
    return value.value in _INITIALIZER_NAMES


def _symbol_is_ordinary_callee(value: Symbol | None) -> bool:
    if value is None:
        return False
    if value.kind in {"function", "class"}:
        return True
    if value.kind != "external":
        return False
    if value.external_module not in {"builtins", "operator", "functools"}:
        return False
    return value.name not in _MUTATION_NAMES and value.name != "partial"


def _local_import_ordinary(
    resolver: _ClassResolver, kind: str
) -> bool:
    payload = kind.split(":", 1)[1]
    raw, separator, original = payload.partition(":")
    if not separator:
        return False
    return _symbol_is_ordinary_callee(
        resolver._local_import_symbol(raw, original)
    )


def _binding_is_ordinary(
    resolver: _ClassResolver, rhs: ast.AST | None, kind: str
) -> bool:
    if kind == "definition":
        return True
    if kind in {"assign", "ann"} and isinstance(rhs, ast.Lambda):
        return True
    if kind.startswith("local_import:"):
        return _local_import_ordinary(resolver, kind)
    return False


def _known_ordinary_callee(
    resolver: _ClassResolver, scope: Scope, func: ast.AST
) -> bool:
    if isinstance(func, ast.Name):
        entries = scope.bindings.get(func.id, [])
        if any(
            _binding_is_ordinary(resolver, rhs, kind)
            for rhs, kind in entries
        ):
            return True
        return _symbol_is_ordinary_callee(
            symbol(resolver.state, resolver.module, func.id)
        )
    if isinstance(func, ast.Attribute):
        return _symbol_is_ordinary_callee(
            callee_symbol(resolver.state, scope, func)
        )
    return False


def _is_patch_callable(
    resolver: _ClassResolver, node: ast.Call, scope: Scope
) -> bool:
    mutation = resolver.mutation_names(scope, node.func)
    if mutation & _MUTATION_NAMES:
        return True
    if (
        isinstance(node.func, ast.Attribute)
        and node.func.attr == "__setattr__"
    ):
        return True
    if _known_ordinary_callee(resolver, scope, node.func):
        return False
    if isinstance(node.args[0], ast.Starred):
        return False
    return callee_symbol(resolver.state, scope, node.func) is None


def _mark_patch_call(
    resolver: _ClassResolver, node: ast.Call, scope: Scope
) -> None:
    if resolver.mark_partial_patch(node, scope):
        return
    if len(node.args) < 2:
        return
    if not _is_initializer_name(node.args[1]):
        return
    if not _is_patch_callable(resolver, node, scope):
        return
    resolver.mark_patched(node.args[0], scope)


def _patch_targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        return list(node.targets)
    if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        return [node.target]
    if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        return [node.target]
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return [
            item.optional_vars
            for item in node.items
            if item.optional_vars is not None
        ]
    return []


def _iter_attribute_targets(target: ast.AST):
    if isinstance(target, ast.Starred):
        yield from _iter_attribute_targets(target.value)
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _iter_attribute_targets(element)
        return
    if isinstance(target, ast.Attribute):
        yield target


def _mark_class_patch_node(
    resolver: _ClassResolver, node: ast.AST, scope: Scope
) -> None:
    if isinstance(node, ast.Call):
        _mark_patch_call(resolver, node, scope)
        return
    for target in _patch_targets(node):
        for attribute in _iter_attribute_targets(target):
            if attribute.attr in _INITIALIZER_NAMES:
                resolver.mark_patched(attribute.value, scope)


def collect_class_patches(state: ScanState) -> None:
    for module in state.by_relative.values():
        resolver = _ClassResolver(state, module)
        parents = parents_map(module.tree)
        cache: dict[ast.AST, Bindings] = {}
        scope_cache: dict[ast.AST, Scope] = {}
        for node in ast.walk(module.tree):
            key = scope_cache_key(module, node, parents)
            scope = scope_cache.get(key)
            if scope is None:
                scope = _scope_for(module, node, parents, cache)
                scope_cache[key] = scope
            _mark_class_patch_node(resolver, node, scope)
