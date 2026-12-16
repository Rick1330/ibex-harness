"""Attribute and field value-source resolution."""

from __future__ import annotations

import ast

from .ast_utils import (
    bindings_map,
    function_params,
    iter_scope_nodes,
    parameter_defaults,
    positional_param_names,
)
from .models import Module, ScanState, Scope
from .mutation_bindings import _entry_scope
from .value_receivers import (
    AttributeResolution,
    SourceValue,
    _annotation_receiver,
    _base_classes,
    _CallTarget,
    _class_has_member,
    _FieldEntry,
    _FieldInfo,
    _module_scope,
    _Receiver,
    _resolve_receivers,
)


def _assignment_pairs(node: ast.AST) -> list[tuple[ast.AST, ast.AST]]:
    if isinstance(node, ast.Assign):
        return [(target, node.value) for target in node.targets]
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return [(node.target, node.value)]
    if isinstance(node, ast.AugAssign):
        return [(node.target, node.value)]
    return []


def _same_base(left: ast.AST, right: ast.AST) -> bool:
    if isinstance(left, ast.Name) and isinstance(right, ast.Name):
        return left.id == right.id
    return ast.dump(left, include_attributes=False) == ast.dump(
        right, include_attributes=False
    )


def _scope_attribute_writes(
    scope: Scope, field: str, base: ast.AST
) -> tuple[SourceValue, ...]:
    root = scope.fn if scope.fn is not None else scope.module.tree
    values: list[SourceValue] = []
    for node in iter_scope_nodes(root):
        for target, value in _assignment_pairs(node):
            if not isinstance(target, ast.Attribute):
                continue
            if target.attr != field or not _same_base(target.value, base):
                continue
            values.append(SourceValue(value, scope))
    return tuple(values)


def _self_assignments(fn: ast.AST, field: str) -> list[_FieldEntry]:
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    params = positional_param_names(fn)
    self_name = params[0] if params else "self"
    entries: list[_FieldEntry] = []
    for node in iter_scope_nodes(fn):
        for target, value in _assignment_pairs(node):
            if not isinstance(target, ast.Attribute) or target.attr != field:
                continue
            if isinstance(target.value, ast.Name) and target.value.id == self_name:
                entries.append(_FieldEntry(value, fn))
    return entries


def _target_matches(target: ast.AST, field: str) -> bool:
    return isinstance(target, ast.Name) and target.id == field


def _ann_field_matches(stmt: ast.AST, field: str) -> bool:
    if not isinstance(stmt, ast.AnnAssign):
        return False
    return stmt.value is not None and _target_matches(stmt.target, field)


def _assign_field_matches(stmt: ast.AST, field: str) -> bool:
    if not isinstance(stmt, ast.Assign):
        return False
    return any(
        _target_matches(target, field) for target in stmt.targets
    )


def _field_value(stmt: ast.AST, field: str) -> ast.AST | None:
    if _ann_field_matches(stmt, field):
        return stmt.value  # type: ignore[union-attr]
    if _assign_field_matches(stmt, field):
        return stmt.value  # type: ignore[union-attr]
    return None


def _field_statement_entries(
    stmt: ast.AST, field: str
) -> list[_FieldEntry]:
    value = _field_value(stmt, field)
    return [] if value is None else [_FieldEntry(value, None)]


def _class_body_entries(cls: ast.ClassDef, field: str) -> list[_FieldEntry]:
    entries: list[_FieldEntry] = []
    for stmt in cls.body:
        entries.extend(_field_statement_entries(stmt, field))
    return entries


def _method_field_entries(cls: ast.ClassDef, field: str) -> list[_FieldEntry]:
    entries: list[_FieldEntry] = []
    for stmt in cls.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            entries.extend(_self_assignments(stmt, field))
    return entries


def _class_field_entries(cls: ast.ClassDef, field: str) -> list[_FieldEntry]:
    entries = _class_body_entries(cls, field)
    entries.extend(_method_field_entries(cls, field))
    return entries


