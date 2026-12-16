"""Exception mutation checks."""

from __future__ import annotations

import ast

from .ast_utils import has_starred_element, mutation_attr, unparse
from .core_checks import _check_expr_list, _site, check_message_expr
from .models import EXCEPTION_ATTRS, ScanState, Scope
from .mutation_aliases import (
    _name_is_risky_alias,
    _receiver_is_exception_container,
)
from .mutation_bindings import _VALUE_BINDING_KINDS


def _check_dunder_setattr(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> None:
    args = node.args
    if _call_has_starred(node):
        _report_starred_mutation(state, scope, node, f"{name}:starred")
        return
    if len(args) >= 3:
        attr_arg, value = args[1], args[2]
    elif len(args) == 2:
        attr_arg, value = args[0], args[1]
    else:
        return
    if name == "__setattr__":
        _check_mutation_pair(state, scope, node, (attr_arg, value))
        return
    _check_delattr_arg(state, scope, node, attr_arg)


def _call_argument_values(node: ast.Call) -> list[ast.AST]:
    keywords = [kw.value for kw in node.keywords]
    return [*node.args, *keywords]


def check_mutation_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    site = _site(scope, node, "exception_mutation")
    _check_expr_list(state, scope, _call_argument_values(node), site)


def _check_mutation_value(
    state: ScanState, scope: Scope, node: ast.AST, value: ast.AST
) -> None:
    site = _site(scope, node, "exception_mutation")
    check_message_expr(state, scope, value, site)


def _check_mutation_pair(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    pair: tuple[ast.AST, ast.AST],
) -> None:
    attr_arg, value = pair
    if isinstance(attr_arg, ast.Constant):
        if not isinstance(attr_arg.value, str):
            _check_mutation_value(state, scope, node, value)
            return
        if attr_arg.value in _SETATTR_TARGET_ATTRS:
            _check_mutation_value(state, scope, node, value)
        return
    _check_mutation_value(state, scope, node, attr_arg)
    _check_mutation_value(state, scope, node, value)


def _call_has_starred(node: ast.Call) -> bool:
    return any(isinstance(arg, ast.Starred) for arg in node.args)


def _report_starred_mutation(
    state: ScanState, scope: Scope, node: ast.Call, detail: str
) -> None:
    site = _site(scope, node, "exception_mutation")
    state.report(site.violation(unparse(node)[:200], (detail,)))


def check_setattr(state: ScanState, scope: Scope, node: ast.Call) -> None:
    if _call_has_starred(node):
        _report_starred_mutation(state, scope, node, "setattr:starred")
        return
    if len(node.args) < 3:
        return
    _check_mutation_pair(state, scope, node, (node.args[1], node.args[2]))


def _report_delattr(
    state: ScanState, scope: Scope, node: ast.Call, detail: str
) -> None:
    site = _site(scope, node, "exception_mutation")
    state.report(site.violation(unparse(node)[:200], (detail,)))


def _check_delattr_arg(
    state: ScanState, scope: Scope, node: ast.Call, attr_arg: ast.AST
) -> None:
    if not isinstance(attr_arg, ast.Constant) or not isinstance(attr_arg.value, str):
        _report_delattr(state, scope, node, "delattr:dynamic")
        return
    if attr_arg.value in EXCEPTION_ATTRS:
        _report_delattr(state, scope, node, f"delattr:{attr_arg.value}")


def check_attribute_mutation_builtin(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> None:
    if name == "setattr":
        check_setattr(state, scope, node)
        return
    if _call_has_starred(node):
        _report_starred_mutation(state, scope, node, "delattr:starred")
        return
    if len(node.args) < 2:
        return
    _check_delattr_arg(state, scope, node, node.args[1])


def _node_position(node: ast.AST) -> tuple[int, int]:
    return (
        getattr(node, "lineno", -1),
        getattr(node, "col_offset", -1),
    )


def _has_prior_alias_binding(
    scope: Scope, node: ast.AST | None, name: str
) -> bool:
    if node is None:
        return False
    position = _node_position(node)
    for rhs, kind in scope.bindings.get(name, []):
        if rhs is None or kind not in _VALUE_BINDING_KINDS:
            continue
        if _node_position(rhs) < position:
            return True
    return False


def _name_target_is_sensitive(
    state: ScanState,
    scope: Scope,
    target: ast.Name,
    node: ast.AST | None,
) -> bool:
    if isinstance(node, ast.AugAssign):
        return _name_is_risky_alias(state, scope, target.id, set())
    if _has_prior_alias_binding(scope, node, target.id):
        return False
    return _name_is_risky_alias(state, scope, target.id, set())


def _is_sensitive_leaf(
    state: ScanState,
    scope: Scope,
    target: ast.AST,
    node: ast.AST | None = None,
) -> bool:
    if mutation_attr(target) is not None:
        return True
    if isinstance(target, ast.Subscript):
        return _receiver_is_exception_container(
            state, scope, target.value, set()
        )
    if not isinstance(target, ast.Name):
        return False
    return _name_target_is_sensitive(state, scope, target, node)


def _target_contains_sensitive(
    state: ScanState,
    scope: Scope,
    target: ast.AST,
    node: ast.AST | None = None,
) -> bool:
    if isinstance(target, ast.Starred):
        return _target_contains_sensitive(
            state, scope, target.value, node
        )
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(
            _target_contains_sensitive(state, scope, element, node)
            for element in target.elts
        )
    return _is_sensitive_leaf(state, scope, target, node)


class _TargetValueChecker:
    def __init__(self, state: ScanState, scope: Scope, node: ast.AST) -> None:
        self.state = state
        self.scope = scope
        self.node = node

    def check(self, target: ast.AST, value: ast.AST) -> bool:
        if isinstance(target, ast.Starred):
            return self.check(target.value, value)
        if isinstance(target, (ast.Tuple, ast.List)):
            return self._check_sequence(target, value)
        return self._check_leaf(target, value)

    def _can_pair(self, target: ast.Tuple | ast.List, value: ast.AST) -> bool:
        if not isinstance(value, (ast.Tuple, ast.List)):
            return False
        if has_starred_element(target) or has_starred_element(value):
            return False
        return len(target.elts) == len(value.elts)

    def check_iterable(self, target: ast.AST, iterable: ast.AST) -> None:
        if isinstance(iterable, (ast.List, ast.Tuple)) and not has_starred_element(
            iterable
        ):
            for element in iterable.elts:
                self.check(target, element)
            return
        _check_mutation_value(self.state, self.scope, self.node, iterable)

    def _check_sequence(
        self, target: ast.Tuple | ast.List, value: ast.AST
    ) -> bool:
        if not self._can_pair(target, value):
            return self._check_unpaired(target, value)
        handles = [
            self.check(item_target, item_value)
            for item_target, item_value in zip(
                target.elts, value.elts, strict=True  # type: ignore[arg-type]
            )
        ]
        return any(handles)

    def _check_unpaired(
        self, target: ast.Tuple | ast.List, value: ast.AST
    ) -> bool:
        if not _target_contains_sensitive(
            self.state, self.scope, target, self.node
        ):
            return False
        _check_mutation_value(self.state, self.scope, self.node, value)
        return True

    def _check_leaf(self, target: ast.AST, value: ast.AST) -> bool:
        if not _is_sensitive_leaf(
            self.state, self.scope, target, self.node
        ):
            return False
        _check_mutation_value(self.state, self.scope, self.node, value)
        return True


def _dedupe_violations(state: ScanState, start: int) -> None:
    added = state.violations[start:]
    del state.violations[start:]
    seen: set[tuple] = set()
    for violation in added:
        key = (
            violation.file,
            violation.line,
            violation.kind,
            violation.function,
            violation.message_expr,
            violation.unresolved,
        )
        if key not in seen:
            seen.add(key)
            state.violations.append(violation)


def _augmented_attribute_is_sensitive(
    state: ScanState,
    scope: Scope,
    node: ast.Assign | ast.AnnAssign | ast.AugAssign,
    target: ast.AST,
) -> bool:
    if not isinstance(node, ast.AugAssign):
        return False
    if not isinstance(target, ast.Attribute):
        return False
    return _receiver_is_exception_container(
        state, scope, target, set()
    )


def check_mutation_assignment(
    state: ScanState,
    scope: Scope,
    node: ast.Assign | ast.AnnAssign | ast.AugAssign,
) -> None:
    value = node.value
    if value is None:
        return
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    checker = _TargetValueChecker(state, scope, node)
    start = len(state.violations)
    for target in targets:
        if _augmented_attribute_is_sensitive(
            state, scope, node, target
        ):
            _check_mutation_value(state, scope, node, value)
        checker.check(target, value)
    _dedupe_violations(state, start)


def check_mutation_for(
    state: ScanState,
    scope: Scope,
    node: ast.For | ast.AsyncFor,
) -> None:
    if not _target_contains_sensitive(
        state, scope, node.target, node
    ):
        return
    checker = _TargetValueChecker(state, scope, node)
    checker.check_iterable(node.target, node.iter)


def check_mutation_with(
    state: ScanState,
    scope: Scope,
    node: ast.With | ast.AsyncWith,
) -> None:
    for item in node.items:
        if item.optional_vars is None:
            continue
        if isinstance(item.optional_vars, ast.Name):
            continue
        if _target_contains_sensitive(
            state, scope, item.optional_vars, node
        ):
            _check_mutation_value(
                state, scope, item.optional_vars, item.context_expr
            )


def check_mutation_comprehension(
    state: ScanState, scope: Scope, node: ast.comprehension
) -> None:
    if isinstance(node.target, ast.Name):
        return
    if not _target_contains_sensitive(
        state, scope, node.target, node
    ):
        return
    checker = _TargetValueChecker(state, scope, node)
    checker.check_iterable(node.target, node.iter)


_SETATTR_TARGET_ATTRS = EXCEPTION_ATTRS | {"message"}

