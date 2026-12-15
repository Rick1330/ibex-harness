"""Raise-site and helper-return checks."""

from __future__ import annotations

import ast

from .ast_utils import (
    function_params,
    unparse,
)
from .contracts import is_exception_symbol
from .core_checks import _site
from .helper_returns import _helper_returns_exceptions
from .models import (
    ScanState,
    Scope,
)
from .resolver import (
    callee_symbol,
)


def _binding_is_safe_exception(
    state: ScanState,
    scope: Scope,
    rhs: ast.AST,
    kind: str,
) -> bool:
    if kind not in {"assign", "ann"}:
        return False
    if isinstance(rhs, ast.Call):
        callee = callee_symbol(state, scope, rhs.func)
        if callee is None:
            return False
        if is_exception_symbol(state, callee):
            return True
        return _helper_returns_exceptions(state, callee)
    if not isinstance(rhs, ast.Name):
        return False
    return any(
        other_kind == "except" for _, other_kind in scope.bindings.get(rhs.id, [])
    )


def _check_raise_call(
    state: ScanState, scope: Scope, node: ast.Raise
) -> None:
    assert isinstance(node.exc, ast.Call)
    func = node.exc.func
    if not isinstance(func, (ast.Name, ast.Attribute)):
        site = _site(scope, node, "raise_unknown_call")
        detail = f"raise_call:{unparse(func)[:80]}"
        state.report(site.violation(unparse(node.exc)[:200], (detail,)))
        return
    symbol_value = callee_symbol(state, scope, func)
    if is_exception_symbol(state, symbol_value):
        return
    if symbol_value is not None and _helper_returns_exceptions(state, symbol_value):
        return
    fname = func.id if isinstance(func, ast.Name) else func.attr
    site = _site(scope, node, "raise_unknown_call")
    state.report(
        site.violation(unparse(node.exc)[:200], (f"raise_call:{fname}",))
    )


def _check_raise_entries(
    state: ScanState, scope: Scope, entries: list[tuple[ast.AST | None, str]]
) -> bool:
    for rhs, kind in entries:
        if kind == "except":
            continue
        if rhs is None:
            return False
        if not _binding_is_safe_exception(state, scope, rhs, kind):
            return False
    return True


def _check_raise_name(
    state: ScanState, scope: Scope, node: ast.Raise
) -> None:
    assert isinstance(node.exc, ast.Name)
    name = node.exc.id
    entries = scope.bindings.get(name, [])
    if not entries:
        if scope.fn is not None and name in function_params(scope.fn):
            return
        site = _site(scope, node, "raise_unresolved_exception")
        state.report(site.violation(unparse(node.exc), (f"raise_name:{name}",)))
        return
    if _check_raise_entries(state, scope, entries):
        return
    site = _site(scope, node, "raise_unresolved_exception")
    state.report(site.violation(unparse(node.exc), (f"raise_name:{name}",)))


def check_raise(state: ScanState, scope: Scope, node: ast.Raise) -> None:
    if node.exc is None:
        return
    if isinstance(node.exc, ast.Call):
        _check_raise_call(state, scope, node)
        return
    if isinstance(node.exc, ast.Name):
        _check_raise_name(state, scope, node)
        return
    site = _site(scope, node, "raise_unknown_expression")
    detail = f"raise_expr:{type(node.exc).__name__}"
    state.report(site.violation(unparse(node.exc)[:200], (detail,)))
