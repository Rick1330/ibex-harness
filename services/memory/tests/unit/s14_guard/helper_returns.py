"""Verified helper-return validation for raise sites."""

from __future__ import annotations

import ast

from .ast_utils import bindings_map, iter_scope_nodes
from .contracts import is_exception_symbol
from .models import ScanState, Scope, Symbol
from .resolver import callee_symbol

_RETURN_DEPTH_LIMIT = 32
_RETURN_WORK_LIMIT = 2048
_TRY_TYPES = (ast.Try, getattr(ast, "TryStar", ast.Try))


def _guarded_name(test: ast.AST) -> str | None:
    if not isinstance(test, ast.Compare):
        return None
    if len(test.ops) != 1 or not isinstance(test.ops[0], ast.IsNot):
        return None
    if len(test.comparators) != 1:
        return None
    comparator = test.comparators[0]
    if not isinstance(comparator, ast.Constant) or comparator.value is not None:
        return None
    if not isinstance(test.left, ast.Name):
        return None
    return test.left.id


def _target_names(target: ast.AST) -> set[str]:
    return {
        node.id
        for node in ast.walk(target)
        if isinstance(node, ast.Name)
    }


def _deleted_names(statement: ast.Delete) -> set[str]:
    names: set[str] = set()
    for target in statement.targets:
        names |= _target_names(target)
    return names


def _bound_names(statement: ast.AST) -> set[str]:
    synthetic = ast.Module(body=[statement], type_ignores=[])
    names = set(bindings_map(synthetic))
    if isinstance(statement, ast.Delete):
        names |= _deleted_names(statement)
    return names


def _collect_block(
    statements: list[ast.stmt],
    guards: frozenset[str],
    out: list[tuple[ast.AST | None, frozenset[str]]],
) -> None:
    current = guards
    for statement in statements:
        _collect_statement(statement, current, out)
        current = current - _bound_names(statement)


def _collect_statement(
    statement: ast.stmt,
    guards: frozenset[str],
    out: list[tuple[ast.AST | None, frozenset[str]]],
) -> None:
    if isinstance(statement, ast.Return):
        out.append((statement.value, guards))
        return
    if isinstance(statement, ast.If):
        guard = _guarded_name(statement.test)
        body_guards = guards | {guard} if guard is not None else guards
        _collect_block(statement.body, body_guards, out)
        _collect_block(statement.orelse, guards, out)
        return
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        body_guards = guards - _bound_names(statement)
        _collect_block(statement.body, body_guards, out)
        return
    if isinstance(
        statement,
        (ast.For, ast.AsyncFor, ast.While, ast.Match, *_TRY_TYPES),
    ):
        nested = guards - _bound_names(statement)
        _collect_nested_returns(statement, nested, out)


def _collect_nested_returns(
    node: ast.AST,
    guards: frozenset[str],
    out: list[tuple[ast.AST | None, frozenset[str]]],
) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.stmt):
            _collect_statement(child, guards, out)
        elif isinstance(child, ast.AST):
            _collect_nested_returns(child, guards, out)


def _return_entries(
    fn: ast.AST,
) -> list[tuple[ast.AST | None, frozenset[str]]]:
    returns: list[tuple[ast.AST | None, frozenset[str]]] = []
    _collect_block(getattr(fn, "body", []), frozenset(), returns)
    return returns


def _return_key(symbol_value: Symbol) -> str | None:
    if symbol_value.kind != "function":
        return None
    if symbol_value.node is None:
        return None
    return f"{symbol_value.module}:{symbol_value.name}:{id(symbol_value.node)}"


def _block_returns(statements: list[ast.stmt]) -> bool:
    for statement in statements:
        if _statement_returns(statement):
            return True
    return False


def _statement_returns(statement: ast.stmt) -> bool:
    if isinstance(statement, (ast.Return, ast.Raise)):
        return True
    if isinstance(statement, ast.If):
        if not statement.orelse:
            return False
        if not _block_returns(statement.body):
            return False
        return _block_returns(statement.orelse)
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return _block_returns(statement.body)
    if isinstance(statement, _TRY_TYPES):
        return _try_statement_returns(statement)
    return False


def _try_statement_returns(statement: ast.AST) -> bool:
    finalbody = statement.finalbody  # type: ignore[attr-defined]
    if finalbody and _block_returns(finalbody):
        return True
    body = statement.body  # type: ignore[attr-defined]
    handlers = statement.handlers  # type: ignore[attr-defined]
    orelse = statement.orelse  # type: ignore[attr-defined]
    normal_ok = _block_returns(body)
    if not normal_ok and orelse:
        normal_ok = _block_returns(orelse)
    if not normal_ok:
        return False
    return all(_block_returns(handler.body) for handler in handlers)


