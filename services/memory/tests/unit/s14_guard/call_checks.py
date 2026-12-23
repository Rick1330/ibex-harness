"""Call, attribute and constructor reinitialization checks."""

from __future__ import annotations

import ast

from .ast_utils import (
    getattr_call_attr_shape,
    is_import_builtins_call,
    positional_param_names,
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
    BUILTIN_EXCEPTIONS,
    BUILTIN_MODULE,
    MUTATING_METHODS,
    ScanState,
    Scope,
    Symbol,
)
from .mutation_aliases import (
    _expr_is_risky_alias,
    _name_is_mutation_method_alias,
    _receiver_is_exception_container,
)
from .mutation_builtins import (
    _expr_is_mutation_builtin,
    _is_builtin_mutation_symbol,
    _name_is_mutation_builtin,
    _name_resolves_builtin,
)
from .mutation_checks import (
    _check_delattr_arg,
    _check_dunder_setattr,
    _check_mutation_pair,
    _report_starred_mutation,
    check_attribute_mutation_builtin,
    check_mutation_call,
    check_setattr,
)
from .partials import is_partial_expression
from .resolver import (
    builtin_available,
    callee_symbol,
    lookup_module,
    module_has_name,
    module_path,
    resolve_export,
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


def _check_partial_name_call(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> bool:
    resolver = _PartialMutationResolver(state)
    partials, complete = resolver.name_mutations(scope, name, set())
    if not partials:
        return False
    for partial in partials:
        _check_partial_invocation(state, scope, node, partial)
    if not complete:
        _report_unresolved_local_call(state, scope, node, name)
    return True


def _check_mutation_name_call(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> bool:
    mutation_name = _name_is_mutation_builtin(state, scope, name, set())
    if mutation_name is not None:
        check_attribute_mutation_builtin(state, scope, node, mutation_name)
        return True
    if _name_is_mutation_method_alias(state, scope, name, set()):
        check_mutation_call(state, scope, node)
        return True
    return False


def _check_unresolved_name_call(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> None:
    if _check_partial_name_call(state, scope, node, name):
        return
    if _check_mutation_name_call(state, scope, node, name):
        return
    entries = scope.bindings.get(name, [])
    local_binding = any(kind != "parameter" for _, kind in entries)
    if local_binding or module_has_name(scope.module, name):
        _report_unresolved_local_call(state, scope, node, name)


def _check_shadowed_builtin_exception(
    state: ScanState, scope: Scope, node: ast.Call, name: str
) -> bool:
    if name not in BUILTIN_EXCEPTIONS:
        return False
    if not module_has_name(scope.module, name):
        return False
    site = _site(scope, node, "exception_call")
    state.report(
        site.violation(unparse(node)[:200], (f"call-shadowed:{name}",))
    )
    _check_expr_list(
        state, scope, _all_constructor_args(node), site
    )
    return True


def _check_name_symbol_call(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    symbol_value: Symbol | None,
) -> None:
    if symbol_value is None:
        assert isinstance(node.func, ast.Name)
        if _check_shadowed_builtin_exception(
            state, scope, node, node.func.id
        ):
            return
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


def _receiver_name(fn: ast.AST | None) -> str:
    if fn is None:
        return "self"
    names = positional_param_names(fn)
    return names[0] if names else "self"


def _first_arg_is_receiver(node: ast.Call, receiver: str) -> bool:
    if not node.args:
        return False
    if not isinstance(node.args[0], ast.Name):
        return False
    return node.args[0].id == receiver


def _is_verified_init_self_base_call(
    state: ScanState, scope: Scope, node: ast.Call, receiver_symbol: Symbol
) -> bool:
    if not _fn_is_init(scope.fn):
        return False
    if not _first_arg_is_receiver(node, _receiver_name(scope.fn)):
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
    args = list(node.args)
    if _first_arg_is_receiver(node, _receiver_name(scope.fn)):
        args = args[1:]
    values = [*args, *(kw.value for kw in node.keywords)]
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
    args = list(node.args)
    if args and not isinstance(args[0], ast.Starred):
        args = args[1:]
    values = [*args, *(kw.value for kw in node.keywords)]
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
    if not _receiver_is_exception_container(state, scope, receiver, set()):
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
    if not _receiver_is_exception_container(state, scope, node.args[0], set()):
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


def _getattr_target(
    state: ScanState, scope: Scope, node: ast.AST
) -> tuple[ast.AST, str] | None:
    if not isinstance(node, ast.Call):
        return None
    if not isinstance(node.func, ast.Name):
        return None
    if _name_resolves_builtin(
        state, scope, node.func.id, set()
    ) != "getattr":
        return None
    attr = getattr_call_attr_shape(node)
    if attr is None:
        return None
    return node.args[0], attr


def _report_dynamic_call(
    state: ScanState, scope: Scope, node: ast.Call, detail: str
) -> None:
    site = _site(scope, node, "dynamic_call")
    state.report(site.violation(unparse(node)[:200], (detail,)))


def _external_getattr_call(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    target: tuple[str, str],
) -> None:
    path, name = target
    target_symbol = Symbol("external", path, name, external_module=path)
    if is_exception_symbol(state, target_symbol):
        check_exception_call(state, scope, node, target_symbol)
        return
    _report_dynamic_call(state, scope, node, f"getattr:{path}.{name}")


def _scanned_getattr_call(
    state: ScanState,
    scope: Scope,
    node: ast.Call,
    target: tuple[str, str],
) -> None:
    path, name = target
    target_module = lookup_module(state, path)
    target_symbol = (
        resolve_export(state, target_module, name)
        if target_module is not None
        else None
    )
    if target_symbol is not None and is_exception_symbol(
        state, target_symbol
    ):
        check_exception_call(state, scope, node, target_symbol)
        return
    _report_dynamic_call(state, scope, node, f"getattr:{path}.{name}")


def _check_getattr_call(state: ScanState, scope: Scope, node: ast.Call) -> bool:
    target = _getattr_target(state, scope, node.func)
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
    location = (path, name)
    if lookup_module(state, path) is None:
        _external_getattr_call(state, scope, node, location)
    else:
        _scanned_getattr_call(state, scope, node, location)
    return True


def _is_partial_callee(
    state: ScanState, scope: Scope, func: ast.AST
) -> bool:
    return is_partial_expression(state, scope, func)


def _is_unresolved_partial_like(
    state: ScanState, scope: Scope, func: ast.AST
) -> bool:
    value = callee_symbol(state, scope, func)
    if value is None:
        return True
    if value.kind != "external":
        return False
    return not (
        value.external_module == "functools" and value.name == "partial"
    )


def _partial_mutation_call(
    state: ScanState, scope: Scope, inner: ast.Call
) -> tuple[str, list[ast.AST]] | None:
    if not inner.args or isinstance(inner.args[0], ast.Starred):
        return None
    mutation = _expr_is_mutation_builtin(state, scope, inner.args[0], set())
    if mutation is None:
        return None
    if not _is_partial_callee(
        state, scope, inner.func
    ) and not _is_unresolved_partial_like(state, scope, inner.func):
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


def _merge_partial_results(
    results: list[
        tuple[tuple[tuple[str, list[ast.AST]], ...], bool]
    ],
) -> tuple[tuple[tuple[str, list[ast.AST]], ...], bool]:
    parsed: dict[tuple[str, tuple[int, ...]], tuple[str, list[ast.AST]]] = {}
    complete = True
    for entry_parsed, entry_complete in results:
        for item in entry_parsed:
            item_key = (item[0], tuple(id(arg) for arg in item[1]))
            parsed.setdefault(item_key, item)
        complete = complete and entry_complete
    return tuple(parsed.values()), complete


class _PartialMutationResolver:
    def __init__(self, state: ScanState) -> None:
        self.state = state
        self._cache: dict[
            tuple[int, str], tuple[tuple[tuple[str, list[ast.AST]], ...], bool]
        ] = {}

    def _partial_from_entry(
        self,
        scope: Scope,
        entry: tuple[ast.AST | None, str],
        active: set[str],
    ) -> tuple[tuple[tuple[str, list[ast.AST]], ...], bool]:
        rhs, kind = entry
        if kind not in {"assign", "ann"} or rhs is None:
            return (), False
        if isinstance(rhs, ast.Call):
            parsed = _partial_mutation_call(self.state, scope, rhs)
            return ((parsed,), True) if parsed is not None else ((), False)
        if isinstance(rhs, ast.Name):
            return self.name_mutations(scope, rhs.id, active)
        return (), False

    def name_mutations(
        self, scope: Scope, name: str, active: set[str]
    ) -> tuple[tuple[tuple[str, list[ast.AST]], ...], bool]:
        if name in active:
            return (), False
        key = (id(scope.bindings), name)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        entries = scope.bindings.get(name, [])
        if not entries:
            return (), False
        next_active = active | {name}
        results = [
            self._partial_from_entry(scope, entry, next_active)
            for entry in entries
        ]
        result = _merge_partial_results(results)
        self._cache[key] = result
        return result


def _name_partial_mutations(
    state: ScanState,
    scope: Scope,
    name: str,
    active: set[str] | None = None,
) -> tuple[list[tuple[str, list[ast.AST]]], bool]:
    del active
    parsed, complete = _PartialMutationResolver(state).name_mutations(
        scope, name, set()
    )
    return list(parsed), complete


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
        if not _expr_is_risky_alias(state, scope, value, set()):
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

