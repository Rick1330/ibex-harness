"""Alias and taint analysis helpers for mutation checks."""

from __future__ import annotations

import ast
import builtins
from dataclasses import dataclass

from .ast_utils import (
    function_params,
    getattr_call_attr,
    is_vars_call,
)
from .models import (
    CONTAINER_ATTRS,
    MUTATING_METHODS,
    ScanState,
    Scope,
)
from .mutation_bindings import (
    _ALIAS_DEPTH_LIMIT,
    _VALUE_BINDING_KINDS,
    _entry_scope,
    _name_expression_matches,
)
from .mutation_builtins import _name_resolves_builtin
from .resolver import (
    builtin_available,
    callee_symbol,
)
from .value_sources import (
    ReturnSource,
    parameter_receiver_is_unknown,
    resolve_attribute,
    resolve_callable_returns,
)

_CONTAINER_WRAPPER_NAMES = {
    "iter",
    "list",
    "tuple",
    "set",
    "frozenset",
    "reversed",
    "enumerate",
    "zip",
    "sorted",
}
_COMPREHENSION_TYPES = (
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)


@dataclass(frozen=True)
class _AliasContext:
    state: ScanState
    scope: Scope


def _attr_mutating_receiver(
    state: ScanState,
    scope: Scope,
    expr: ast.Attribute,
    seen: set[str],
) -> bool:
    if expr.attr not in MUTATING_METHODS:
        return False
    return _receiver_is_exception_container(
        state, scope, expr.value, seen
    )


def _attr_is_sensitive_alias(
    state: ScanState,
    scope: Scope,
    expr: ast.Attribute,
    seen: set[str],
) -> bool:
    if expr.attr in CONTAINER_ATTRS:
        return True
    if _attr_mutating_receiver(state, scope, expr, seen):
        return True
    key = f"attr:{id(expr)}"
    if key in seen or len(seen) >= _ALIAS_DEPTH_LIMIT:
        return False
    local_seen = set(seen)
    local_seen.add(key)
    resolution = resolve_attribute(state, scope, expr)
    return any(
        _expr_is_sensitive_alias(
            state, item.scope, item.expr, local_seen
        )
        for item in resolution.values
    )


def _builtin_callable_available(scope: Scope, name: str) -> bool:
    return builtin_available(scope, name) and hasattr(builtins, name)


def _wrapper_call_available(
    state: ScanState, scope: Scope, expr: ast.Call
) -> bool:
    del state
    func = expr.func
    if not isinstance(func, ast.Name):
        return False
    if func.id not in _CONTAINER_WRAPPER_NAMES:
        return False
    return _builtin_callable_available(scope, func.id)


def _wrapper_call_matches(
    state: ScanState,
    scope: Scope,
    expr: ast.Call,
    predicate,
) -> bool | None:
    if not _wrapper_call_available(state, scope, expr):
        return None
    children = [*expr.args, *(kw.value for kw in expr.keywords)]
    return any(predicate(child) for child in children)


