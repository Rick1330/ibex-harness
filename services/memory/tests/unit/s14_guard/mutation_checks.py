"""Exception mutation checks."""

from __future__ import annotations

import ast

from .ast_utils import (
    getattr_call_attr,
    has_starred_element,
    is_import_builtins_call,
    is_vars_call,
    mutation_attr,
    unparse,
)
from .core_checks import _check_expr_list, _site, check_message_expr
from .models import (
    BUILTIN_MODULE,
    CONTAINER_ATTRS,
    EXCEPTION_ATTRS,
    MUTATING_METHODS,
    ScanState,
    Scope,
    Symbol,
)
from .resolver import (
    local_from_import,
    module_path,
    shadowed_name,
    symbol,
)


def _is_builtin_mutation_symbol(symbol_value: Symbol) -> bool:
    if symbol_value.kind != "external":
        return False
    if symbol_value.external_module != BUILTIN_MODULE:
        return False
    return symbol_value.name in {"setattr", "delattr"}


def _binding_entries(scope: Scope, name: str):
    for rhs, kind in scope.bindings.get(name, []):
        if kind not in {"assign", "ann"} or rhs is None:
            continue
        yield rhs


def _find_binding(
    scope: Scope,
    name: str,
    probe,
    seen: set[str] | None = None,
):
    if seen is None:
        seen = set()
    if name in seen:
        return None
    seen.add(name)
    for rhs in _binding_entries(scope, name):
        result = probe(rhs, seen)
        if result is not None:
            return result
    return None


