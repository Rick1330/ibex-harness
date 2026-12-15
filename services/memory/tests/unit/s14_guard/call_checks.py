"""Call, attribute and constructor reinitialization checks."""

from __future__ import annotations

import ast

from .ast_utils import (
    getattr_call_attr,
    is_import_builtins_call,
    unparse,
)
from .contracts import (
    is_exception_symbol,
    is_verified_own_init_base_call,
)
from .core_checks import (
    _all_constructor_args,
    _check_expr_list,
    _site,
)
from .exception_checks import check_exception_call
from .models import (
    BUILTIN_MODULE,
    MUTATING_METHODS,
    ScanState,
    Scope,
    Symbol,
)
from .mutation_checks import (
    _check_delattr_arg,
    _check_dunder_setattr,
    _check_mutation_pair,
    _expr_is_mutation_builtin,
    _expr_is_sensitive_alias,
    _is_builtin_mutation_symbol,
    _name_is_mutation_builtin,
    _name_is_mutation_method_alias,
    _receiver_is_exception_container,
    _report_starred_mutation,
    check_attribute_mutation_builtin,
    check_mutation_call,
    check_setattr,
)
from .resolver import (
    builtin_available,
    callee_symbol,
    module_path,
)


def _check_direct_mutation_name(
    state: ScanState, scope: Scope, node: ast.Call, fname: str
) -> bool:
    if fname not in {"setattr", "delattr"}:
        return False
    if fname == "setattr":
        check_setattr(state, scope, node)
    else:
        check_attribute_mutation_builtin(state, scope, node, fname)
    return True


