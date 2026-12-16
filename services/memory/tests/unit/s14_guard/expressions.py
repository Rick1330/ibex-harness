"""Bounded expression grammar for exception message text."""

from __future__ import annotations

import ast

from .ast_utils import (
    bindings_map,
    function_params,
    iter_scope_nodes,
    unparse,
)
from .models import (
    BUILTIN_EXCEPTIONS,
    BUILTIN_MODULE,
    MAX_DEPTH,
    ScanState,
    Scope,
    Symbol,
)
from .resolver import (
    builtin_available,
    is_approved_helper,
    shadowed_name,
    symbol,
)

_EVAL_WORK_LIMIT = 20000
_HELPER_DEPTH_LIMIT = 24
_EVAL_LIMIT = "<eval-limit>"


def _descend(scope: Scope) -> Scope:
    return Scope(
        scope.module,
        scope.fn,
        scope.bindings,
        scope.depth + 1,
        scope.origins,
        scope.entry_origins,
    )


def _literal_constant(node: ast.Constant) -> set[str]:
    if isinstance(node.value, (str, int, float, bool, type(None))):
        return set()
    return {f"constant:{type(node.value).__name__}"}


def _eval_joined_str(state: ScanState, scope: Scope, node: ast.JoinedStr) -> set[str]:
    out: set[str] = set()
    child = _descend(scope)
    for value in node.values:
        if not isinstance(value, ast.FormattedValue):
            continue
        out |= evaluate(state, child, value.value)
        if value.format_spec is not None:
            out |= evaluate(state, child, value.format_spec)
    return out


def _eval_binop(state: ScanState, scope: Scope, node: ast.BinOp) -> set[str]:
    child = _descend(scope)
    return evaluate(state, child, node.left) | evaluate(state, child, node.right)


def _eval_unaryop(state: ScanState, scope: Scope, node: ast.UnaryOp) -> set[str]:
    return evaluate(state, _descend(scope), node.operand)


def _eval_compare(state: ScanState, scope: Scope, node: ast.Compare) -> set[str]:
    child = _descend(scope)
    out = evaluate(state, child, node.left)
    for comparator in node.comparators:
        out |= evaluate(state, child, comparator)
    return out


def _eval_boolop(state: ScanState, scope: Scope, node: ast.BoolOp) -> set[str]:
    child = _descend(scope)
    out: set[str] = set()
    for value in node.values:
        out |= evaluate(state, child, value)
    return out


def _eval_ifexp(state: ScanState, scope: Scope, node: ast.IfExp) -> set[str]:
    child = _descend(scope)
    return evaluate(state, child, node.body) | evaluate(state, child, node.orelse)


def _eval_tuple(state: ScanState, scope: Scope, node: ast.Tuple) -> set[str]:
    child = _descend(scope)
    out: set[str] = set()
    for element in node.elts:
        out |= evaluate(state, child, element)
    return out


def _eval_collection(state: ScanState, scope: Scope, node: ast.AST) -> set[str]:
    del state, scope
    return {f"collection:{type(node).__name__}"}


def _is_type_name_expr(scope: Scope, expr: ast.AST) -> bool:
    if not isinstance(expr, ast.Attribute):
        return False
    if expr.attr != "__name__":
        return False
    if not isinstance(expr.value, ast.Call):
        return False
    call = expr.value
    if not isinstance(call.func, ast.Name) or call.func.id != "type":
        return False
    if not _single_unstarred_arg(call):
        return False
    return builtin_available(scope, "type")


def _single_unstarred_arg(call: ast.Call) -> bool:
    if len(call.args) != 1 or call.keywords:
        return False
    return not isinstance(call.args[0], ast.Starred)


def _eval_attribute(state: ScanState, scope: Scope, node: ast.Attribute) -> set[str]:
    del state
    if _is_type_name_expr(scope, node):
        return set()
    return {unparse(node)}


def _eval_call(state: ScanState, scope: Scope, node: ast.Call) -> set[str]:
    return _safe_call(state, scope, node)


def _eval_constant_symbol(
    state: ScanState, scope: Scope, symbol_value: Symbol
) -> set[str]:
    assert symbol_value.node is not None
    module = state.by_relative.get(symbol_value.module)
    if module is None:
        return {f"const:{symbol_value.name}:missing"}
    const_scope = Scope(module, None, {}, scope.depth + 1)
    return evaluate(state, const_scope, symbol_value.node)


