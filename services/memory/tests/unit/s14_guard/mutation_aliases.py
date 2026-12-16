"""Alias and taint analysis helpers for mutation checks."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from .ast_utils import function_params
from .models import (
    CONTAINER_ATTRS,
    MUTATING_METHODS,
    ScanState,
    Scope,
)
from .mutation_bindings import (
    _ALIAS_DEPTH_LIMIT,
    _ALIAS_WORK_LIMIT,
    _VALUE_BINDING_KINDS,
    _as_lookup_seen,
    _binding_key,
    _entry_scope,
    _LookupSeen,
    _name_expression_matches,
)
from .mutation_builtins import _name_resolves_builtin
from .mutation_containers import (
    _COMPREHENSION_TYPES,
    _CONTAINER_WRAPPER_NAMES,
    _builtin_callable_available,
    _container_children,
    _container_children_with_scopes,
    _wrapper_call_matches,
)
from .resolver import (
    callee_symbol,
)
from .value_sources import (
    ReturnSource,
    parameter_receiver_is_unknown,
    resolve_attribute,
    resolve_callable_returns,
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
    local_seen = _as_lookup_seen(seen).fork()
    local_seen.add(key)
    resolution = resolve_attribute(state, scope, expr)
    return any(
        _expr_is_sensitive_alias(
            state, item.scope, item.expr, local_seen
        )
        for item in resolution.values
    )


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
    next_seen = _as_lookup_seen(seen).fork(pending)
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


def _getter_call_attr(call: ast.Call) -> str | None:
    if len(call.args) not in {2, 3} or call.keywords:
        return None
    attr = call.args[1]
    if not isinstance(attr, ast.Constant) or not isinstance(
        attr.value, str
    ):
        return None
    return attr.value


def _builtin_getter_container(call: ast.Call, builtin: str) -> bool:
    if builtin == "vars":
        return len(call.args) == 1 and not call.keywords
    attr = _getter_call_attr(call)
    return attr is not None and attr in CONTAINER_ATTRS


def _call_getter_is_container(
    state: ScanState, scope: Scope, call: ast.Call, seen: set[str]
) -> bool:
    if not isinstance(call.func, ast.Name):
        return False
    name = call.func.id
    builtin = _name_resolves_builtin(state, scope, name, seen)
    if builtin in {"vars", "getattr"}:
        return _builtin_getter_container(call, builtin)
    if name not in {"vars", "getattr"}:
        return False
    callee = callee_symbol(state, scope, call.func)
    if callee is None:
        return True
    if callee.kind == "function":
        return _callable_returns_match(
            _AliasContext(state, scope),
            call,
            seen,
            _expr_is_risky_alias,
        )
    return False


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
    if _call_getter_is_container(state, scope, expr, seen):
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


def _literal_container_is_sensitive(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if not isinstance(
        expr,
        (ast.Dict, ast.Tuple, ast.List, ast.Set, *_COMPREHENSION_TYPES),
    ):
        return False
    return any(
        _expr_is_sensitive_alias(state, child_scope, child, seen)
        for child, child_scope in _container_children_with_scopes(
            expr, scope
        )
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
        _expr_is_unknown_alias_source(
            state, child_scope, child, seen
        )
        for child, child_scope in _container_children_with_scopes(
            expr, scope
        )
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
    local_seen = _as_lookup_seen(seen).fork()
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
    state = _as_lookup_seen(seen)
    key = _binding_key(scope, name)
    if key in state or key in state.visited:
        return False
    if len(state) >= _ALIAS_DEPTH_LIMIT:
        return False
    state.work[0] += 1
    if state.work[0] > _ALIAS_WORK_LIMIT:
        return False
    state.add(key)
    try:
        for entry in scope.bindings.get(name, []):
            entry_scope = _entry_scope(scope, entry)
            if entry_checker(entry_scope, entry, state):
                return True
        return False
    finally:
        state.discard(key)
        state.visited.add(key)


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
    if isinstance(expr, _COMPREHENSION_TYPES):
        return any(
            _expr_is_tainted_unknown_alias(
                state, child_scope, child, seen
            )
            for child, child_scope in _container_children_with_scopes(
                expr, scope
            )
        )
    if isinstance(expr, (ast.Dict, ast.Tuple, ast.List, ast.Set)):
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


def _fresh_lookup_seen(
    seen: set[str] | None,
) -> set[str]:
    if isinstance(seen, _LookupSeen):
        return _LookupSeen(seen)
    return set(seen or ())


def _name_is_risky_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    if _name_is_sensitive_alias(
        state, scope, name, _fresh_lookup_seen(seen)
    ):
        return True
    if _name_is_unknown_alias(
        state, scope, name, _fresh_lookup_seen(seen)
    ):
        return True
    return _name_is_tainted_unknown_alias(
        state, scope, name, _fresh_lookup_seen(seen)
    )


def _expr_is_risky_alias(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if _expr_is_sensitive_alias(
        state, scope, expr, _fresh_lookup_seen(seen)
    ):
        return True
    if _expr_is_unknown_alias_source(
        state, scope, expr, _fresh_lookup_seen(seen)
    ):
        return True
    return _expr_is_tainted_unknown_alias(
        state, scope, expr, _fresh_lookup_seen(seen)
    )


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


def _call_receiver_is_container(
    state: ScanState, scope: Scope, call: ast.Call, seen: set[str]
) -> bool:
    if _call_getter_is_container(state, scope, call, seen):
        return True
    if isinstance(call.func, ast.Attribute):
        return _receiver_is_exception_container(
            state, scope, call.func.value, seen
        )
    return False


def _subscript_receiver_is_container(
    state: ScanState, scope: Scope, subscript: ast.Subscript, seen: set[str]
) -> bool:
    return _receiver_is_exception_container(
        state, scope, subscript.value, seen
    )


def _receiver_is_exception_container(
    state: ScanState,
    scope: Scope,
    receiver: ast.AST,
    seen: set[str],
) -> bool:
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