def _field_info(
    state: ScanState, cls: ast.ClassDef, module: Module, field: str
) -> _FieldInfo:
    key = (id(cls), field)
    cached = state.attribute_field_cache.get(key)
    if isinstance(cached, _FieldInfo):
        return cached
    entries: list[_FieldEntry] = []
    for base_cls, base_module in _base_classes(state, module, cls):
        del base_module
        entries.extend(_class_field_entries(base_cls, field))
    entries.extend(_class_field_entries(cls, field))
    info = _FieldInfo(tuple(entries))
    state.attribute_field_cache[key] = info
    return info


def _is_dataclass(cls: ast.ClassDef) -> bool:
    for decorator in cls.decorator_list:
        if isinstance(decorator, ast.Call):
            decorator = decorator.func
        if isinstance(decorator, ast.Name) and decorator.id == "dataclass":
            return True
        if isinstance(decorator, ast.Attribute) and decorator.attr == "dataclass":
            return True
    return False


def _dataclass_field_names(
    state: ScanState,
    cls: ast.ClassDef,
    module: Module,
    seen: set[int] | None = None,
) -> list[str]:
    key = ("dataclass_fields", id(cls))
    cached = state.attribute_field_cache.get(key)
    if isinstance(cached, list):
        return cached
    if seen is None:
        seen = set()
    if id(cls) in seen:
        return []
    next_seen = seen | {id(cls)}
    names: list[str] = []
    for base_cls, base_module in _base_classes(state, module, cls):
        names.extend(
            _dataclass_field_names(
                state, base_cls, base_module, next_seen
            )
        )
    for stmt in cls.body:
        if not isinstance(stmt, ast.AnnAssign):
            continue
        if isinstance(stmt.target, ast.Name):
            names.append(stmt.target.id)
    state.attribute_field_cache[key] = names
    return names


def _dataclass_argument(
    field_names: list[str], field: str, call: ast.Call | None
) -> ast.AST | None:
    if call is None or field not in field_names:
        return None
    for kw in call.keywords:
        if kw.arg == field:
            return kw.value
    index = field_names.index(field)
    if index >= len(call.args):
        return None
    if any(
        isinstance(arg, ast.Starred)
        for arg in call.args[: index + 1]
    ):
        return None
    return call.args[index]


def _cached_constructor_receivers(
    state: ScanState, cls: ast.ClassDef
) -> list[_Receiver]:
    key = ("class_ctors", id(cls))
    cached = state.call_receiver_cache.get(key)
    return list(cached) if isinstance(cached, list) else []


def _dataclass_field_values(
    state: ScanState,
    receiver: _Receiver,
    scope: Scope,
    attr: str,
) -> list[SourceValue]:
    if not _is_dataclass(receiver.cls):
        return []
    field_names = _dataclass_field_names(
        state, receiver.cls, receiver.module
    )
    if attr not in field_names:
        return []
    ctor_receivers = (
        [receiver]
        if receiver.ctor is not None
        else _cached_constructor_receivers(state, receiver.cls)
    )
    values: list[SourceValue] = []
    for ctor_receiver in ctor_receivers:
        arg = _dataclass_argument(
            field_names, attr, ctor_receiver.ctor
        )
        if arg is None:
            continue
        origin = ctor_receiver.origin_scope or scope
        values.append(SourceValue(arg, origin))
    return values


_ARGUMENT_BINDING_KINDS = frozenset(
    {"assign", "ann", "unpack_assign", "call_arg", "walrus"}
)


def _binding_rhs(
    scope: Scope, name: str
) -> tuple[ast.AST, Scope] | None:
    entries = [
        entry
        for entry in scope.bindings.get(name, [])
        if entry[0] is not None and entry[1] in _ARGUMENT_BINDING_KINDS
    ]
    if len(entries) != 1:
        return None
    rhs, _ = entries[0]
    assert rhs is not None
    return rhs, _entry_scope(scope, entries[0])


