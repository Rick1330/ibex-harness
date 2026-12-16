"""Lexical scope frames for guard checks."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from .ast_utils import bindings_map, function_params
from .models import Module, Scope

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
_COMPREHENSION_TYPES = (
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
_COMPOUND_STATEMENT_TYPES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
    getattr(ast, "TryStar", ast.Try),
)
_CLASS_SELF = object()
_CLASS_HEADER = object()


class _SourcedBindings(dict):
    def __init__(
        self,
        values: Bindings | None = None,
        sources: dict[int, object] | None = None,
    ) -> None:
        super().__init__(values or {})
        self.sources: dict[int, object] = sources or {}


@dataclass
class _FrameLookup:
    module: Module
    cache: dict[object, Bindings]
    node: ast.AST
    parents: dict[ast.AST, ast.AST]


@dataclass(frozen=True)
class ScopeBuildOptions:
    fn: ast.AST | None
    include_parameters: bool = False
    parameter_owner: ast.AST | None = None
    cache: dict[object, object] = field(
        default_factory=dict, compare=False
    )


@dataclass
class _ClassPlan:
    snapshots: dict[ast.stmt, Bindings]
    additions: dict[
        ast.stmt, list[tuple[str, tuple[ast.AST | None, str]]]
    ]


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
    if isinstance(node, _COMPREHENSION_TYPES):
        return True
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


def _is_descendant(
    node: ast.AST, ancestor: ast.AST, parents: dict[ast.AST, ast.AST]
) -> bool:
    current: ast.AST | None = node
    while current is not None:
        if current is ancestor:
            return True
        current = parents.get(current)
    return False


def _in_first_comprehension_iterable(
    boundary: ast.AST,
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> bool:
    generators = getattr(boundary, "generators", [])
    if not generators:
        return False
    return _is_descendant(node, generators[0].iter, parents)


def _visible_boundaries(
    node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> list[ast.AST]:
    visible: list[ast.AST] = []
    seen_function = False
    seen_class = False
    for boundary in _scope_boundaries(node, parents):
        if isinstance(boundary, _COMPREHENSION_TYPES):
            if _in_first_comprehension_iterable(
                boundary, node, parents
            ):
                continue
            visible.append(boundary)
            seen_function = True
            continue
        if _is_visible_boundary(boundary, seen_function, seen_class):
            visible.append(boundary)
        seen_function = seen_function or _is_function_boundary(boundary)
        seen_class = seen_class or isinstance(boundary, ast.ClassDef)
    return visible


def _bound_target_names(target: ast.AST) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _bound_target_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for element in target.elts:
            names |= _bound_target_names(element)
        return names
    return set()


def _comprehension_bindings(boundary: ast.AST) -> Bindings:
    bindings: dict[str, list[tuple[ast.AST | None, str]]] = {}
    for generator in boundary.generators:  # type: ignore[attr-defined]
        for name in _bound_target_names(generator.target):
            bindings.setdefault(name, []).append(
                (generator.iter, "comprehension")
            )
    return bindings


def _class_statement(
    cls: ast.ClassDef, node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> object | ast.stmt:
    if node is cls:
        return _CLASS_SELF
    current: ast.AST | None = node
    while current is not None:
        parent = parents.get(current)
        if parent is cls:
            if any(current is item for item in cls.body):
                assert isinstance(current, ast.stmt)
                return current
            return _CLASS_HEADER
        current = parent
    return _CLASS_HEADER


def _synthetic_bindings(statement: ast.stmt) -> Bindings:
    synthetic = ast.Module(body=[statement], type_ignores=[])
    return bindings_map(synthetic)


def _delete_statement_entries(
    statement: ast.Delete,
) -> list[tuple[str, tuple[ast.AST | None, str]]]:
    names: set[str] = set()
    for target in statement.targets:
        names |= _bound_target_names(target)
    return [(name, (None, "class_deleted")) for name in sorted(names)]


def _plain_statement_entries(
    raw: Bindings,
    sources: dict[int, object],
    statement: ast.stmt,
) -> list[tuple[str, tuple[ast.AST | None, str]]]:
    entries: list[tuple[str, tuple[ast.AST | None, str]]] = []
    for name, raw_entries in raw.items():
        sources.update(
            {id(entry): statement for entry in raw_entries}
        )
        entries.extend((name, entry) for entry in raw_entries)
    return entries


def _statement_entries(
    statement: ast.stmt, sources: dict[int, object]
) -> tuple[
    list[tuple[str, tuple[ast.AST | None, str]]],
    list[tuple[str, tuple[ast.AST | None, str]]],
]:
    if isinstance(statement, ast.Delete):
        return _delete_statement_entries(statement), []
    raw = _synthetic_bindings(statement)
    if isinstance(statement, _COMPOUND_STATEMENT_TYPES):
        entries = [
            (name, (None, "class_uncertain")) for name in raw
        ]
        return entries, entries
    return _plain_statement_entries(raw, sources, statement), []


def _build_class_plan(cls: ast.ClassDef) -> _ClassPlan:
    sources: dict[int, object] = {}
    prefix: dict[str, list[tuple[ast.AST | None, str]]] = {}
    snapshots: dict[ast.stmt, Bindings] = {}
    additions: dict[
        ast.stmt, list[tuple[str, tuple[ast.AST | None, str]]]
    ] = {}
    for statement in cls.body:
        after, extras = _statement_entries(statement, sources)
        snapshot = _SourcedBindings(
            {name: list(entries) for name, entries in prefix.items()},
            sources,
        )
        for name, entry in extras:
            snapshot.setdefault(name, []).append(entry)
        snapshots[statement] = snapshot
        additions[statement] = after
        for name, entry in after:
            prefix.setdefault(name, []).append(entry)
    return _ClassPlan(snapshots, additions)


def _class_plan(cls: ast.ClassDef, cache: dict[object, object]) -> _ClassPlan:
    key = ("class_plan", cls)
    cached = cache.get(key)
    if isinstance(cached, _ClassPlan):
        return cached
    plan = _build_class_plan(cls)
    cache[key] = plan
    return plan


def _class_frame_bindings(
    cls: ast.ClassDef, lookup: _FrameLookup
) -> Bindings:
    statement = _class_statement(cls, lookup.node, lookup.parents)
    if statement is _CLASS_SELF:
        return bindings_map(cls)
    if statement is _CLASS_HEADER:
        return {}
    assert isinstance(statement, ast.stmt)
    plan = _class_plan(cls, lookup.cache)
    return plan.snapshots.get(statement, {})


def _frame_bindings(
    boundary: ast.AST | None, lookup: _FrameLookup
) -> Bindings:
    if isinstance(boundary, ast.ClassDef):
        return _class_frame_bindings(boundary, lookup)
    if isinstance(boundary, _COMPREHENSION_TYPES):
        return _comprehension_bindings(boundary)
    module = lookup.module
    key = module.tree if boundary is None else boundary
    bindings = lookup.cache.get(key)
    if bindings is not None:
        return bindings
    bindings = _raw_frame_bindings(boundary, module, key)
    lookup.cache[key] = bindings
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
    cache: dict[object, Bindings],
) -> list[Frame]:
    lookup = _FrameLookup(module, cache, node, parents)
    frames = [
        (boundary, _frame_bindings(boundary, lookup))
        for boundary in _visible_boundaries(node, parents)
    ]
    frames.append((None, _frame_bindings(None, lookup)))
    return frames


def scope_cache_key(
    module: Module, node: ast.AST, parents: dict[ast.AST, ast.AST]
) -> object:
    boundaries = _visible_boundaries(node, parents)
    if not boundaries:
        return module.tree
    innermost = boundaries[0]
    if isinstance(innermost, ast.ClassDef):
        return (innermost, _class_statement(innermost, node, parents))
    return innermost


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


def _advance_class_scope(
    scope: Scope,
    additions: list[tuple[str, tuple[ast.AST | None, str]]],
) -> Scope:
    merged = dict(scope.bindings)
    origins = dict(scope.origins)
    entry_origins = dict(scope.entry_origins)
    touched: set[str] = set()
    for name, entry in additions:
        if name not in touched:
            merged[name] = list(scope.bindings.get(name, ()))
            touched.add(name)
        merged[name].append(entry)
        entry_origins[id(entry)] = scope
    if not touched:
        return scope
    next_scope = Scope(
        module=scope.module,
        fn=scope.fn,
        bindings=merged,
        origins=origins,
        entry_origins=entry_origins,
    )
    for name in touched:
        origins[name] = next_scope
    return next_scope


def _class_scope_chain(
    cls: ast.ClassDef, previous: Scope, options: ScopeBuildOptions
) -> dict[int, Scope]:
    cache = options.cache
    key = ("class_chain", cls, id(options.fn))
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached
    plan = _class_plan(cls, cache)
    chain: dict[int, Scope] = {}
    scope = previous
    for statement in cls.body:
        next_scope = _advance_class_scope(
            scope, plan.additions[statement]
        )
        if isinstance(statement, _COMPOUND_STATEMENT_TYPES):
            node_scope = next_scope
        else:
            node_scope = scope
        chain[id(plan.snapshots[statement])] = node_scope
        scope = next_scope
    cache[key] = chain
    return chain


def _extend_scope(
    previous: Scope,
    boundary: ast.AST | None,
    bindings: Bindings,
    options: ScopeBuildOptions,
) -> Scope:
    if isinstance(boundary, ast.ClassDef):
        chain = _class_scope_chain(boundary, previous, options)
        matched = chain.get(id(bindings))
        if matched is not None:
            return matched
    parameters = _frame_parameters_for(
        boundary,
        options.include_parameters,
        options.parameter_owner,
    )
    merged = dict(previous.bindings)
    origins = dict(previous.origins)
    entry_origins = dict(previous.entry_origins)
    _merge_frame(merged, boundary, bindings, parameters)
    fn = (
        boundary
        if _is_function_boundary(boundary)
        else previous.fn
    )
    scope = Scope(
        module=previous.module,
        fn=fn,
        bindings=merged,
        origins=origins,
        entry_origins=entry_origins,
    )
    for name in bindings:
        origins[name] = scope
    for param in parameters:
        origins[param] = scope
    return scope


def build_scope(
    module: Module,
    frames: list[Frame],
    options: ScopeBuildOptions,
) -> Scope:
    scope = Scope(module=module, fn=options.fn, bindings={})
    for boundary, bindings in reversed(frames):
        scope = _extend_scope(scope, boundary, bindings, options)
    return scope
