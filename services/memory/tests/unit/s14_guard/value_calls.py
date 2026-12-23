"""Callable return and call-site receiver resolution."""

from __future__ import annotations

import ast
import copy
from dataclasses import replace

from .ast_utils import (
    function_params,
    is_immutable_literal,
    iter_scope_nodes,
    positional_param_names,
)
from .models import ScanState, Scope
from .resolver import callee_symbol
from .value_fields import (
    _argument_map,
    _call_scope,
    _unbound_parameter_names,
)
from .value_receivers import (
    ReturnSource,
    SourceValue,
    _CallTarget,
    _class_methods_with_bases,
    _class_receiver_from_call,
    _Receiver,
    _resolve_receivers,
    parameter_receiver_is_unknown,
)


class _Substituter(ast.NodeTransformer):
    def __init__(self, replacements: dict[str, ast.AST]) -> None:
        self.replacements = replacements

    def visit_Name(self, node: ast.Name) -> ast.AST:
        if isinstance(node.ctx, ast.Load) and node.id in self.replacements:
            return copy.deepcopy(self.replacements[node.id])
        return node


def _contains_replaced_name(
    expr: ast.AST, replacements: dict[str, ast.AST]
) -> bool:
    if not replacements:
        return False
    return any(
        isinstance(node, ast.Name) and node.id in replacements
        for node in ast.walk(expr)
    )


def _substitute(
    expr: ast.AST, replacements: dict[str, ast.AST]
) -> tuple[ast.AST, bool]:
    if not _contains_replaced_name(expr, replacements):
        return expr, False
    cloned = copy.deepcopy(expr)
    return _Substituter(replacements).visit(cloned), True


def _return_expressions(fn: ast.AST) -> list[ast.AST]:
    return [
        node.value
        for node in iter_scope_nodes(fn)
        if isinstance(node, ast.Return) and node.value is not None
    ]


def _return_class_replacements(
    target: _CallTarget,
) -> dict[str, ast.AST]:
    if target.class_name is None or target.class_param is None:
        return {}
    return {
        target.class_param: ast.Name(
            id=target.class_name, ctx=ast.Load()
        )
    }


def _return_sources(
    target: _CallTarget,
    caller_scope: Scope,
    call: ast.Call,
) -> list[ReturnSource]:
    scope = _call_scope(target, caller_scope, call)
    replacements = _return_class_replacements(target)
    key = (
        f"fn:{target.module.relative}:{getattr(target.fn, 'name', '<fn>')}:"
        f"{getattr(target.fn, 'lineno', 0)}"
    )
    values: list[ReturnSource] = []
    for expr in _return_expressions(target.fn):
        replaced, _ = _substitute(expr, replacements)
        values.append(ReturnSource(SourceValue(replaced, scope), key))
    return values


def _method_kind(fn: ast.AST) -> str:
    for decorator in getattr(fn, "decorator_list", []):
        if isinstance(decorator, ast.Name):
            name = decorator.id
        elif isinstance(decorator, ast.Attribute):
            name = decorator.attr
        else:
            continue
        if name in {"staticmethod", "classmethod"}:
            return name
    return "instance"


def _method_skip(kind: str, is_class_ref: bool) -> int:
    if kind == "classmethod":
        return 1
    if kind == "staticmethod":
        return 0
    return 0 if is_class_ref else 1


def _classmethod_param(fn: ast.AST, kind: str) -> str | None:
    if kind != "classmethod":
        return None
    params = positional_param_names(fn)
    return params[0] if params else None


def _method_targets_for_receiver(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    receiver: _Receiver,
) -> list[_CallTarget]:
    del scope
    method_name = call.func.attr  # type: ignore[union-attr]
    targets: list[_CallTarget] = []
    methods = _class_methods_with_bases(
        state, receiver.cls, receiver.module, method_name
    )
    for method, method_module in methods:
        kind = _method_kind(method)
        skip = _method_skip(kind, receiver.is_class_ref)
        class_name = (
            receiver.cls.name if kind == "classmethod" else None
        )
        targets.append(
            _CallTarget(
                method,
                method_module,
                skip,
                class_name=class_name,
                class_param=_classmethod_param(method, kind),
            )
        )
    return targets


def _receiver_method_sources(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    receiver: _Receiver,
) -> tuple[list[ReturnSource], bool]:
    targets = _method_targets_for_receiver(
        state, scope, call, receiver
    )
    values: list[ReturnSource] = []
    for target in targets:
        values.extend(_return_sources(target, scope, call))
    return values, bool(targets)


def _function_target(
    state: ScanState, callee: object
) -> _CallTarget | None:
    if callee is None or getattr(callee, "kind", None) != "function":
        return None
    node = getattr(callee, "node", None)
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    module = state.by_relative.get(getattr(callee, "module", ""))
    if module is None:
        return None
    return _CallTarget(node, module, 0)