def _report_unresolved_local_call(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> None:
    site = _site(scope, node, "unresolved_local_call")
    state.report(
        site.violation(unparse(node)[:200], (f"local_call:{name}",))
    )


def _check_unresolved_name_call(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> None:
    partial = _name_partial_mutation(state, scope, name, set())
    if partial is not None:
        _check_partial_invocation(state, scope, node, partial)
        return
    mutation_name = _name_is_mutation_builtin(state, scope, name, set())
    if mutation_name is not None:
        check_attribute_mutation_builtin(state, scope, node, mutation_name)
        return
    if _name_is_mutation_method_alias(state, scope, name, set()):
        check_mutation_call(state, scope, node)
        return
    if scope.bindings.get(name):
        _report_unresolved_local_call(state, scope, node, name)


def _check_name_symbol_call(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    symbol_value: Symbol | None,
) -> None:
    if symbol_value is None:
        assert isinstance(node.func, ast.Name)
        _check_unresolved_name_call(state, scope, node, node.func.id)
        return
    if _is_builtin_mutation_symbol(symbol_value):
        check_attribute_mutation_builtin(state, scope, node, symbol_value.name)
        return
    if is_exception_symbol(state, symbol_value):
        check_exception_call(state, scope, node, symbol_value)


def check_name_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    assert isinstance(node.func, ast.Name)
    fname = node.func.id
    if _check_direct_mutation_name(state, scope, node, fname):
        return
    symbol_value = callee_symbol(state, scope, node.func)
    _check_name_symbol_call(state, scope, node, symbol_value)


def _rhs_is_exception_instance(
    state: ScanState, scope: Scope, rhs: ast.AST, seen: set[str]
) -> bool:
    if isinstance(rhs, ast.Name):
        return _name_is_exception_instance(state, scope, rhs.id, seen)
    if not isinstance(rhs, ast.Call):
        return False
    callee = callee_symbol(state, scope, rhs.func)
    if callee is None:
        return False
    return bool(is_exception_symbol(state, callee))


def _binding_is_exception_instance(
    state: ScanState,
    scope: Scope,
    entry: tuple[ast.AST | None, str],
    seen: set[str],
) -> bool:
    rhs, kind = entry
    if kind == "except":
        return True
    if kind not in {"assign", "ann"} or rhs is None:
        return False
    return _rhs_is_exception_instance(state, scope, rhs, seen)


def _name_is_exception_instance(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> bool:
    if seen is None:
        seen = set()
    if name in seen:
        return False
    seen.add(name)
    for entry in scope.bindings.get(name, []):
        if _binding_is_exception_instance(state, scope, entry, seen):
            return True
    return False


def _fn_is_init(fn: ast.AST | None) -> bool:
    if fn is None:
        return False
    return getattr(fn, "name", None) == "__init__"


def _first_arg_is_self(node: ast.Call) -> bool:
    if not node.args:
        return False
    if not isinstance(node.args[0], ast.Name):
        return False
    return node.args[0].id == "self"


def _is_verified_init_self_base_call(
    state: ScanState, scope: Scope, node: ast.Call, receiver_symbol: Symbol
) -> bool:
    if not _fn_is_init(scope.fn):
        return False
    if not _first_arg_is_self(node):
        return False
    if not is_exception_symbol(state, receiver_symbol):
        return False
    return is_verified_own_init_base_call(state, scope.module, scope.fn, node)


def _is_super_call_receiver(receiver: ast.AST) -> bool:
    if not isinstance(receiver, ast.Call):
        return False
    if not isinstance(receiver.func, ast.Name):
        return False
    return receiver.func.id == "super"


def _check_class_reinit(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    receiver_symbol: Symbol,
) -> None:
    if _is_verified_init_self_base_call(state, scope, node, receiver_symbol):
        return
    values = [*node.args[1:], *(kw.value for kw in node.keywords)]
    site = _site(scope, node, "exception_call")
    _check_expr_list(state, scope, values, site)


def _check_bound_reinit(state: ScanState, scope: Scope, node: ast.Call) -> None:
    site = _site(scope, node, "exception_call")
    _check_expr_list(state, scope, _all_constructor_args(node), site)


def _report_unresolved_init(
    state: ScanState, scope: Scope, node: ast.Call
) -> None:
    site = _site(scope, node, "unresolved_init_call")
    state.report(site.violation(unparse(node)[:200], ("init_call",)))


def _check_super_init_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    if not builtin_available(scope, "super"):
        site = _site(scope, node, "exception_call")
        state.report(site.violation(unparse(node)[:200], ("call-shadowed:super",)))
        return
    if is_verified_own_init_base_call(state, scope.module, scope.fn, node):
        return
    site = _site(scope, node, "exception_call")
    _check_expr_list(state, scope, _all_constructor_args(node), site)


def _check_init_attribute(state: ScanState, scope: Scope, node: ast.Call) -> None:
    receiver = node.func.value  # type: ignore[union-attr]
    if _is_super_call_receiver(receiver):
        _check_super_init_call(state, scope, node)
        return
    receiver_symbol = callee_symbol(state, scope, receiver)
    if receiver_symbol is not None and is_exception_symbol(state, receiver_symbol):
        _check_class_reinit(state, scope, node, receiver_symbol)
        return
    if isinstance(receiver, ast.Name) and _name_is_exception_instance(
        state, scope, receiver.id
    ):
        _check_bound_reinit(state, scope, node)
        return
    _report_unresolved_init(state, scope, node)


def _check_new_attribute(state: ScanState, scope: Scope, node: ast.Call) -> None:
    values = [*node.args[1:], *(kw.value for kw in node.keywords)]
    site = _site(scope, node, "exception_call")
    _check_expr_list(state, scope, values, site)


def _handle_builtin_attribute(
    state: ScanState, scope: Scope, node: ast.Call, fname: str
) -> bool:
    if fname == "__init__":
        _check_init_attribute(state, scope, node)
        return True
    if fname == "__new__":
        _check_new_attribute(state, scope, node)
        return True
    if fname in {"__setattr__", "__delattr__"}:
        _check_dunder_setattr(state, scope, node, fname)
        return True
    if fname not in {"setattr", "delattr"}:
        return False
    receiver = node.func.value  # type: ignore[union-attr]
    if module_path(state, scope, receiver) in {BUILTIN_MODULE, "operator"} or is_import_builtins_call(receiver):
        check_attribute_mutation_builtin(state, scope, node, fname)
    return True


def _handle_mutation_attribute(
    state: ScanState, scope: Scope, node: ast.Call, fname: str
) -> bool:
    if fname in {"add_note", "__setstate__"}:
        check_mutation_call(state, scope, node)
        return True
    if fname not in MUTATING_METHODS:
        return False
    receiver = node.func.value  # type: ignore[union-attr]
    if not _receiver_is_exception_container(state, scope, receiver):
        return False
    check_mutation_call(state, scope, node)
    return True


def _handle_unbound_container_method(
    state: ScanState, scope: Scope, node: ast.Call, fname: str
) -> bool:
    if fname not in MUTATING_METHODS:
        return False
    receiver = node.func.value  # type: ignore[union-attr]
    if not isinstance(receiver, ast.Name):
        return False
    if receiver.id not in {"dict", "list", "set"}:
        return False
    if not node.args:
        return False
    if not _receiver_is_exception_container(state, scope, node.args[0]):
        return False
    check_mutation_call(state, scope, node)
    return True


def check_attribute_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    assert isinstance(node.func, ast.Attribute)
    fname = node.func.attr
    if _handle_builtin_attribute(state, scope, node, fname):
        return
    if _handle_unbound_container_method(state, scope, node, fname):
        return
    if _handle_mutation_attribute(state, scope, node, fname):
        return
    symbol_value = callee_symbol(state, scope, node.func)
    if symbol_value is not None and is_exception_symbol(state, symbol_value):
        check_exception_call(state, scope, node, symbol_value)


def _getattr_target(node: ast.Call) -> tuple[ast.AST, str] | None:
    attr = getattr_call_attr(node)
    if attr is None:
        return None
    return node.args[0], attr


def _report_dynamic_call(
    state: ScanState, scope: Scope, node: ast.Call, detail: str
) -> None:
    site = _site(scope, node, "dynamic_call")
    state.report(site.violation(unparse(node)[:200], (detail,)))


def _check_getattr_call(state: ScanState, scope: Scope, node: ast.Call) -> bool:
    target = _getattr_target(node.func)  # type: ignore[arg-type]
    if target is None:
        return False
    receiver, name = target
    path = module_path(state, scope, receiver)
    if path is None:
        _report_dynamic_call(state, scope, node, f"getattr:{name}")
        return True
    if path == BUILTIN_MODULE and name in {"setattr", "delattr"}:
        check_attribute_mutation_builtin(state, scope, node, name)
        return True
    target_symbol = Symbol("external", path, name, external_module=path)
    if is_exception_symbol(state, target_symbol):
        check_exception_call(state, scope, node, target_symbol)
        return True
    _report_dynamic_call(state, scope, node, f"getattr:{path}.{name}")
    return True


def _is_partial_callee(func: ast.AST) -> bool:
    if isinstance(func, ast.Attribute):
        return func.attr == "partial"
    return isinstance(func, ast.Name) and func.id == "partial"


def _partial_mutation_call(
    state: ScanState, scope: Scope, inner: ast.Call
) -> tuple[str, list[ast.AST]] | None:
    if not _is_partial_callee(inner.func):
        return None
    if not inner.args or isinstance(inner.args[0], ast.Starred):
        return None
    mutation = _expr_is_mutation_builtin(state, scope, inner.args[0], set())
    if mutation is None:
        return None
    return mutation, list(inner.args[1:])


def _check_partial_invocation(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    parsed: tuple[str, list[ast.AST]],
) -> None:
    name, bound = parsed
    args = [*bound, *node.args]
    if any(isinstance(arg, ast.Starred) for arg in args):
        _report_starred_mutation(state, scope, node, f"{name}:partial-starred")
        return
    if name == "setattr":
        if len(args) >= 3:
            _check_mutation_pair(state, scope, node, (args[1], args[2]))
        return
    if len(args) >= 2:
        _check_delattr_arg(state, scope, node, args[1])


def _partial_from_entry(
    state: ScanState,
    scope: Scope,
    entry: tuple[ast.AST | None, str],
    seen: set[str],
) -> tuple[str, list[ast.AST]] | None:
    rhs, kind = entry
    if kind not in {"assign", "ann"} or rhs is None:
        return None
    if isinstance(rhs, ast.Call):
        return _partial_mutation_call(state, scope, rhs)
    if isinstance(rhs, ast.Name):
        return _name_partial_mutation(state, scope, rhs.id, seen)
    return None


def _name_partial_mutation(
    state: ScanState, scope: Scope, name: str, seen: set[str] | None = None
) -> tuple[str, list[ast.AST]] | None:
    if seen is None:
        seen = set()
    if name in seen:
        return None
    seen.add(name)
    for entry in scope.bindings.get(name, []):
        parsed = _partial_from_entry(state, scope, entry, seen)
        if parsed is not None:
            return parsed
    return None


def _check_partial_call(state: ScanState, scope: Scope, node: ast.Call) -> bool:
    assert isinstance(node.func, ast.Call)
    parsed = _partial_mutation_call(state, scope, node.func)
    if parsed is None:
        return False
    _check_partial_invocation(state, scope, node, parsed)
    return True


def _check_container_escape(state: ScanState, scope: Scope, node: ast.Call) -> None:
    expressions = [*node.args, *(kw.value for kw in node.keywords)]
    for expr in expressions:
        value = expr.value if isinstance(expr, ast.Starred) else expr
        if not _expr_is_sensitive_alias(state, scope, value, set()):
            continue
        site = _site(scope, node, "exception_mutation")
        state.report(
            site.violation(unparse(value)[:200], ("container_escape",))
        )


def _is_dynamic_eval_call(inner: ast.Call) -> bool:
    if not isinstance(inner.func, ast.Name):
        return False
    return inner.func.id in {"eval", "exec"}


def _check_dynamic_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    if _check_getattr_call(state, scope, node):
        return
    if _check_partial_call(state, scope, node):
        return
    if _is_dynamic_eval_call(node.func):  # type: ignore[arg-type]
        _report_dynamic_call(state, scope, node, "dynamic:eval")


def check_call(state: ScanState, scope: Scope, node: ast.Call) -> None:
    _check_container_escape(state, scope, node)
    if isinstance(node.func, ast.Name):
        check_name_call(state, scope, node)
    elif isinstance(node.func, ast.Attribute):
        check_attribute_call(state, scope, node)
    elif isinstance(node.func, ast.Call):
        _check_dynamic_call(state, scope, node)