class _ReturnValidator:
    """Check that a helper's return paths construct only exception objects."""

    def __init__(self, state: ScanState) -> None:
        self.state = state
        self._name_cache: dict[tuple[int, str, bool], bool] = {}
        self._maybe_cache: dict[str, bool] = {}
        self._depth = 0
        self._steps = 0
        self._limit_hit = False
        self._seen: set[str] = set()
        self._active: set[tuple[int, str]] = set()

    def returns_exceptions(
        self, symbol_value: Symbol, allow_none: bool = False
    ) -> bool:
        key = _return_key(symbol_value)
        if key is None:
            return False
        cached = self._cached_result(key, allow_none)
        if cached is not None:
            return cached
        return self._validate_key(key, symbol_value, allow_none)

    def _cached_result(self, key: str, allow_none: bool) -> bool | None:
        if allow_none:
            return self._maybe_cache.get(key)
        return self.state.exception_return_cache.get(key)

    def _store_result(
        self, key: str, result: bool, allow_none: bool
    ) -> None:
        if allow_none:
            self._maybe_cache[key] = result
            return
        self.state.exception_return_cache[key] = result

    def _validate_key(
        self, key: str, symbol_value: Symbol, allow_none: bool
    ) -> bool:
        if key in self._seen:
            return False
        self._seen.add(key)
        try:
            result = self._check_function(symbol_value, allow_none)
        finally:
            self._seen.discard(key)
        if not self._limit_hit:
            self._store_result(key, result, allow_none)
        return result

    def _check_function(
        self, symbol_value: Symbol, allow_none: bool
    ) -> bool:
        module = self.state.by_relative.get(symbol_value.module)
        fn = symbol_value.node
        if not self._supported_function(module, fn):
            return False
        returns = _return_entries(fn)
        if not _block_returns(fn.body):
            return False
        if not returns:
            return False
        scope = Scope(module=module, fn=fn, bindings=bindings_map(fn))
        return all(
            self._return_safe(scope, entry, allow_none)
            for entry in returns
        )

    def _supported_function(
        self, module: object, fn: ast.AST | None
    ) -> bool:
        if module is None:
            return False
        if not isinstance(fn, ast.FunctionDef):
            return False
        return not any(
            isinstance(node, (ast.Yield, ast.YieldFrom))
            for node in iter_scope_nodes(fn)
        )

    def _return_safe(
        self,
        scope: Scope,
        entry: tuple[ast.AST | None, frozenset[str]],
        allow_none: bool,
    ) -> bool:
        expr, guards = entry
        guarded = allow_none or (
            isinstance(expr, ast.Name) and expr.id in guards
        )
        return self._expr_safe(scope, expr, guarded)

    def _budget_exhausted(self) -> bool:
        if self._depth >= _RETURN_DEPTH_LIMIT:
            self._limit_hit = True
            return True
        if self._steps >= _RETURN_WORK_LIMIT:
            self._limit_hit = True
            return True
        return False

    def _expr_safe(
        self, scope: Scope, expr: ast.AST | None, allow_none: bool = False
    ) -> bool:
        if self._budget_exhausted():
            return False
        self._depth += 1
        self._steps += 1
        try:
            return self._expr_value(scope, expr, allow_none)
        finally:
            self._depth -= 1

    def _expr_value(
        self, scope: Scope, expr: ast.AST | None, allow_none: bool
    ) -> bool:
        if expr is None:
            return allow_none
        if isinstance(expr, ast.Constant):
            return allow_none and expr.value is None
        if isinstance(expr, ast.Call):
            return self._call_safe(scope, expr, allow_none)
        if isinstance(expr, ast.Name):
            return self._name_safe(scope, expr, allow_none)
        return False

    def _call_safe(
        self, scope: Scope, expr: ast.Call, allow_none: bool = False
    ) -> bool:
        callee = callee_symbol(self.state, scope, expr.func)
        if callee is None:
            return False
        if is_exception_symbol(self.state, callee):
            return True
        return self.returns_exceptions(callee, allow_none)

    def _entry_safe(
        self,
        scope: Scope,
        entry: tuple[ast.AST | None, str],
        allow_none: bool = False,
    ) -> bool:
        rhs, kind = entry
        if kind not in {"assign", "ann"} or rhs is None:
            return False
        return self._expr_safe(scope, rhs, allow_none)

    def _name_safe(
        self, scope: Scope, expr: ast.Name, allow_none: bool = False
    ) -> bool:
        active_key = (id(scope.fn), expr.id)
        if active_key in self._active:
            return False
        key = (id(scope.fn), expr.id, allow_none)
        cached = self._name_cache.get(key)
        if cached is not None:
            return cached
        entries = scope.bindings.get(expr.id, [])
        if not entries:
            return False
        self._active.add(active_key)
        try:
            result = all(
                self._entry_safe(scope, entry, allow_none)
                for entry in entries
            )
        finally:
            self._active.remove(active_key)
        self._name_cache[key] = result
        return result


def _helper_returns_exceptions(state: ScanState, symbol_value: Symbol) -> bool:
    return _ReturnValidator(state).returns_exceptions(symbol_value)