def _symbol_return_sources(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    callee: object,
) -> tuple[list[ReturnSource], bool]:
    if callee is None or getattr(callee, "kind", None) != "function":
        return [], False
    target = _function_target(state, callee)
    if target is None:
        return [], True
    return _return_sources(target, scope, call), True


def _name_return_sources(
    state: ScanState, scope: Scope, call: ast.Call
) -> tuple[list[ReturnSource], bool]:
    return _symbol_return_sources(
        state, scope, call, callee_symbol(state, scope, call.func)
    )


def _method_return_sources(
    state: ScanState, scope: Scope, call: ast.Call
) -> tuple[list[ReturnSource], bool]:
    receivers = _resolve_receivers(state, scope, call.func.value)  # type: ignore[union-attr]
    if not receivers:
        return [], False
    values: list[ReturnSource] = []
    found = False
    for receiver in receivers:
        rec_values, rec_found = _receiver_method_sources(
            state, scope, call, receiver
        )
        values.extend(rec_values)
        found = found or rec_found
    return values, found


def resolve_callable_returns(
    state: ScanState, scope: Scope, call: ast.Call
) -> tuple[list[ReturnSource], bool]:
    """Resolve return expressions for a local function or class method call."""
    if isinstance(call.func, ast.Name):
        return _name_return_sources(state, scope, call)
    if isinstance(call.func, ast.Attribute):
        values, found = _method_return_sources(state, scope, call)
        if found:
            return values, found
        return _symbol_return_sources(
            state, scope, call, callee_symbol(state, scope, call.func)
        )
    return [], False


def _call_targets(
    state: ScanState, scope: Scope, call: ast.Call
) -> list[_CallTarget]:
    if isinstance(call.func, ast.Name):
        target = _function_target(
            state, callee_symbol(state, scope, call.func)
        )
        return [target] if target is not None else []
    if not isinstance(call.func, ast.Attribute):
        return []
    targets: list[_CallTarget] = []
    for receiver in _resolve_receivers(state, scope, call.func.value):
        targets.extend(
            _method_targets_for_receiver(
                state, scope, call, receiver
            )
        )
    if targets:
        return targets
    target = _function_target(
        state, callee_symbol(state, scope, call.func)
    )
    return [target] if target is not None else []


def _receiver_identity(receiver: _Receiver) -> tuple[int, int, bool]:
    return (id(receiver.cls), id(receiver.ctor), receiver.is_class_ref)


def _add_parameter_receivers(
    state: ScanState,
    key: tuple[int, str],
    receivers: list[_Receiver],
    caller_scope: Scope,
) -> bool:
    existing = state.call_receiver_cache.get(key)
    merged = list(existing) if isinstance(existing, list) else []
    known = {_receiver_identity(item) for item in merged}
    changed = False
    for receiver in receivers:
        if _receiver_identity(receiver) in known:
            continue
        known.add(_receiver_identity(receiver))
        merged.append(
            replace(
                receiver,
                origin_scope=receiver.origin_scope or caller_scope,
            )
        )
        changed = True
    state.call_receiver_cache[key] = merged
    return changed


def _add_constructor_receiver(
    state: ScanState,
    receiver: _Receiver,
    caller_scope: Scope,
) -> bool:
    key = ("class_ctors", id(receiver.cls))
    existing = state.call_receiver_cache.get(key)
    merged = list(existing) if isinstance(existing, list) else []
    known = {_receiver_identity(item) for item in merged}
    if _receiver_identity(receiver) in known:
        return False
    merged.append(
        replace(
            receiver,
            origin_scope=receiver.origin_scope or caller_scope,
        )
    )
    state.call_receiver_cache[key] = merged
    return True


def _mark_parameter_unknown(
    state: ScanState, fn: ast.AST, param: str
) -> bool:
    key = ("unknown_param", id(fn), param)
    if state.call_receiver_cache.get(key):
        return False
    state.call_receiver_cache[key] = True
    return True


def _argument_is_unknown_parameter(
    state: ScanState, scope: Scope, arg: ast.AST
) -> bool:
    return isinstance(arg, ast.Name) and parameter_receiver_is_unknown(
        state, scope, arg.id
    )


def _record_call_parameter(
    state: ScanState,
    scope: Scope,
    target_param: tuple[_CallTarget, str],
    arg: ast.AST,
) -> bool:
    target, param = target_param
    if _argument_is_unknown_parameter(state, scope, arg):
        return False
    receivers = _resolve_receivers(state, scope, arg)
    if not receivers:
        return False
    return _add_parameter_receivers(
        state, (id(target.fn), param), receivers, scope
    )


def _finalize_call_parameter(
    state: ScanState,
    scope: Scope,
    target_param: tuple[_CallTarget, str],
    arg: ast.AST,
) -> bool:
    target, param = target_param
    if _argument_is_unknown_parameter(state, scope, arg):
        return _mark_parameter_unknown(state, target.fn, param)
    return _record_call_parameter(
        state, scope, target_param, arg
    )