def _resolve_aliased(
    expr: ast.AST,
    scope: Scope,
    seen: set[str],
    collector,
) -> object | None:
    result = collector(expr, scope, seen)
    if result is not None:
        return result
    if not isinstance(expr, ast.Name) or expr.id in seen:
        return None
    found = _binding_rhs(scope, expr.id)
    if found is None:
        return None
    rhs, rhs_scope = found
    return _resolve_aliased(
        rhs, rhs_scope, seen | {expr.id}, collector
    )


def _flatten_optional_groups(
    groups: list[list[ast.AST] | None],
) -> list[ast.AST] | None:
    if any(group is None for group in groups):
        return None
    return [
        item
        for group in groups
        if group is not None
        for item in group
    ]


def _sequence_element_items(
    element: ast.AST, scope: Scope, seen: set[str]
) -> list[ast.AST] | None:
    if not isinstance(element, ast.Starred):
        return [element]
    return _sequence_elements(element.value, scope, seen)


def _expand_sequence(
    expr: ast.Tuple | ast.List, scope: Scope, seen: set[str]
) -> list[ast.AST] | None:
    groups = [
        _sequence_element_items(element, scope, seen)
        for element in expr.elts
    ]
    return _flatten_optional_groups(groups)


def _literal_sequence(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> list[ast.AST] | None:
    if isinstance(expr, (ast.Tuple, ast.List)):
        return _expand_sequence(expr, scope, seen)
    return None


def _literal_dict(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> dict[str, ast.AST] | None:
    if isinstance(expr, ast.Dict):
        return _literal_dict_values(expr, scope, seen)
    return None


def _literal_dict_values(
    expr: ast.Dict, scope: Scope, seen: set[str]
) -> dict[str, ast.AST] | None:
    values: dict[str, ast.AST] = {}
    for key, value in zip(expr.keys, expr.values, strict=True):
        if key is None:
            nested = _dict_values(value, scope, seen)
            if nested is None:
                return None
            values.update(nested)
            continue
        if not isinstance(key, ast.Constant) or not isinstance(
            key.value, str
        ):
            return None
        values[key.value] = value
    return values


def _sequence_elements(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> list[ast.AST] | None:
    result = _resolve_aliased(
        expr, scope, seen, _literal_sequence
    )
    return result if isinstance(result, list) else None


def _dict_values(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> dict[str, ast.AST] | None:
    result = _resolve_aliased(expr, scope, seen, _literal_dict)
    return result if isinstance(result, dict) else None


def _single_argument_items(
    arg: ast.AST, scope: Scope
) -> list[ast.AST] | None:
    if not isinstance(arg, ast.Starred):
        return [arg]
    return _sequence_elements(arg.value, scope, set())


def _expanded_positional_args(
    call: ast.Call, scope: Scope
) -> list[ast.AST] | None:
    groups = [
        _single_argument_items(arg, scope) for arg in call.args
    ]
    return _flatten_optional_groups(groups)


def _positional_argument_map(
    fn: ast.AST,
    call: ast.Call,
    skip: int,
    scope: Scope,
) -> tuple[dict[str, ast.AST], bool]:
    expanded = _expanded_positional_args(call, scope)
    if expanded is None:
        return {}, False
    positional = positional_param_names(fn)[skip:]
    return {
        positional[index]: arg
        for index, arg in enumerate(expanded[: len(positional)])
    }, True


def _keyword_items(
    kw: ast.keyword, scope: Scope
) -> list[tuple[str, ast.AST]] | None:
    if kw.arg is not None:
        return [(kw.arg, kw.value)]
    expanded = _dict_values(kw.value, scope, set())
    if expanded is None:
        return None
    return list(expanded.items())


def _keyword_argument_map(
    fn: ast.AST,
    call: ast.Call,
    scope: Scope,
) -> tuple[dict[str, ast.AST], bool]:
    groups = [
        _keyword_items(kw, scope) for kw in call.keywords
    ]
    if any(group is None for group in groups):
        return {}, False
    pairs = [
        pair
        for group in groups
        if group is not None
        for pair in group
    ]
    all_params = set(function_params(fn))
    return {
        key: value for key, value in pairs if key in all_params
    }, True


def _argument_map(
    fn: ast.AST,
    call: ast.Call | None,
    skip: int,
    scope: Scope,
) -> tuple[dict[str, ast.AST], bool]:
    if call is None:
        return {}, True
    positional, pos_complete = _positional_argument_map(
        fn, call, skip, scope
    )
    keyword, kw_complete = _keyword_argument_map(fn, call, scope)
    positional.update(keyword)
    return positional, pos_complete and kw_complete


def _bind_call_argument(
    name: str,
    arg: ast.AST,
    bindings: dict[str, list[tuple[ast.AST | None, str]]],
) -> int:
    entry = (arg, "call_arg")
    bindings.setdefault(name, []).append(entry)
    return id(entry)


def _unknown_marker(name: str) -> ast.AST:
    return ast.Call(
        func=ast.Name(id=f"__ibex_unbound_{name}__", ctx=ast.Load()),
        args=[],
        keywords=[],
    )


def _unbound_parameter_names(fn: ast.AST, skip: int) -> list[str]:
    names = function_params(fn)
    positional = positional_param_names(fn)
    skip_name = (
        positional[0] if skip and positional else None
    )
    return [name for name in names if name != skip_name]


def _bind_entries(
    bindings: dict[str, list[tuple[ast.AST | None, str]]],
    entry_origins: dict[int, Scope],
    items: list[tuple[str, ast.AST]],
    origin: Scope,
) -> None:
    for name, arg in items:
        entry_id = _bind_call_argument(name, arg, bindings)
        entry_origins[entry_id] = origin


def _default_entries(
    fn: ast.AST, mapping: dict[str, ast.AST]
) -> list[tuple[str, ast.AST]]:
    return [
        (name, default)
        for name, default in parameter_defaults(fn).items()
        if name not in mapping
    ]


def _unknown_entries(
    fn: ast.AST, skip: int, bound: set[str]
) -> list[tuple[str, ast.AST]]:
    return [
        (name, _unknown_marker(name))
        for name in _unbound_parameter_names(fn, skip)
        if name not in bound
    ]


def _call_scope(
    target: _CallTarget, caller_scope: Scope, call: ast.Call | None
) -> Scope:
    raw = bindings_map(target.fn)
    bindings = {name: list(entries) for name, entries in raw.items()}
    entry_origins: dict[int, Scope] = {}
    mapping, complete = _argument_map(
        target.fn, call, target.skip, caller_scope
    )
    _bind_entries(
        bindings, entry_origins, list(mapping.items()), caller_scope
    )
    base_scope = Scope(module=target.module, fn=target.fn, bindings=bindings)
    defaults = (
        _default_entries(target.fn, mapping) if complete else []
    )
    _bind_entries(bindings, entry_origins, defaults, base_scope)
    bound = set(mapping)
    bound.update(name for name, _ in defaults)
    unbound = _unknown_entries(target.fn, target.skip, bound)
    _bind_entries(bindings, entry_origins, unbound, base_scope)
    return Scope(
        module=target.module,
        fn=target.fn,
        bindings=bindings,
        entry_origins=entry_origins,
    )


def _unknown_parameter_scope(fn: ast.AST, module: Module) -> Scope:
    raw = bindings_map(fn)
    bindings = {name: list(entries) for name, entries in raw.items()}
    entry_origins: dict[int, Scope] = {}
    base_scope = Scope(module=module, fn=fn, bindings=bindings)
    entries = _unknown_entries(fn, 1, set())
    _bind_entries(bindings, entry_origins, entries, base_scope)
    return Scope(
        module=module,
        fn=fn,
        bindings=bindings,
        entry_origins=entry_origins,
    )


def _entry_value(
    receiver: _Receiver,
    entry: _FieldEntry,
    caller_scope: Scope,
) -> SourceValue:
    if entry.fn is None:
        return SourceValue(entry.expr, _module_scope(receiver.module))
    fn_name = getattr(entry.fn, "name", None)
    if fn_name == "__init__":
        if receiver.ctor is not None:
            target = _CallTarget(entry.fn, receiver.module, 1)
            origin = receiver.origin_scope or caller_scope
            return SourceValue(
                entry.expr, _call_scope(target, origin, receiver.ctor)
            )
        plain_scope = Scope(
            module=receiver.module,
            fn=entry.fn,
            bindings=bindings_map(entry.fn),
        )
        return SourceValue(entry.expr, plain_scope)
    return SourceValue(
        entry.expr,
        _unknown_parameter_scope(entry.fn, receiver.module),
    )


def _receiver_field_values(
    state: ScanState,
    receiver: _Receiver,
    scope: Scope,
    attr: str,
) -> tuple[list[SourceValue], bool, bool]:
    info = _field_info(state, receiver.cls, receiver.module, attr)
    if info.entries:
        values = [
            _entry_value(receiver, entry, scope) for entry in info.entries
        ]
        return values, False, False
    if _class_has_member(
        state, receiver.cls, receiver.module, attr
    ):
        return [], True, False
    dc_values = _dataclass_field_values(
        state, receiver, scope, attr
    )
    if dc_values:
        return dc_values, False, False
    return [], False, True


def _classify_resolution(
    values: list[SourceValue], declared_safe: bool, unknown: bool
) -> AttributeResolution:
    if values:
        return AttributeResolution("values", tuple(values))
    if unknown:
        return AttributeResolution("unknown")
    if declared_safe:
        return AttributeResolution("safe")
    return AttributeResolution("external")


def _resolution_from_receivers(
    state: ScanState,
    scope: Scope,
    attr: str,
    receivers: list[_Receiver],
) -> AttributeResolution:
    values: list[SourceValue] = []
    declared_safe = False
    unknown = False
    for receiver in receivers:
        rec_values, rec_safe, rec_unknown = _receiver_field_values(
            state, receiver, scope, attr
        )
        values.extend(rec_values)
        declared_safe = declared_safe or rec_safe
        unknown = unknown or rec_unknown
    return _classify_resolution(values, declared_safe, unknown)


def _merge_direct_writes(
    direct: tuple[SourceValue, ...],
    resolution: AttributeResolution,
) -> AttributeResolution:
    if not direct:
        return resolution
    if resolution.status == "values":
        return AttributeResolution(
            "values", (*direct, *resolution.values)
        )
    if resolution.status == "safe":
        return AttributeResolution("values", direct)
    return AttributeResolution(
        "unknown", (*direct, *resolution.values)
    )


def _safe_annotation_resolution(
    state: ScanState,
    scope: Scope,
    expr: ast.Attribute,
) -> AttributeResolution | None:
    if not isinstance(expr.value, ast.Name):
        return None
    receiver = _annotation_receiver(state, scope, expr.value.id)
    if receiver is None:
        return None
    resolution = _resolution_from_receivers(
        state, scope, expr.attr, [receiver]
    )
    if resolution.status in {"safe", "values"}:
        return resolution
    return None


def resolve_attribute(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> AttributeResolution:
    """Resolve local attribute writes, constructor fields and class fields."""
    direct = _scope_attribute_writes(scope, expr.attr, expr.value)
    receivers = _resolve_receivers(state, scope, expr.value)
    if receivers:
        resolution = _resolution_from_receivers(
            state, scope, expr.attr, receivers
        )
    elif direct:
        resolution = (
            _safe_annotation_resolution(state, scope, expr)
            or AttributeResolution("external")
        )
    else:
        resolution = AttributeResolution("external")
    return _merge_direct_writes(direct, resolution)