def _wrapper_call_is_sensitive(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    matched = _wrapper_call_matches(
        state,
        scope,
        expr,
        lambda arg: _expr_is_sensitive_alias(state, scope, arg, seen),
    )
    return matched is True


def _returns_match(
    context: _AliasContext,
    returns: list[ReturnSource],
    seen: set[str],
    checker,
) -> bool:
    pending = {item.key for item in returns if item.key not in seen}
    if not pending or len(seen) >= _ALIAS_DEPTH_LIMIT:
        return False
    next_seen = seen | pending
    return any(
        checker(
            context.state, item.value.scope, item.value.expr, next_seen
        )
        for item in returns
        if item.key in pending
    )


def _callable_returns_match(
    context: _AliasContext,
    expr: ast.Call,
    seen: set[str],
    checker,
) -> bool:
    returns, found = resolve_callable_returns(
        context.state, context.scope, expr
    )
    if not found:
        return False
    return _returns_match(context, returns, seen, checker)


def _call_container_is_sensitive(expr: ast.Call) -> bool:
    if is_vars_call(expr):
        return True
    attr = getattr_call_attr(expr)
    return attr is not None and attr in CONTAINER_ATTRS


def _call_get_method_is_sensitive(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    if not isinstance(expr.func, ast.Attribute):
        return False
    if expr.func.attr not in {"get", "setdefault", "copy", "values", "items"}:
        return False
    return _expr_is_sensitive_alias(state, scope, expr.func.value, seen)


def _call_is_sensitive_alias(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    if _call_container_is_sensitive(expr):
        return True
    if isinstance(expr.func, ast.Lambda):
        return _expr_is_sensitive_alias(
            state, scope, expr.func.body, seen
        )
    if _wrapper_call_is_sensitive(state, scope, expr, seen):
        return True
    if _callable_returns_match(
        _AliasContext(state, scope), expr, seen, _expr_is_sensitive_alias
    ):
        return True
    return _call_get_method_is_sensitive(state, scope, expr, seen)


def _subscript_attr_name(expr: ast.Subscript) -> str | None:
    if not isinstance(expr.slice, ast.Constant):
        return None
    if not isinstance(expr.slice.value, str):
        return None
    return expr.slice.value


def _subscript_is_sensitive_alias(
    state: ScanState,
    scope: Scope,
    expr: ast.Subscript,
    seen: set[str],
) -> bool:
    if _subscript_attr_name(expr) in CONTAINER_ATTRS:
        return True
    return _expr_is_sensitive_alias(state, scope, expr.value, seen)


def _comprehension_children(expr: ast.AST) -> list[ast.AST]:
    if isinstance(expr, ast.DictComp):
        children = [expr.key, expr.value]
    else:
        children = [expr.elt]  # type: ignore[attr-defined]
    for generator in expr.generators:  # type: ignore[attr-defined]
        children.append(generator.iter)
        children.extend(generator.ifs)
    return children


def _literal_container_is_sensitive(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if not isinstance(
        expr,
        (ast.Dict, ast.Tuple, ast.List, ast.Set, *_COMPREHENSION_TYPES),
    ):
        return False
    return any(
        _expr_is_sensitive_alias(state, scope, child, seen)
        for child in _container_children(expr)
    )


def _expr_is_sensitive_alias(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Starred):
        return _expr_is_sensitive_alias(state, scope, expr.value, seen)
    if isinstance(expr, ast.Attribute):
        return _attr_is_sensitive_alias(state, scope, expr, seen)
    if isinstance(expr, ast.Call):
        return _call_is_sensitive_alias(state, scope, expr, seen)
    if isinstance(expr, ast.Subscript):
        return _subscript_is_sensitive_alias(state, scope, expr, seen)
    if isinstance(expr, ast.Name):
        return _name_is_sensitive_alias(state, scope, expr.id, seen)
    return _literal_container_is_sensitive(state, scope, expr, seen)


def _name_expression_check(
    context: _AliasContext,
    name: str,
    seen: set[str] | None,
    checker,
) -> bool:
    return _name_expression_matches(
        context.scope,
        name,
        seen,
        lambda rhs, rhs_scope, nested: checker(
            context.state, rhs_scope, rhs, nested
        ),
    )


def _name_is_sensitive_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    return _name_expression_check(
        _AliasContext(state, scope), name, seen, _expr_is_sensitive_alias
    )


def _container_unknown_alias_source(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    return any(
        _expr_is_unknown_alias_source(state, scope, child, seen)
        for child in _container_children(expr)
    )


def _call_unknown_alias_source(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    func = expr.func
    if isinstance(func, ast.Name):
        return _name_call_unknown_alias(state, scope, expr, seen)
    if isinstance(func, ast.Attribute):
        returns, found = resolve_callable_returns(state, scope, expr)
        if found:
            return _returns_match(
                _AliasContext(state, scope),
                returns,
                seen,
                _expr_is_unknown_alias_source,
            )
        receiver = func.value
        return _expr_is_unknown_alias_source(
            state, scope, receiver, seen
        ) or _expr_is_sensitive_alias(state, scope, receiver, seen)
    if isinstance(func, ast.Lambda):
        return _expr_is_unknown_alias_source(
            state, scope, func.body, seen
        )
    return _expr_is_unknown_alias_source(
        state, scope, func, seen
    ) or _expr_is_sensitive_alias(state, scope, func, seen)


def _wrapper_name_call_unknown(
    state: ScanState,
    scope: Scope,
    expr: ast.Call,
    seen: set[str],
) -> bool | None:
    func = expr.func
    assert isinstance(func, ast.Name)
    matched = _wrapper_call_matches(
        state,
        scope,
        expr,
        lambda arg: _expr_is_unknown_alias_source(
            state, scope, arg, seen
        ),
    )
    if matched is not None:
        return matched
    if func.id in _CONTAINER_WRAPPER_NAMES:
        return True
    if _builtin_callable_available(scope, func.id):
        return False
    return None


def _is_direct_parameter_call(scope: Scope, name: str) -> bool:
    if scope.fn is None or name not in function_params(scope.fn):
        return False
    return not scope.bindings.get(name)


def _name_call_unknown_alias(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    func = expr.func
    assert isinstance(func, ast.Name)
    routed = _wrapper_name_call_unknown(state, scope, expr, seen)
    if routed is not None:
        return routed
    callee = callee_symbol(state, scope, func)
    if callee is None:
        return not _is_direct_parameter_call(scope, func.id)
    if callee.kind != "function":
        return False
    return _callable_returns_match(
        _AliasContext(state, scope),
        expr,
        seen,
        _expr_is_unknown_alias_source,
    )


def _attr_is_unknown_alias_source(
    state: ScanState, scope: Scope, expr: ast.Attribute, seen: set[str]
) -> bool:
    key = f"attr:{id(expr)}"
    if key in seen or len(seen) >= _ALIAS_DEPTH_LIMIT:
        return False
    local_seen = set(seen)
    local_seen.add(key)
    resolution = resolve_attribute(state, scope, expr)
    if resolution.status == "values":
        return any(
            _expr_is_unknown_alias_source(
                state, item.scope, item.expr, local_seen
            )
            for item in resolution.values
        )
    if resolution.status == "unknown":
        return True
    if resolution.status == "external":
        receiver = expr.value
        return _expr_is_unknown_alias_source(
            state, scope, receiver, local_seen
        ) or _expr_is_sensitive_alias(state, scope, receiver, local_seen)
    return False


def _formatted_value_children(
    expr: ast.FormattedValue,
) -> tuple[ast.AST, ...]:
    if expr.format_spec is None:
        return (expr.value,)
    return (expr.value, expr.format_spec)


_UNRECOGNIZED_CHILD_EXTRACTORS = {
    ast.IfExp: lambda expr: (expr.test, expr.body, expr.orelse),
    ast.BoolOp: lambda expr: tuple(expr.values),
    ast.UnaryOp: lambda expr: (expr.operand,),
    ast.BinOp: lambda expr: (expr.left, expr.right),
    ast.Compare: lambda expr: (expr.left, *expr.comparators),
    ast.JoinedStr: lambda expr: tuple(expr.values),
    ast.FormattedValue: _formatted_value_children,
    ast.NamedExpr: lambda expr: (expr.value,),
    ast.Slice: lambda expr: (expr.lower, expr.upper, expr.step),
}


def _expr_is_unknown_unrecognized(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Lambda):
        return False
    extractor = _UNRECOGNIZED_CHILD_EXTRACTORS.get(type(expr))
    if extractor is None:
        return True
    return any(
        child is not None
        and _expr_is_unknown_alias_source(state, scope, child, seen)
        for child in extractor(expr)
    )


def _expr_is_unknown_alias_source(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Constant):
        return False
    if isinstance(expr, (ast.Starred, ast.Await)):
        return _expr_is_unknown_alias_source(
            state, scope, expr.value, seen
        )
    if isinstance(expr, ast.Subscript):
        return _expr_is_unknown_alias_source(
            state, scope, expr.value, seen
        )
    if isinstance(expr, (ast.Tuple, ast.List, ast.Set, ast.Dict, *_COMPREHENSION_TYPES)):
        return _container_unknown_alias_source(state, scope, expr, seen)
    if isinstance(expr, ast.Name):
        return _name_is_unknown_alias(state, scope, expr.id, seen)
    if isinstance(expr, ast.Call):
        return _call_unknown_alias_source(state, scope, expr, seen)
    if isinstance(expr, ast.Attribute):
        return _attr_is_unknown_alias_source(state, scope, expr, seen)
    return _expr_is_unknown_unrecognized(state, scope, expr, seen)


def _entry_may_be_unknown_alias(
    state: ScanState,
    scope: Scope,
    entry: tuple[ast.AST | None, str],
    seen: set[str],
) -> bool:
    rhs, kind = entry
    if kind in _VALUE_BINDING_KINDS:
        if rhs is None:
            return False
        return _expr_is_unknown_alias_source(state, scope, rhs, seen)
    return kind.startswith("unpack") and rhs is None


def _name_entries_match(
    scope: Scope,
    name: str,
    seen: set[str] | None,
    entry_checker,
) -> bool:
    if seen is None:
        seen = set()
    if name in seen or len(seen) >= _ALIAS_DEPTH_LIMIT:
        return False
    seen.add(name)
    for entry in scope.bindings.get(name, []):
        entry_scope = _entry_scope(scope, entry)
        if entry_checker(entry_scope, entry, seen):
            return True
    return False


def _name_is_unknown_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    if parameter_receiver_is_unknown(state, scope, name):
        return True
    return _name_entries_match(
        scope,
        name,
        seen,
        lambda entry_scope, entry, nested: _entry_may_be_unknown_alias(
            state, entry_scope, entry, nested
        ),
    )


def _children_are_tainted(
    state: ScanState,
    scope: Scope,
    children,
    seen: set[str],
) -> bool:
    return any(
        _expr_is_tainted_unknown_alias(state, scope, child, seen)
        for child in children
    )


def _container_children(expr: ast.AST) -> list[ast.AST]:
    if isinstance(expr, ast.Dict):
        return [value for value in expr.values if value is not None]
    if isinstance(expr, _COMPREHENSION_TYPES):
        return _comprehension_children(expr)
    return list(expr.elts)  # type: ignore[attr-defined]


def _expr_is_tainted_unknown_alias(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Name):
        return _name_is_tainted_unknown_alias(
            state, scope, expr.id, seen
        )
    if isinstance(expr, ast.Call):
        children = [*expr.args, *(kw.value for kw in expr.keywords)]
        return _children_are_tainted(state, scope, children, seen)
    if isinstance(expr, (ast.Starred, ast.Attribute, ast.Subscript)):
        return _expr_is_tainted_unknown_alias(
            state, scope, expr.value, seen
        )
    if isinstance(
        expr, (ast.Dict, ast.Tuple, ast.List, ast.Set, *_COMPREHENSION_TYPES)
    ):
        return _children_are_tainted(
            state, scope, _container_children(expr), seen
        )
    return False


def _entry_is_tainted_unknown(
    state: ScanState,
    scope: Scope,
    entry: tuple[ast.AST | None, str],
    seen: set[str],
) -> bool:
    rhs, kind = entry
    if rhs is None:
        return kind.startswith("unpack")
    if kind in {"unpack_ref", "loop", "comprehension"}:
        if _expr_is_sensitive_alias(state, scope, rhs, set()):
            return True
        if _expr_is_tainted_unknown_alias(state, scope, rhs, seen):
            return True
        return _expr_is_unknown_alias_source(state, scope, rhs, set())
    if kind in {"assign", "ann", "unpack_assign", "call_arg", "walrus"}:
        return _expr_is_tainted_unknown_alias(state, scope, rhs, seen)
    return False


def _name_is_tainted_unknown_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    return _name_entries_match(
        scope,
        name,
        seen,
        lambda entry_scope, entry, nested: _entry_is_tainted_unknown(
            state, entry_scope, entry, nested
        ),
    )


def _name_is_risky_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    base = set(seen or ())
    if _name_is_sensitive_alias(state, scope, name, set(base)):
        return True
    if _name_is_unknown_alias(state, scope, name, set(base)):
        return True
    return _name_is_tainted_unknown_alias(state, scope, name, set(base))


def _expr_is_risky_alias(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    base = set(seen)
    if _expr_is_sensitive_alias(state, scope, expr, set(base)):
        return True
    if _expr_is_unknown_alias_source(state, scope, expr, set(base)):
        return True
    return _expr_is_tainted_unknown_alias(state, scope, expr, set(base))


def _attr_is_mutation_method(
    state: ScanState,
    scope: Scope,
    expr: ast.Attribute,
    seen: set[str],
) -> bool:
    if expr.attr == "add_note":
        return True
    return _attr_mutating_receiver(state, scope, expr, seen)


def _expr_is_mutation_method(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Attribute):
        return _attr_is_mutation_method(state, scope, expr, seen)
    if isinstance(expr, ast.Name):
        return _name_is_mutation_method_alias(state, scope, expr.id, seen)
    return False


def _name_is_mutation_method_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    return _name_expression_check(
        _AliasContext(state, scope),
        name,
        seen,
        _expr_is_mutation_method,
    )


def _call_getattr_attr_is_sensitive(call: ast.Call) -> bool:
    if len(call.args) != 2 or call.keywords:
        return False
    attr = call.args[1]
    if not isinstance(attr, ast.Constant) or not isinstance(attr.value, str):
        return False
    return attr.value in CONTAINER_ATTRS


def _call_name_receiver_is_container(
    state: ScanState, scope: Scope, call: ast.Call, seen: set[str]
) -> bool:
    if not isinstance(call.func, ast.Name):
        return False
    builtin = _name_resolves_builtin(state, scope, call.func.id, seen)
    if builtin == "vars":
        return True
    if builtin == "getattr":
        return _call_getattr_attr_is_sensitive(call)
    return False


def _call_receiver_is_container(
    state: ScanState, scope: Scope, call: ast.Call, seen: set[str]
) -> bool:
    attr = getattr_call_attr(call)
    if attr is not None and attr in CONTAINER_ATTRS:
        return True
    if isinstance(call.func, ast.Attribute):
        return _receiver_is_exception_container(
            state, scope, call.func.value, seen
        )
    return _call_name_receiver_is_container(state, scope, call, seen)


def _subscript_receiver_is_container(
    state: ScanState, scope: Scope, subscript: ast.Subscript, seen: set[str]
) -> bool:
    if is_vars_call(subscript.value):
        return True
    return _receiver_is_exception_container(
        state, scope, subscript.value, seen
    )


def _receiver_is_exception_container(
    state: ScanState,
    scope: Scope,
    receiver: ast.AST,
    seen: set[str],
) -> bool:
    if is_vars_call(receiver):
        return True
    if isinstance(receiver, ast.Call):
        return _call_receiver_is_container(state, scope, receiver, seen)
    if isinstance(receiver, ast.Subscript):
        return _subscript_receiver_is_container(
            state, scope, receiver, seen
        )
    if isinstance(receiver, ast.Attribute):
        return _attr_is_sensitive_alias(
            state, scope, receiver, seen
        ) or _attr_is_unknown_alias_source(state, scope, receiver, seen)
    if isinstance(receiver, ast.Name):
        return _name_is_risky_alias(state, scope, receiver.id, seen)
    return False