def _entry_child_scope(
    scope: Scope,
    name: str,
    entry: tuple[ast.AST | None, str],
) -> Scope:
    fallback = scope.origins.get(name, scope)
    origin = scope.entry_origins.get(id(entry), fallback)
    return Scope(
        origin.module,
        origin.fn,
        origin.bindings,
        scope.depth + 1,
        origin.origins,
        origin.entry_origins,
    )


def _entry_values(
    state: ScanState,
    scope: Scope,
    name: str,
    entry: tuple[ast.AST | None, str],
) -> set[str]:
    rhs, kind = entry
    if kind == "parameter":
        return {name}
    simple = kind in {"assign", "ann", "unpack_assign"} and rhs is not None
    if not simple or name in state.nonlocal_mutated:
        label = "unpack" if kind.startswith("unpack") else kind
        return {f"{name}({label})"}
    assert rhs is not None
    child = _entry_child_scope(scope, name, entry)
    return evaluate(state, child, rhs)


def _binding_entries(
    state: ScanState,
    scope: Scope,
    name: str,
    entries: list[tuple[ast.AST | None, str]],
) -> set[str]:
    out: set[str] = set()
    for entry in entries:
        out |= _entry_values(state, scope, name, entry)
    return out


def _is_const_symbol(value: Symbol | None) -> bool:
    if value is None:
        return False
    if value.kind != "const":
        return False
    return value.node is not None


def _is_function_symbol(value: Symbol | None) -> bool:
    if value is None:
        return False
    if value.kind != "function":
        return False
    return value.node is not None


def _eval_name(state: ScanState, scope: Scope, node: ast.Name) -> set[str]:
    name = node.id
    if shadowed_name(scope, name):
        if scope.fn is not None and name in function_params(scope.fn):
            return {name}
        entries = scope.bindings.get(name, [])
        if not entries:
            return {name}
        return _binding_entries(state, scope, name, entries)
    resolved = symbol(state, scope.module, name)
    if _is_const_symbol(resolved):
        assert resolved is not None
        return _eval_constant_symbol(state, scope, resolved)
    return {name}


def _is_type_name_call(scope: Scope, call: ast.Call) -> bool:
    if not isinstance(call.func, ast.Name) or call.func.id != "type":
        return False
    if not _single_unstarred_arg(call):
        return False
    return builtin_available(scope, "type")


def _safe_len_call(scope: Scope, call: ast.Call, name: str) -> bool:
    if name != "len":
        return False
    if len(call.args) != 1 or call.keywords:
        return False
    return builtin_available(scope, name)


def _safe_sequence_call(scope: Scope, call: ast.Call, name: str) -> bool:
    if name not in {"tuple", "frozenset"}:
        return False
    if call.keywords:
        return False
    return builtin_available(scope, name)


def _eval_call_args(state: ScanState, scope: Scope, call: ast.Call) -> set[str]:
    child = _descend(scope)
    out: set[str] = set()
    for arg in call.args:
        out |= evaluate(state, child, arg)
    return out


def _cached_helper_result(
    state: ScanState, key: str
) -> set[str]:
    cost = state.helper_work_cache.get(key, 1)
    state.expression_work += cost
    if state.expression_work > _EVAL_WORK_LIMIT:
        return {_EVAL_LIMIT}
    return set(state.helper_cache[key])


def helper_returns(state: ScanState, symbol_value: Symbol) -> set[str]:
    key = f"{symbol_value.module}:{symbol_value.name}"
    if key in state.helper_cache:
        return _cached_helper_result(state, key)
    if key in state.helper_in_progress:
        return {f"helper-cycle:{symbol_value.name}"}
    if state.helper_call_depth >= _HELPER_DEPTH_LIMIT:
        return {_EVAL_LIMIT}
    state.helper_in_progress.add(key)
    state.helper_call_depth += 1
    start_work = state.expression_work
    try:
        result = _compute_helper_returns(state, symbol_value)
        if result is None:
            result = {f"helper:{symbol_value.name}:missing"}
        if _EVAL_LIMIT not in result:
            state.helper_cache[key] = set(result)
            state.helper_work_cache[key] = max(
                1, state.expression_work - start_work
            )
        return result
    finally:
        state.helper_call_depth -= 1
        state.helper_in_progress.discard(key)