def _receiver_base_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        node = node.func
    if not isinstance(node, (ast.Attribute, ast.Subscript)):
        return None
    if not isinstance(node.value, ast.Name):
        return None
    return node.value.id


def _collect_receiver_parameters(fn: ast.AST) -> set[str]:
    names = set(function_params(fn))
    return {
        name
        for node in iter_scope_nodes(fn)
        for name in [_receiver_base_name(node)]
        if name is not None and name in names
    }


def _receiver_parameters(
    state: ScanState, target: _CallTarget
) -> set[str]:
    key = ("receiver_params", id(target.fn))
    cached = state.call_receiver_cache.get(key)
    if isinstance(cached, set):
        return cached
    params = _collect_receiver_parameters(target.fn)
    state.call_receiver_cache[key] = params
    return params


def _uses_argument_expansion(call: ast.Call) -> bool:
    starred = any(isinstance(arg, ast.Starred) for arg in call.args)
    keyword_expansion = any(kw.arg is None for kw in call.keywords)
    return starred or keyword_expansion


def _known_non_receiver_value(expr: ast.AST) -> bool:
    return isinstance(expr, ast.Constant) or is_immutable_literal(expr)


def _mark_unresolved_receiver_arguments(
    state: ScanState,
    target: _CallTarget,
    mapping: dict[str, SourceValue],
) -> bool:
    receiver_params = _receiver_parameters(state, target)
    results = [
        _mark_parameter_unknown(state, target.fn, param)
        for param, leaf in mapping.items()
        if param in receiver_params
        and not _resolve_receivers(state, leaf.scope, leaf.expr)
        and not _known_non_receiver_value(leaf.expr)
    ]
    return any(results)


def _run_for_parameters(
    mapping: dict[str, ast.AST],
    action,
) -> bool:
    results = [
        action(param, arg) for param, arg in mapping.items()
    ]
    return any(results)


def _run_for_unbound(
    fn: ast.AST,
    skip: int,
    mapping: dict[str, ast.AST],
    action,
) -> bool:
    results = [
        action(param)
        for param in _unbound_parameter_names(fn, skip)
        if param not in mapping
    ]
    return any(results)


def _record_call_target(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    target: _CallTarget,
) -> bool:
    mapping, _ = _argument_map(
        target.fn, call, target.skip, scope
    )
    return _run_for_parameters(
        mapping,
        lambda param, leaf: _record_call_parameter(
            state, leaf.scope, (target, param), leaf.expr
        ),
    )


def _finalize_call_target(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    target: _CallTarget,
) -> bool:
    mapping, complete = _argument_map(
        target.fn, call, target.skip, scope
    )
    changed = _run_for_parameters(
        mapping,
        lambda param, leaf: _finalize_call_parameter(
            state, leaf.scope, (target, param), leaf.expr
        ),
    )
    if _uses_argument_expansion(call):
        receiver_unknown = _mark_unresolved_receiver_arguments(
            state, target, mapping
        )
        changed = changed or receiver_unknown
    if complete:
        return changed
    receiver_params = _receiver_parameters(state, target)
    unbound = _run_for_unbound(
        target.fn,
        target.skip,
        mapping,
        lambda param: (
            param in receiver_params
            and _mark_parameter_unknown(state, target.fn, param)
        ),
    )
    return changed or unbound


def _mark_unresolved_argument(
    state: ScanState,
    scope: Scope,
    target_param: tuple[_CallTarget, str],
    arg: ast.AST,
) -> bool:
    target, param = target_param
    if _resolve_receivers(state, scope, arg):
        return False
    return _mark_parameter_unknown(state, target.fn, param)


def _fail_closed_target(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    target: _CallTarget,
) -> bool:
    mapping, _ = _argument_map(target.fn, call, target.skip, scope)
    mapped = _run_for_parameters(
        mapping,
        lambda param, leaf: _mark_unresolved_argument(
            state, leaf.scope, (target, param), leaf.expr
        ),
    )
    unbound = _run_for_unbound(
        target.fn,
        target.skip,
        mapping,
        lambda param: _mark_parameter_unknown(
            state, target.fn, param
        ),
    )
    return mapped or unbound


def fail_closed_call_parameters(
    state: ScanState, scope: Scope, call: ast.Call
) -> bool:
    results = [
        _fail_closed_target(state, scope, call, target)
        for target in _call_targets(state, scope, call)
    ]
    return any(results)


def record_call_receiver_parameters(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    finalize: bool = False,
) -> bool:
    """Record receiver types passed to local callable parameters."""
    changed = False
    constructor = _class_receiver_from_call(state, scope, call)
    if constructor is not None and _add_constructor_receiver(
        state, constructor, scope
    ):
        changed = True
    if not call.args and not call.keywords:
        return changed
    recorder = (
        _finalize_call_target if finalize else _record_call_target
    )
    for target in _call_targets(state, scope, call):
        if recorder(state, scope, call, target):
            changed = True
    return changed