def _attr_is_sensitive_alias(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> bool:
    if expr.attr in CONTAINER_ATTRS:
        return True
    if expr.attr in MUTATING_METHODS:
        return _receiver_is_exception_container(state, scope, expr.value)
    return False


def _call_is_sensitive_alias(
    state: ScanState, scope: Scope, expr: ast.Call, seen: set[str]
) -> bool:
    if is_vars_call(expr):
        return True
    attr = getattr_call_attr(expr)
    if attr is not None and attr in CONTAINER_ATTRS:
        return True
    if isinstance(expr.func, ast.Attribute):
        if expr.func.attr not in {"get", "setdefault", "copy", "values", "items"}:
            return False
        return _expr_is_sensitive_alias(state, scope, expr.func.value, seen)
    return False


def _subscript_is_sensitive_alias(expr: ast.Subscript) -> bool:
    if not isinstance(expr.slice, ast.Constant):
        return False
    if not isinstance(expr.slice.value, str):
        return False
    return expr.slice.value in CONTAINER_ATTRS


def _expr_is_sensitive_alias(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Attribute):
        return _attr_is_sensitive_alias(state, scope, expr)
    if isinstance(expr, ast.Call):
        return _call_is_sensitive_alias(state, scope, expr, seen)
    if isinstance(expr, ast.Subscript):
        return _subscript_is_sensitive_alias(expr)
    if isinstance(expr, ast.Name):
        return _name_is_sensitive_alias(state, scope, expr.id, seen)
    return False


def _name_is_sensitive_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    def probe(rhs: ast.AST, nested_seen: set[str]) -> bool | None:
        return (
            True
            if _expr_is_sensitive_alias(state, scope, rhs, nested_seen)
            else None
        )

    return _find_binding(scope, name, probe, seen) is not None


def _attr_is_mutation_method(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> bool:
    if expr.attr == "add_note":
        return True
    if expr.attr in MUTATING_METHODS:
        return _receiver_is_exception_container(state, scope, expr.value)
    return False


def _expr_is_mutation_method(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> bool:
    if isinstance(expr, ast.Attribute):
        return _attr_is_mutation_method(state, scope, expr)
    if isinstance(expr, ast.Name):
        return _name_is_mutation_method_alias(state, scope, expr.id, seen)
    return False


def _name_is_mutation_method_alias(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    def probe(rhs: ast.AST, nested_seen: set[str]) -> bool | None:
        return (
            True
            if _expr_is_mutation_method(state, scope, rhs, nested_seen)
            else None
        )

    return _find_binding(scope, name, probe, seen) is not None


_TRACKED_BUILTINS = {"setattr", "delattr", "getattr", "vars"}


def _module_builtin_name(
    state: ScanState, scope: Scope, name: str
) -> str | None:
    resolved = symbol(state, scope.module, name)
    if resolved is None:
        return None
    if resolved.kind != "external":
        return None
    if resolved.external_module != BUILTIN_MODULE:
        return None
    if resolved.name not in _TRACKED_BUILTINS:
        return None
    return resolved.name


def _name_resolves_builtin(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> str | None:
    local = local_from_import(scope, name)
    if local is not None and local[0] == BUILTIN_MODULE:
        return local[1]
    if name in _TRACKED_BUILTINS and not shadowed_name(scope, name):
        return name
    resolved = _find_binding(
        scope,
        name,
        lambda rhs, nested: _expr_resolves_builtin(state, scope, rhs, nested),
        seen,
    )
    if resolved is not None:
        return resolved
    return _module_builtin_name(state, scope, name)


def _name_mutation_builtin(
    state: ScanState, scope: Scope, expr: ast.Name, seen: set[str]
) -> str | None:
    resolved = _name_resolves_builtin(state, scope, expr.id, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None


def _attribute_builtin_name(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> str | None:
    if expr.attr not in _TRACKED_BUILTINS:
        return None
    if module_path(state, scope, expr.value) in {BUILTIN_MODULE, "operator"}:
        return expr.attr
    if is_import_builtins_call(expr.value):
        return expr.attr
    return None


def _call_builtin_name(
    state: ScanState, scope: Scope, expr: ast.Call
) -> str | None:
    attr = getattr_call_attr(expr)
    if attr not in _TRACKED_BUILTINS:
        return None
    if len(expr.args) < 1:
        return None
    first = expr.args[0]
    if module_path(state, scope, first) in {BUILTIN_MODULE, "operator"}:
        return attr
    if is_import_builtins_call(first):
        return attr
    return None


def _expr_resolves_builtin(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> str | None:
    if isinstance(expr, ast.Name):
        return _name_resolves_builtin(state, scope, expr.id, seen)
    if isinstance(expr, ast.Attribute):
        return _attribute_builtin_name(state, scope, expr)
    if isinstance(expr, ast.Call):
        return _call_builtin_name(state, scope, expr)
    return None


def _expr_is_mutation_builtin(
    state: ScanState, scope: Scope, expr: ast.AST, seen: set[str]
) -> str | None:
    resolved = _expr_resolves_builtin(state, scope, expr, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None


def _name_is_mutation_builtin(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> str | None:
    resolved = _name_resolves_builtin(state, scope, name, seen)
    if resolved in {"setattr", "delattr"}:
        return resolved
    return None


def _call_getattr_attr_is_sensitive(call: ast.Call) -> bool:
    if len(call.args) != 2 or call.keywords:
        return False
    attr = call.args[1]
    if not isinstance(attr, ast.Constant) or not isinstance(attr.value, str):
        return False
    return attr.value in CONTAINER_ATTRS


def _call_receiver_is_container(
    state: ScanState, scope: Scope, call: ast.Call
) -> bool:
    attr = getattr_call_attr(call)
    if attr is not None and attr in CONTAINER_ATTRS:
        return True
    if isinstance(call.func, ast.Attribute):
        return _receiver_is_exception_container(state, scope, call.func.value)
    if isinstance(call.func, ast.Name):
        builtin = _name_resolves_builtin(state, scope, call.func.id, set())
        if builtin == "vars":
            return True
        if builtin == "getattr":
            return _call_getattr_attr_is_sensitive(call)
    return False


def _subscript_receiver_is_container(subscript: ast.Subscript) -> bool:
    if is_vars_call(subscript.value):
        return True
    return (
        isinstance(subscript.value, ast.Attribute)
        and subscript.value.attr in CONTAINER_ATTRS
    )


def _receiver_is_exception_container(
    state: ScanState, scope: Scope, receiver: ast.AST
) -> bool:
    if is_vars_call(receiver):
        return True
    if isinstance(receiver, ast.Call):
        return _call_receiver_is_container(state, scope, receiver)
    if isinstance(receiver, ast.Subscript):
        return _subscript_receiver_is_container(receiver)
    if isinstance(receiver, ast.Attribute):
        return receiver.attr in CONTAINER_ATTRS
    if isinstance(receiver, ast.Name):
        return _name_is_sensitive_alias(state, scope, receiver.id, set())
    return False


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


def _is_sensitive_leaf(
    state: ScanState, scope: Scope, target: ast.AST
) -> bool:
    if mutation_attr(target) is not None:
        return True
    if not isinstance(target, ast.Name):
        return False
    return _name_is_sensitive_alias(state, scope, target.id, set())


def _target_contains_sensitive(
    state: ScanState, scope: Scope, target: ast.AST
) -> bool:
    if isinstance(target, ast.Starred):
        return _target_contains_sensitive(state, scope, target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(
            _target_contains_sensitive(state, scope, element)
            for element in target.elts
        )
    return _is_sensitive_leaf(state, scope, target)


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
        if not _target_contains_sensitive(self.state, self.scope, target):
            return False
        _check_mutation_value(self.state, self.scope, self.node, value)
        return True

    def _check_leaf(self, target: ast.AST, value: ast.AST) -> bool:
        if not _is_sensitive_leaf(self.state, self.scope, target):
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
        checker.check(target, value)
    _dedupe_violations(state, start)


def check_mutation_for(
    state: ScanState,
    scope: Scope,
    node: ast.For | ast.AsyncFor,
) -> None:
    if not _target_contains_sensitive(state, scope, node.target):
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
        if _target_contains_sensitive(state, scope, item.optional_vars):
            _check_mutation_value(state, scope, item.optional_vars, item.context_expr)


def check_mutation_comprehension(
    state: ScanState, scope: Scope, node: ast.comprehension
) -> None:
    if not _target_contains_sensitive(state, scope, node.target):
        return
    checker = _TargetValueChecker(state, scope, node)
    checker.check_iterable(node.target, node.iter)


_SETATTR_TARGET_ATTRS = EXCEPTION_ATTRS | {"message"}

