"""Shared expression-check helpers."""

from __future__ import annotations

import ast

from .ast_utils import (
    unparse,
)
from .expressions import evaluate
from .models import ScanState, Scope, Site


def _site(scope: Scope, node: ast.AST, kind: str) -> Site:
    function = (
        getattr(scope.fn, "name", "<lambda>")
        if scope.fn is not None
        else "<module>"
    )
    line = getattr(node, "lineno", 0)
    return Site(scope.module.relative, line, kind, function)


def check_message_expr(
    state: ScanState,
    scope: Scope,
    expr: ast.AST,
    site: Site,
) -> None:
    state.sites += 1
    unresolved = evaluate(state, scope, expr)
    if unresolved:
        state.report(site.violation(unparse(expr)[:200], tuple(sorted(unresolved))))


def _check_expr_list(
    state: ScanState,
    scope: Scope,
    expressions: list[ast.AST],
    site: Site,
) -> None:
    for expr in expressions:
        check_message_expr(state, scope, expr, site)


def _all_constructor_args(node: ast.Call) -> list[ast.AST]:
    return [*node.args, *(kw.value for kw in node.keywords)]

