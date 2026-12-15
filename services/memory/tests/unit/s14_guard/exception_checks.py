"""Exception constructor and HTTP detail checks."""

from __future__ import annotations

import ast

from .ast_utils import (
    detail_leaves,
    unparse,
)
from .contracts import (
    class_contract,
)
from .core_checks import _all_constructor_args, _check_expr_list, _site, check_message_expr
from .models import (
    HTTP_CONFIG_KEYWORDS,
    ExceptionContract,
    ScanState,
    Scope,
    Symbol,
)


def _report_unresolved_contract(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    name: str,
) -> None:
    site = _site(scope, node, "exception_contract")
    expr = unparse(node)[:200]
    state.report(site.violation(expr, (f"unresolved_contract:{name}",)))


_HTTP_EXCEPTION_MODULES = ("fastapi", "starlette")


def _is_framework_http_exception(symbol_value: Symbol) -> bool:
    if symbol_value.kind != "external":
        return False
    if symbol_value.name != "HTTPException":
        return False
    module = symbol_value.external_module or ""
    return any(
        module == prefix or module.startswith(prefix + ".")
        for prefix in _HTTP_EXCEPTION_MODULES
    )


def _check_external_exception(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    symbol_value: Symbol,
) -> None:
    if _is_framework_http_exception(symbol_value):
        check_http_exception(state, scope, node)
        return
    site = _site(scope, node, "exception_call")
    _check_expr_list(state, scope, _all_constructor_args(node), site)


def _check_positional_args(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    contract: ExceptionContract,
) -> None:
    site = _site(scope, node, "exception_call")
    order = contract.param_order
    for index, arg in enumerate(node.args):
        if isinstance(arg, ast.Starred):
            check_message_expr(state, scope, arg, site)
            continue
        name = order[index] if index < len(order) else None
        if name in contract.message_params or name is None:
            check_message_expr(state, scope, arg, site)


def _check_keyword_args(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    contract: ExceptionContract,
) -> None:
    site = _site(scope, node, "exception_call")
    for kw in node.keywords:
        if kw.arg is None:
            check_message_expr(state, scope, kw.value, site)
            continue
        known = kw.arg in contract.param_order or kw.arg in contract.keyword_params
        if kw.arg in contract.message_params or not known:
            check_message_expr(state, scope, kw.value, site)


def _check_contract_args(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    contract: ExceptionContract,
) -> None:
    _check_positional_args(state, scope, node, contract)
    _check_keyword_args(state, scope, node, contract)


def check_exception_call(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    symbol_value: Symbol,
) -> None:
    if symbol_value.kind == "external":
        _check_external_exception(state, scope, node, symbol_value)
        return
    contract = class_contract(state, symbol_value.module, symbol_value.name)
    if contract is None:
        _report_unresolved_contract(state, scope, node, symbol_value.name)
        return
    if contract.class_message and not contract.message_params:
        site = _site(scope, node, "exception_call")
        _check_expr_list(state, scope, _all_constructor_args(node), site)
        return
    if not contract.message_params:
        return
    _check_contract_args(state, scope, node, contract)


def _check_detail_arg(
    state: ScanState, scope: Scope, node: ast.Call, arg: ast.AST
) -> None:
    site = _site(scope, node, "http_detail_leaf")
    _check_expr_list(state, scope, detail_leaves(arg), site)


def _check_http_keyword(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    kw: ast.keyword,
) -> None:
    if kw.arg in HTTP_CONFIG_KEYWORDS:
        return
    if kw.arg == "detail":
        _check_detail_arg(state, scope, node, kw.value)
        return
    site = _site(scope, node, "http_exception_kwarg")
    check_message_expr(state, scope, kw.value, site)


def _check_starred_http_args(
    state: ScanState, scope: Scope, node: ast.Call
) -> None:
    site = _site(scope, node, "http_exception_kwarg")
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            check_message_expr(state, scope, arg, site)


def check_http_exception(state: ScanState, scope: Scope, node: ast.Call) -> None:
    _check_starred_http_args(state, scope, node)
    if len(node.args) > 1 and not isinstance(node.args[1], ast.Starred):
        _check_detail_arg(state, scope, node, node.args[1])
    for kw in node.keywords:
        _check_http_keyword(state, scope, node, kw)

