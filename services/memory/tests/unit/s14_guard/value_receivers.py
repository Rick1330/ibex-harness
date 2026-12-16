"""Receiver and class-hierarchy resolution for value sources."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from .ast_utils import (
    bindings_map,
    function_params,
    positional_param_names,
)
from .models import Module, ScanState, Scope
from .mutation_bindings import _entry_scope
from .resolver import builtin_available, callee_symbol

_RECEIVER_BINDING_KINDS = frozenset(
    {
        "assign",
        "ann",
        "unpack_assign",
        "unpack_ref",
        "call_arg",
        "walrus",
    }
)


@dataclass(frozen=True)
class SourceValue:
    """One expression and the scope in which it must be evaluated."""

    expr: ast.AST
    scope: Scope


@dataclass(frozen=True)
class AttributeResolution:
    """Resolution result for an attribute expression."""

    status: str
    values: tuple[SourceValue, ...] = ()


@dataclass(frozen=True)
class ReturnSource:
    """A callable return expression plus a cycle-guard identity."""

    value: SourceValue
    key: str


@dataclass(frozen=True)
class _Receiver:
    cls: ast.ClassDef
    module: Module
    ctor: ast.Call | None
    is_class_ref: bool
    origin_scope: Scope | None = None


@dataclass(frozen=True)
class _FieldEntry:
    expr: ast.AST
    fn: ast.AST | None
    module: Module | None = None


@dataclass(frozen=True)
class _FieldInfo:
    entries: tuple[_FieldEntry, ...]


@dataclass(frozen=True)
class _CallTarget:
    fn: ast.AST
    module: Module
    skip: int
    class_name: str | None = None
    class_param: str | None = None


def _record_nested_functions(
    node: ast.AST,
    cls: ast.ClassDef,
    mapping: dict[int, ast.ClassDef],
) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            continue
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mapping.setdefault(id(child), cls)
        _record_nested_functions(child, cls, mapping)


def _record_class_methods(
    mapping: dict[int, ast.ClassDef], cls: ast.ClassDef
) -> None:
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mapping[id(item)] = cls
            _record_nested_functions(item, cls, mapping)


def _module_method_classes(
    state: ScanState, module: Module
) -> dict[int, ast.ClassDef]:
    key = ("method_classes", id(module.tree))
    cached = state.enclosing_class_cache.get(key)
    if isinstance(cached, dict):
        return cached
    mapping: dict[int, ast.ClassDef] = {}
    for node in ast.walk(module.tree):
        if isinstance(node, ast.ClassDef):
            _record_class_methods(mapping, node)
    state.enclosing_class_cache[key] = mapping
    return mapping


def _enclosing_class(
    state: ScanState, module: Module, fn: ast.AST | None
) -> ast.ClassDef | None:
    if fn is None:
        return None
    key = (module.relative, id(fn))
    cached = state.enclosing_class_cache.get(key)
    if isinstance(cached, ast.ClassDef) or key in state.enclosing_class_cache:
        return cached if isinstance(cached, ast.ClassDef) else None
    found = _module_method_classes(state, module).get(id(fn))
    if found is None:
        for candidate in state.by_relative.values():
            found = _module_method_classes(state, candidate).get(id(fn))
            if found is not None:
                break
    state.enclosing_class_cache[key] = found
    return found


def _class_node_and_module(
    state: ScanState, symbol_value: object
) -> tuple[ast.ClassDef, Module] | None:
    if symbol_value is None:
        return None
    if getattr(symbol_value, "kind", None) != "class":
        return None
    cls = getattr(symbol_value, "node", None)
    if not isinstance(cls, ast.ClassDef):
        return None
    module = state.by_relative.get(getattr(symbol_value, "module", ""))
    if module is None:
        return None
    return cls, module


def _module_scope(module: Module) -> Scope:
    return Scope(module=module, fn=None, bindings={})


def _direct_base_classes(
    state: ScanState, module: Module, cls: ast.ClassDef
) -> list[tuple[ast.ClassDef, Module]]:
    scope = _module_scope(module)
    pairs: list[tuple[ast.ClassDef, Module]] = []
    for base_expr in cls.bases:
        if isinstance(base_expr, ast.Name) and base_expr.id == "object":
            continue
        found = _class_node_and_module(
            state, callee_symbol(state, scope, base_expr)
        )
        if found is not None:
            pairs.append(found)
    return pairs


def _base_classes(
    state: ScanState,
    module: Module,
    cls: ast.ClassDef,
    seen: set[int] | None = None,
) -> list[tuple[ast.ClassDef, Module]]:
    if seen is None:
        seen = set()
    if id(cls) in seen:
        return []
    seen.add(id(cls))
    pairs: list[tuple[ast.ClassDef, Module]] = []
    scope = _module_scope(module)
    for base_expr in cls.bases:
        if isinstance(base_expr, ast.Name) and base_expr.id == "object":
            continue
        found = _class_node_and_module(
            state, callee_symbol(state, scope, base_expr)
        )
        if found is None:
            continue
        base_cls, base_module = found
        if id(base_cls) in seen:
            continue
        pairs.append((base_cls, base_module))
        pairs.extend(
            _base_classes(state, base_module, base_cls, seen)
        )
    return pairs


def _class_methods_in(
    cls: ast.ClassDef, name: str
) -> list[ast.AST]:
    return [
        stmt
        for stmt in cls.body
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
        and stmt.name == name
    ]


def _class_methods_with_bases(
    state: ScanState,
    cls: ast.ClassDef,
    module: Module,
    name: str,
) -> list[tuple[ast.AST, Module]]:
    methods: list[tuple[ast.AST, Module]] = []
    for base_cls, base_module in _base_classes(state, module, cls):
        for method in _class_methods_in(base_cls, name):
            methods.append((method, base_module))
    for method in _class_methods_in(cls, name):
        methods.append((method, module))
    return methods


def _class_has_member(
    state: ScanState,
    cls: ast.ClassDef,
    module: Module,
    name: str,
) -> bool:
    return bool(_class_methods_with_bases(state, cls, module, name))


def _local_class_receiver(
    scope: Scope,
    name: str,
    ctor: ast.Call | None,
    is_class_ref: bool,
) -> _Receiver | None:
    classes = scope.module.classes.get(name, [])
    if len(classes) != 1:
        return None
    return _Receiver(classes[0], scope.module, ctor, is_class_ref)


def _call_symbol_receiver(
    state: ScanState, scope: Scope, call: ast.Call
) -> _Receiver | None:
    if not isinstance(call.func, (ast.Name, ast.Attribute)):
        return None
    found = _class_node_and_module(
        state, callee_symbol(state, scope, call.func)
    )
    if found is None:
        return None
    cls, module = found
    return _Receiver(cls, module, call, False)


def _class_receiver_from_call(
    state: ScanState, scope: Scope, call: ast.Call
) -> _Receiver | None:
    receiver = _call_symbol_receiver(state, scope, call)
    if receiver is not None:
        return receiver
    if isinstance(call.func, ast.Name):
        return _local_class_receiver(scope, call.func.id, call, False)
    return None


def _class_receiver_from_name_ref(
    state: ScanState, scope: Scope, name: str
) -> _Receiver | None:
    func = ast.Name(id=name, ctx=ast.Load())
    found = _class_node_and_module(state, callee_symbol(state, scope, func))
    if found is not None:
        cls, module = found
        return _Receiver(cls, module, None, True)
    return _local_class_receiver(scope, name, None, True)


def _binding_receivers(
    state: ScanState,
    scope: Scope,
    expr: ast.Name,
    seen: set[str],
) -> list[_Receiver]:
    if expr.id in seen:
        return []
    next_seen = seen | {expr.id}
    result: list[_Receiver] = []
    for entry in scope.bindings.get(expr.id, []):
        rhs, kind = entry
        if rhs is None or kind not in _RECEIVER_BINDING_KINDS:
            continue
        entry_scope = _entry_scope(scope, entry)
        result.extend(
            _rhs_receivers(state, entry_scope, rhs, next_seen)
        )
    return result


def _rhs_receivers(
    state: ScanState,
    scope: Scope,
    rhs: ast.AST,
    seen: set[str],
) -> list[_Receiver]:
    if isinstance(rhs, ast.Await):
        rhs = rhs.value
    if isinstance(rhs, ast.Call):
        receiver = _class_receiver_from_call(state, scope, rhs)
        return [receiver] if receiver is not None else []
    if isinstance(rhs, ast.Name):
        return _binding_receivers(state, scope, rhs, seen)
    return []


def _decorator_name(decorator: ast.AST) -> str | None:
    if isinstance(decorator, ast.Call):
        decorator = decorator.func
    if isinstance(decorator, ast.Name):
        return decorator.id
    if isinstance(decorator, ast.Attribute):
        return decorator.attr
    return None


def _is_static_method(fn: ast.AST) -> bool:
    return any(
        _decorator_name(decorator) == "staticmethod"
        for decorator in getattr(fn, "decorator_list", [])
    )


def _is_direct_class_method(
    enclosing: ast.ClassDef, fn: ast.AST | None
) -> bool:
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    return any(stmt is fn for stmt in enclosing.body)


def _parameter_is_rebound(
    state: ScanState, fn: ast.AST, name: str
) -> bool:
    key = ("rebound_parameter", id(fn), name)
    cached = state.enclosing_class_cache.get(key)
    if isinstance(cached, bool):
        return cached
    result = bool(bindings_map(fn).get(name))
    state.enclosing_class_cache[key] = result
    return result


def _bound_method_parameter(fn: ast.AST, name: str) -> bool:
    if _is_static_method(fn):
        return False
    params = positional_param_names(fn)
    if not params:
        return False
    return params[0] == name


def _direct_method_receiver(
    state: ScanState,
    enclosing: ast.ClassDef,
    scope: Scope,
    name: str,
) -> bool:
    if scope.fn is None:
        return False
    if not _is_direct_class_method(enclosing, scope.fn):
        return False
    if not _bound_method_parameter(scope.fn, name):
        return False
    return not _parameter_is_rebound(state, scope.fn, name)


def _outer_method_receiver(
    state: ScanState,
    enclosing: ast.ClassDef,
    scope: Scope,
    name: str,
) -> bool:
    if scope.fn is None:
        return False
    if name in function_params(scope.fn):
        return False
    origin = scope.origins.get(name)
    if origin is None:
        return False
    if origin.fn is None or origin.fn is scope.fn:
        return False
    if not _is_direct_class_method(enclosing, origin.fn):
        return False
    if not _bound_method_parameter(origin.fn, name):
        return False
    return not _parameter_is_rebound(state, origin.fn, name)


def _self_receiver(
    state: ScanState, scope: Scope, name: str
) -> _Receiver | None:
    enclosing = _enclosing_class(state, scope.module, scope.fn)
    if enclosing is None or scope.fn is None:
        return None
    if _direct_method_receiver(state, enclosing, scope, name):
        return _Receiver(enclosing, scope.module, None, False)
    if _outer_method_receiver(state, enclosing, scope, name):
        return _Receiver(enclosing, scope.module, None, False)
    return None


def _parameter_annotation(
    scope: Scope, name: str
) -> ast.AST | None:
    fn = scope.fn
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    args = fn.args
    all_args = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    for arg in all_args:
        if arg.arg == name:
            return arg.annotation
    return None


def _annotation_receiver(
    state: ScanState, scope: Scope, name: str
) -> _Receiver | None:
    if scope.fn is None or name not in function_params(scope.fn):
        return None
    annotation = _parameter_annotation(scope, name)
    if annotation is None:
        return None
    found = _class_node_and_module(
        state, callee_symbol(state, scope, annotation)
    )
    if found is None:
        return None
    cls, module = found
    return _Receiver(cls, module, None, False)


def parameter_receiver_is_unknown(
    state: ScanState, scope: Scope, name: str
) -> bool:
    if scope.fn is None:
        return False
    key = ("unknown_param", id(scope.fn), name)
    return bool(state.call_receiver_cache.get(key))


def _cached_parameter_receivers(
    state: ScanState, scope: Scope, name: str
) -> list[_Receiver]:
    if scope.fn is None or name not in function_params(scope.fn):
        return []
    cached = state.call_receiver_cache.get((id(scope.fn), name))
    return list(cached) if isinstance(cached, list) else []


def _named_receivers(
    state: ScanState, scope: Scope, expr: ast.Name
) -> list[_Receiver]:
    receiver = _self_receiver(state, scope, expr.id)
    if receiver is not None:
        return [receiver]
    found = _cached_parameter_receivers(state, scope, expr.id)
    found.extend(_binding_receivers(state, scope, expr, set()))
    if found:
        return found
    ref = _class_receiver_from_name_ref(state, scope, expr.id)
    return [ref] if ref is not None else []


def _is_super_call(expr: ast.AST) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    if not isinstance(expr.func, ast.Name):
        return False
    return expr.func.id == "super"


def _super_receivers(
    state: ScanState, scope: Scope
) -> list[_Receiver]:
    if not builtin_available(scope, "super"):
        return []
    enclosing = _enclosing_class(state, scope.module, scope.fn)
    if enclosing is None:
        return []
    return [
        _Receiver(base_cls, base_module, None, False)
        for base_cls, base_module in _base_classes(
            state, scope.module, enclosing
        )
    ]


def _resolve_receivers(
    state: ScanState, scope: Scope, expr: ast.AST
) -> list[_Receiver]:
    if isinstance(expr, ast.Await):
        return _resolve_receivers(state, scope, expr.value)
    if _is_super_call(expr):
        return _super_receivers(state, scope)
    if isinstance(expr, ast.Call):
        receiver = _class_receiver_from_call(state, scope, expr)
        return [receiver] if receiver is not None else []
    if isinstance(expr, ast.Name):
        return _named_receivers(state, scope, expr)
    return []