def _compute_helper_returns(
    state: ScanState, symbol_value: Symbol
) -> set[str] | None:
    module = state.by_relative.get(symbol_value.module)
    if module is None or symbol_value.node is None:
        return None
    fn = symbol_value.node
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    returns = _helper_returns_list(fn)
    if not returns:
        state.helper_cache[f"{symbol_value.module}:{symbol_value.name}"] = {
            f"helper:{symbol_value.name}:no-return"
        }
        return {f"helper:{symbol_value.name}:no-return"}
    bindings = bindings_map(fn)
    scope = Scope(module=module, fn=fn, bindings=bindings, depth=0)
    out: set[str] = set()
    for expression in returns:
        out |= evaluate(state, scope, expression)
    return out


def _helper_returns_list(fn: ast.AST) -> list[ast.AST]:
    returns: list[ast.AST] = []
    for node in iter_scope_nodes(fn):
        if isinstance(node, ast.Return):
            value = node.value if node.value is not None else ast.Constant(value=None)
            returns.append(value)
    return returns


def _is_builtin_exception_symbol(value: Symbol | None) -> bool:
    if value is None or value.kind != "external":
        return False
    if value.external_module != BUILTIN_MODULE:
        return False
    return value.name in BUILTIN_EXCEPTIONS


def _safe_name_call(state: ScanState, scope: Scope, call: ast.Call) -> set[str]:
    name = call.func.id  # type: ignore[union-attr]
    if shadowed_name(scope, name):
        return {f"call-shadowed:{name}"}
    resolved = symbol(state, scope.module, name)
    if _safe_len_call(scope, call, name):
        return set()
    if _safe_sequence_call(scope, call, name):
        return _eval_call_args(state, scope, call)
    if is_approved_helper(resolved):
        return set()
    if _is_builtin_exception_symbol(resolved):
        return _eval_call_args(state, scope, call)
    if _is_function_symbol(resolved):
        assert resolved is not None
        return helper_returns(state, resolved)
    return {f"call:{name}"}


def _safe_attribute_call(
    state: ScanState, scope: Scope, call: ast.Call
) -> set[str]:
    func = call.func
    assert isinstance(func, ast.Attribute)
    if call.func.attr == "__name__" and _is_type_name_call(scope, call):
        return set()
    if func.attr == "join":
        return _safe_join_call(state, scope, call, func)
    return {f"call-method:{unparse(func)}"}


def _safe_join_call(
    state: ScanState,
    scope: Scope,
    call: ast.Call,
    func: ast.Attribute,
) -> set[str]:
    receiver_result = evaluate(state, _descend(scope), func.value)
    if _EVAL_LIMIT in receiver_result:
        return set(receiver_result)
    if receiver_result:
        return {f"attr:{unparse(func)}"}
    return _eval_call_args(state, scope, call)


def _safe_call(state: ScanState, scope: Scope, call: ast.Call) -> set[str]:
    if isinstance(call.func, ast.Name):
        return _safe_name_call(state, scope, call)
    if isinstance(call.func, ast.Attribute):
        return _safe_attribute_call(state, scope, call)
    return {f"call:{unparse(call)}"}


EVAL_HANDLERS = {
    ast.Constant: lambda state, scope, node: _literal_constant(node),
    ast.JoinedStr: _eval_joined_str,
    ast.BinOp: _eval_binop,
    ast.UnaryOp: _eval_unaryop,
    ast.Compare: _eval_compare,
    ast.BoolOp: _eval_boolop,
    ast.IfExp: _eval_ifexp,
    ast.Tuple: _eval_tuple,
    ast.List: _eval_collection,
    ast.Set: _eval_collection,
    ast.Dict: _eval_collection,
    ast.Attribute: _eval_attribute,
    ast.Call: _eval_call,
    ast.Name: _eval_name,
}


def evaluate(state: ScanState, scope: Scope, expr: ast.AST) -> set[str]:
    if state.expression_nesting == 0:
        state.expression_work = 0
    state.expression_nesting += 1
    try:
        state.expression_work += 1
        if state.expression_work > _EVAL_WORK_LIMIT:
            return {_EVAL_LIMIT}
        if scope.depth > MAX_DEPTH:
            return {"<depth>"}
        handler = EVAL_HANDLERS.get(type(expr))
        if handler is None:
            return {f"node:{type(expr).__name__}"}
        return handler(state, scope, expr)
    finally:
        state.expression_nesting -= 1
