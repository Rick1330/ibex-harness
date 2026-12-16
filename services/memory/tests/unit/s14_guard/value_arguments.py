"""Bounded argument expansion and call-scope construction."""

from __future__ import annotations

import ast

from .ast_utils import (
    bindings_map,
    function_params,
    parameter_defaults,
    positional_param_names,
)
from .models import Module, Scope
from .mutation_bindings import _entry_scope
from .value_receivers import _CallTarget, _module_scope

_ARGUMENT_BINDING_KINDS = frozenset(
    {"assign", "ann", "unpack_assign", "call_arg", "walrus"}
)
_ALIAS_CHAIN_LIMIT = 64
_EXPANSION_WORK_LIMIT = 1024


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


class _ExpansionBudget:
    def __init__(self, limit: int = _EXPANSION_WORK_LIMIT) -> None:
        self.remaining = limit

    def spend(self, amount: int = 1) -> bool:
        if amount > self.remaining:
            self.remaining = 0
            return False
        self.remaining -= amount
        return True


class _ExpansionSeen(set):
    def __init__(self, values=(), budget: _ExpansionBudget | None = None):
        super().__init__(values)
        self.budget = (
            budget if budget is not None else _ExpansionBudget()
        )

    def with_name(self, name: str) -> _ExpansionSeen:
        return _ExpansionSeen((*self, name), budget=self.budget)


def _resolve_aliased(
    expr: ast.AST,
    scope: Scope,
    seen: set[str],
    collector,
) -> object | None:
    local_seen = (
        seen if isinstance(seen, _ExpansionSeen)
        else _ExpansionSeen(seen)
    )
    budget = local_seen.budget
    current_expr = expr
    current_scope = scope
    for _ in range(_ALIAS_CHAIN_LIMIT):
        if not budget.spend():
            return None
        result = collector(current_expr, current_scope, local_seen)
        if result is not None:
            return result
        if not isinstance(current_expr, ast.Name):
            return None
        if current_expr.id in local_seen:
            return None
        found = _binding_rhs(current_scope, current_expr.id)
        if found is None:
            return None
        local_seen = local_seen.with_name(current_expr.id)
        current_expr, current_scope = found
    return None


def _sequence_element_items(
    element: ast.AST, scope: Scope, seen: _ExpansionSeen
) -> list[ast.AST] | None:
    if not isinstance(element, ast.Starred):
        return [element] if seen.budget.spend() else None
    return _sequence_elements(element.value, scope, seen)


def _expand_sequence(
    expr: ast.Tuple | ast.List,
    scope: Scope,
    seen: _ExpansionSeen,
) -> list[ast.AST] | None:
    out: list[ast.AST] = []
    for element in expr.elts:
        group = _sequence_element_items(element, scope, seen)
        if group is None:
            return None
        if not seen.budget.spend(len(group)):
            return None
        out.extend(group)
    return out


def _literal_sequence(
    expr: ast.AST, scope: Scope, seen: _ExpansionSeen
) -> list[ast.AST] | None:
    if isinstance(expr, (ast.Tuple, ast.List)):
        return _expand_sequence(expr, scope, seen)
    return None


def _literal_dict(
    expr: ast.AST, scope: Scope, seen: _ExpansionSeen
) -> dict[str, ast.AST] | None:
    if isinstance(expr, ast.Dict):
        return _literal_dict_values(expr, scope, seen)
    return None


def _dict_entry_values(
    key: ast.AST | None,
    value: ast.AST,
    scope: Scope,
    seen: _ExpansionSeen,
) -> dict[str, ast.AST] | None:
    if key is None:
        return _dict_values(value, scope, seen)
    if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
        return None
    return {key.value: value}


def _literal_dict_values(
    expr: ast.Dict, scope: Scope, seen: _ExpansionSeen
) -> dict[str, ast.AST] | None:
    values: dict[str, ast.AST] = {}
    for key, value in zip(expr.keys, expr.values, strict=True):
        if not seen.budget.spend():
            return None
        entry = _dict_entry_values(key, value, scope, seen)
        if entry is None:
            return None
        values.update(entry)
    return values


def _sequence_elements(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> list[ast.AST] | None:
    result = _resolve_aliased(expr, scope, seen, _literal_sequence)
    return result if isinstance(result, list) else None


def _dict_values(
    expr: ast.AST, scope: Scope, seen: set[str]
) -> dict[str, ast.AST] | None:
    result = _resolve_aliased(expr, scope, seen, _literal_dict)
    return result if isinstance(result, dict) else None


def _single_argument_items(
    arg: ast.AST, scope: Scope, seen: _ExpansionSeen
) -> list[ast.AST] | None:
    if not isinstance(arg, ast.Starred):
        return [arg] if seen.budget.spend() else None
    return _sequence_elements(arg.value, scope, seen)


def _expanded_positional_args(
    call: ast.Call, scope: Scope
) -> list[ast.AST] | None:
    seen = _ExpansionSeen()
    out: list[ast.AST] = []
    for arg in call.args:
        group = _single_argument_items(arg, scope, seen)
        if group is None:
            return None
        if not seen.budget.spend(len(group)):
            return None
        out.extend(group)
    return out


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
    kw: ast.keyword, scope: Scope, seen: _ExpansionSeen
) -> list[tuple[str, ast.AST]] | None:
    if kw.arg is not None:
        return [(kw.arg, kw.value)] if seen.budget.spend() else None
    expanded = _dict_values(kw.value, scope, seen)
    if expanded is None:
        return None
    return list(expanded.items())


def _keyword_argument_map(
    fn: ast.AST,
    call: ast.Call,
    scope: Scope,
) -> tuple[dict[str, ast.AST], bool]:
    seen = _ExpansionSeen()
    pairs: list[tuple[str, ast.AST]] = []
    for kw in call.keywords:
        group = _keyword_items(kw, scope, seen)
        if group is None:
            return {}, False
        pairs.extend(group)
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
    skip_name = positional[0] if skip and positional else None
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
    definition_scope = _module_scope(target.module)
    defaults = (
        _default_entries(target.fn, mapping) if complete else []
    )
    _bind_entries(
        bindings, entry_origins, defaults, definition_scope
    )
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
