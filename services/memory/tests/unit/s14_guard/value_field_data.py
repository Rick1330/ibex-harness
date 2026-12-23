"""Field collection and dataclass resolution for value sources."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from .ast_utils import (
    bindings_map,
    iter_scope_nodes,
    positional_param_names,
)
from .models import Module, ScanState, Scope
from .value_arguments import _call_scope, _unknown_parameter_scope
from .value_receivers import (
    SourceValue,
    _base_classes,
    _CallTarget,
    _direct_base_classes,
    _FieldEntry,
    _FieldInfo,
    _module_scope,
    _Receiver,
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


def _self_assignments(
    fn: ast.AST, field: str, module: Module
) -> list[_FieldEntry]:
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
                entries.append(_FieldEntry(value, fn, module))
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
    stmt: ast.AST, field: str, module: Module
) -> list[_FieldEntry]:
    value = _field_value(stmt, field)
    return [] if value is None else [_FieldEntry(value, None, module)]


def _class_body_entries(
    cls: ast.ClassDef, field: str, module: Module
) -> list[_FieldEntry]:
    entries: list[_FieldEntry] = []
    for stmt in cls.body:
        entries.extend(_field_statement_entries(stmt, field, module))
    return entries


def _method_field_entries(
    cls: ast.ClassDef, field: str, module: Module
) -> list[_FieldEntry]:
    entries: list[_FieldEntry] = []
    for stmt in cls.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            entries.extend(_self_assignments(stmt, field, module))
    return entries


def _class_field_entries(
    cls: ast.ClassDef, field: str, module: Module
) -> list[_FieldEntry]:
    entries = _class_body_entries(cls, field, module)
    entries.extend(_method_field_entries(cls, field, module))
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
        entries.extend(
            _class_field_entries(base_cls, field, base_module)
        )
    entries.extend(_class_field_entries(cls, field, module))
    info = _FieldInfo(tuple(entries))
    state.attribute_field_cache[key] = info
    return info


def _entry_value(
    state: ScanState,
    receiver: _Receiver,
    entry: _FieldEntry,
    caller_scope: Scope,
) -> SourceValue:
    module = entry.module or receiver.module
    if entry.fn is None:
        return SourceValue(entry.expr, _module_scope(module))
    fn_name = getattr(entry.fn, "name", None)
    if fn_name == "__init__":
        return _init_entry_value(state, receiver, entry, caller_scope)
    return SourceValue(
        entry.expr,
        _unknown_parameter_scope(entry.fn, module),
    )


def _direct_init(
    cls: ast.ClassDef,
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    found: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    for stmt in cls.body:
        if (
            isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
            and stmt.name == "__init__"
        ):
            found = stmt
    return found


def _effective_init_method(
    state: ScanState, cls: ast.ClassDef, module: Module
) -> tuple[ast.AST, Module] | None:
    direct = _direct_init(cls)
    if direct is not None:
        return direct, module
    for base_cls, base_module in _base_classes(state, module, cls):
        direct = _direct_init(base_cls)
        if direct is not None:
            return direct, base_module
    return None


def _super_init_calls(fn: ast.AST) -> list[ast.Call]:
    calls: list[ast.Call] = []
    for node in iter_scope_nodes(fn):
        if not isinstance(node, ast.Call):
            continue
        if not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "__init__":
            continue
        receiver = node.func.value
        if not isinstance(receiver, ast.Call):
            continue
        if not isinstance(receiver.func, ast.Name):
            continue
        if receiver.func.id == "super":
            calls.append(node)
    return calls


def _init_owner(
    state: ScanState,
    receiver: _Receiver,
    fn: ast.AST,
) -> tuple[ast.ClassDef, Module] | None:
    if _direct_init(receiver.cls) is fn:
        return receiver.cls, receiver.module
    for base_cls, base_module in _base_classes(
        state, receiver.module, receiver.cls
    ):
        if _direct_init(base_cls) is fn:
            return base_cls, base_module
    return None


def _next_base_init(
    state: ScanState,
    owner_cls: ast.ClassDef,
    owner_module: Module,
) -> tuple[ast.AST, Module] | None:
    for base_cls, base_module in _direct_base_classes(
        state, owner_module, owner_cls
    ):
        effective = _effective_init_method(
            state, base_cls, base_module
        )
        if effective is not None:
            return effective
    return None


def _forwarded_init_scope(
    state: ScanState,
    receiver: _Receiver,
    entry: _FieldEntry,
    caller_scope: Scope,
) -> Scope | None:
    assert entry.fn is not None
    effective = _effective_init_method(
        state, receiver.cls, receiver.module
    )
    if effective is None:
        return None
    current_fn, current_module = effective
    origin = receiver.origin_scope or caller_scope
    current_scope = _call_scope(
        _CallTarget(current_fn, current_module, 1),
        origin,
        receiver.ctor,
    )
    for _ in range(8):
        if current_fn is entry.fn:
            return current_scope
        calls = _super_init_calls(current_fn)
        if len(calls) != 1:
            return None
        owner = _init_owner(state, receiver, current_fn)
        if owner is None:
            return None
        next_init = _next_base_init(state, owner[0], owner[1])
        if next_init is None:
            return None
        next_fn, next_module = next_init
        current_scope = _call_scope(
            _CallTarget(next_fn, next_module, 1),
            current_scope,
            calls[0],
        )
        current_fn, current_module = next_fn, next_module
    return None


def _init_entry_value(
    state: ScanState,
    receiver: _Receiver,
    entry: _FieldEntry,
    caller_scope: Scope,
) -> SourceValue:
    assert entry.fn is not None
    module = entry.module or receiver.module
    if receiver.ctor is None:
        plain_scope = Scope(
            module=module,
            fn=entry.fn,
            bindings=bindings_map(entry.fn),
        )
        return SourceValue(entry.expr, plain_scope)
    effective = _effective_init_method(
        state, receiver.cls, receiver.module
    )
    if effective is not None and effective[0] is entry.fn:
        target = _CallTarget(entry.fn, module, 1)
        origin = receiver.origin_scope or caller_scope
        return SourceValue(
            entry.expr, _call_scope(target, origin, receiver.ctor)
        )
    forwarded = _forwarded_init_scope(
        state, receiver, entry, caller_scope
    )
    scope = (
        forwarded
        if forwarded is not None
        else _unknown_parameter_scope(entry.fn, module)
    )
    return SourceValue(entry.expr, scope)


def _is_dataclass(cls: ast.ClassDef) -> bool:
    for decorator in cls.decorator_list:
        node = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(node, ast.Name) and node.id == "dataclass":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "dataclass":
            return True
    return False


def _annotation_reference(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.split("[", 1)[0].strip().split(".")[-1]
    return None


def _is_classvar_annotation(node: ast.AST | None) -> bool:
    return _annotation_reference(node) == "ClassVar"


def _call_reference(node: ast.AST) -> str | None:
    return _annotation_reference(node)


def _field_init_disabled(value: ast.AST | None) -> bool:
    if not isinstance(value, ast.Call):
        return False
    if _call_reference(value.func) not in {"field", "Field"}:
        return False
    return any(
        kw.arg == "init"
        and isinstance(kw.value, ast.Constant)
        and kw.value.value is False
        for kw in value.keywords
    )


def _dataclass_decorator_call(cls: ast.ClassDef) -> ast.Call | None:
    for decorator in cls.decorator_list:
        if isinstance(decorator, ast.Call):
            node = decorator.func
            if isinstance(node, ast.Name) and node.id == "dataclass":
                return decorator
            if isinstance(node, ast.Attribute) and node.attr == "dataclass":
                return decorator
    return None


def _constant_keyword_value(kw: ast.keyword) -> object | None:
    if not isinstance(kw.value, ast.Constant):
        return None
    return kw.value.value


def _unsupported_decorator_keyword(kw: ast.keyword) -> bool:
    if kw.arg == "init":
        return _constant_keyword_value(kw) is False
    if kw.arg == "kw_only":
        return _constant_keyword_value(kw) is True
    return False


def _dataclass_decorator_supported(cls: ast.ClassDef) -> bool:
    decorator = _dataclass_decorator_call(cls)
    if decorator is None:
        return True
    return not any(
        _unsupported_decorator_keyword(kw)
        for kw in decorator.keywords
    )


def _dataclass_layout_supported(cls: ast.ClassDef) -> bool:
    if not _dataclass_decorator_supported(cls):
        return False
    return all(
        _annotation_reference(stmt.annotation) != "KW_ONLY"
        for stmt in cls.body
        if isinstance(stmt, ast.AnnAssign)
    )


def _is_own_dataclass_field(stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.AnnAssign):
        return False
    if not isinstance(stmt.target, ast.Name):
        return False
    annotation = _annotation_reference(stmt.annotation)
    if annotation in {"ClassVar", "KW_ONLY"}:
        return False
    return not _field_init_disabled(stmt.value)


def _own_dataclass_field_names(cls: ast.ClassDef) -> list[str]:
    return [
        stmt.target.id
        for stmt in cls.body
        if _is_own_dataclass_field(stmt)
        and isinstance(stmt.target, ast.Name)
    ]


def _dataclass_fields_meta(
    state: ScanState,
    cls: ast.ClassDef,
    module: Module,
    seen: set[int] | None = None,
) -> tuple[list[str], bool]:
    key = ("dataclass_fields_meta", id(cls))
    cached = state.attribute_field_cache.get(key)
    if isinstance(cached, tuple):
        return cached  # type: ignore[return-value]
    if seen is None:
        seen = set()
    if id(cls) in seen:
        return [], True
    next_seen = seen | {id(cls)}
    supported = _dataclass_layout_supported(cls)
    fields: dict[str, None] = {}
    for base_cls, base_module in reversed(
        _direct_base_classes(state, module, cls)
    ):
        base_names, base_supported = _dataclass_fields_meta(
            state, base_cls, base_module, next_seen
        )
        supported = supported and base_supported
        for name in base_names:
            fields[name] = None
    for name in _own_dataclass_field_names(cls):
        fields[name] = None
    result = (list(fields), supported)
    state.attribute_field_cache[key] = result
    return result


def _dataclass_field_names(
    state: ScanState,
    cls: ast.ClassDef,
    module: Module,
    seen: set[int] | None = None,
) -> list[str]:
    return _dataclass_fields_meta(state, cls, module, seen)[0]


def _keyword_binding(
    field: str, call: ast.Call
) -> tuple[str, ast.AST | None] | None:
    for kw in call.keywords:
        if kw.arg == field:
            return "present", kw.value
    return None


def _positional_binding(
    index: int, call: ast.Call
) -> tuple[str, ast.AST | None]:
    if index < len(call.args):
        if any(
            isinstance(arg, ast.Starred)
            for arg in call.args[: index + 1]
        ):
            return "unresolved", None
        return "present", call.args[index]
    starred = any(isinstance(arg, ast.Starred) for arg in call.args)
    dynamic = any(kw.arg is None for kw in call.keywords)
    if starred or dynamic:
        return "unresolved", None
    return "missing", None


def _dataclass_argument_status(
    field_names: list[str], field: str, call: ast.Call | None
) -> tuple[str, ast.AST | None]:
    if call is None or field not in field_names:
        return "missing", None
    keyword = _keyword_binding(field, call)
    if keyword is not None:
        return keyword
    return _positional_binding(field_names.index(field), call)


def _cached_constructor_receivers(
    state: ScanState, cls: ast.ClassDef
) -> list[_Receiver]:
    key = ("class_ctors", id(cls))
    cached = state.call_receiver_cache.get(key)
    return list(cached) if isinstance(cached, list) else []


@dataclass(frozen=True)
class _DataclassRequest:
    state: ScanState
    receiver: _Receiver
    scope: Scope
    attr: str
    defaults: tuple[_FieldEntry, ...]


def _dataclass_default_values(
    state: ScanState,
    receiver: _Receiver,
    entries: tuple[_FieldEntry, ...],
    scope: Scope,
) -> list[SourceValue]:
    return [
        _entry_value(state, receiver, entry, scope) for entry in entries
    ]


def _ctor_receivers(request: _DataclassRequest) -> list[_Receiver]:
    receiver = request.receiver
    if receiver.ctor is not None:
        return [receiver]
    return _cached_constructor_receivers(
        request.state, receiver.cls
    )


def _ctor_field_values(
    request: _DataclassRequest,
    field_names: list[str],
    ctor_receiver: _Receiver,
) -> tuple[list[SourceValue], bool]:
    status, arg = _dataclass_argument_status(
        field_names, request.attr, ctor_receiver.ctor
    )
    if status == "present" and arg is not None:
        origin = ctor_receiver.origin_scope or request.scope
        return [SourceValue(arg, origin)], False
    if status == "unresolved":
        return [], True
    values = _dataclass_default_values(
        request.state,
        ctor_receiver,
        request.defaults,
        request.scope,
    )
    return values, not values


def _dataclass_resolution(
    request: _DataclassRequest,
) -> tuple[list[SourceValue], bool, bool] | None:
    receiver = request.receiver
    if not _is_dataclass(receiver.cls):
        return None
    field_names, supported = _dataclass_fields_meta(
        request.state, receiver.cls, receiver.module
    )
    if request.attr not in field_names:
        return None
    if not supported:
        return [], False, True
    ctor_receivers = _ctor_receivers(request)
    if not ctor_receivers:
        values = _dataclass_default_values(
            request.state,
            receiver,
            request.defaults,
            request.scope,
        )
        return values, False, not values
    values: list[SourceValue] = []
    unknown = False
    for ctor_receiver in ctor_receivers:
        found, unresolved = _ctor_field_values(
            request, field_names, ctor_receiver
        )
        values.extend(found)
        unknown = unknown or unresolved
    return values, False, unknown
