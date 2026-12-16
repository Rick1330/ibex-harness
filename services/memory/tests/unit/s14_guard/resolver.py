"""Module and symbol resolution for the S14 guard."""

from __future__ import annotations

import ast

from .ast_utils import (
    function_params,
    import_module_name,
    is_immutable_literal,
    is_import_builtins_call,
)
from .models import (
    APPROVED_HELPER_MODULE,
    APPROVED_HELPERS,
    BUILTIN_EXCEPTIONS,
    BUILTIN_MODULE,
    EXCEPTION_NAME_SUFFIXES,
    Module,
    ScanState,
    Scope,
    Symbol,
)

_APPROVED_HELPER_PAIRS = frozenset(
    (APPROVED_HELPER_MODULE, name) for name in APPROVED_HELPERS
)
_SPECIAL_EXCEPTION_NAMES = BUILTIN_EXCEPTIONS | {"HTTPException"}
_BUILTIN_CALLABLES = frozenset(
    {"setattr", "delattr", "getattr", "vars", "globals", "exec"}
)


def _module_candidate_names(state: ScanState, name: str):
    yield name
    if name.startswith("app."):
        yield name[4:]
    if state.root.name == "app":
        yield "app." + name


def lookup_module(state: ScanState, name: str) -> Module | None:
    for candidate in _module_candidate_names(state, name):
        module = state.modules.get(candidate)
        if module is not None:
            return module
    return None


def _external_symbol(imported_module: str, original: str) -> Symbol:
    return Symbol(
        kind="external",
        module=imported_module,
        name=original,
        external_module=imported_module,
    )


def _unresolved_binding_symbol(
    state: ScanState, imported_module: str, original: str
) -> Symbol | None:
    if imported_module.startswith("app"):
        return None
    if imported_module in state.modules:
        return None
    return _external_symbol(imported_module, original)


def resolve_from_binding(
    state: ScanState,
    imported_module: str,
    original: str,
    depth: int,
) -> Symbol | None:
    symbol_value, _ = _resolve_from_binding_status(
        state, imported_module, original, depth
    )
    return symbol_value


def _resolve_from_binding_status(
    state: ScanState,
    imported_module: str,
    original: str,
    depth: int,
) -> tuple[Symbol | None, bool]:
    target_module = lookup_module(state, imported_module)
    if target_module is None:
        return (
            _unresolved_binding_symbol(state, imported_module, original),
            True,
        )
    return _resolve_export_status(state, target_module, original, depth + 1)


def _export_function_or_class(
    module: Module, name: str
) -> tuple[Symbol | None, bool]:
    if name in module.functions:
        return (
            Symbol(
                "function",
                module.relative,
                name,
                module.functions[name][0],
            ),
            True,
        )
    if name in module.classes:
        return (
            Symbol("class", module.relative, name, module.classes[name][0]),
            True,
        )
    return None, True


def _export_import(
    state: ScanState, module: Module, name: str, depth: int
) -> tuple[Symbol | None, bool]:
    binding = module.import_bindings.get(name)
    if binding is None:
        return None, True
    _, imported_module, original, _ = binding
    return _resolve_from_binding_status(
        state, imported_module, original, depth + 1
    )


def _export_alias(
    state: ScanState, module: Module, name: str
) -> tuple[Symbol | None, bool]:
    alias = module.module_aliases.get(name)
    if alias is None:
        return None, True
    target = lookup_module(state, alias)
    if target is None:
        return None, True
    return Symbol("module", target.relative, target.name, None), True


def _all_immutable(values: list[ast.AST]) -> bool:
    return all(is_immutable_literal(value) for value in values)


def _export_constant(
    module: Module, name: str
) -> tuple[Symbol | None, bool]:
    values = module.constants.get(name)
    if not values:
        return None, True
    if not _all_immutable(values):
        return None, True
    return Symbol("const", module.relative, name, values[0]), True


def _alias_import_path(module: Module, name: str) -> str | None:
    if name in module.module_aliases:
        return module.module_aliases[name]
    binding = module.import_bindings.get(name)
    if binding is None:
        return None
    _, imported_module, original, _ = binding
    if not imported_module:
        return original
    return f"{imported_module}.{original}"


def _export_value_alias(
    state: ScanState, module: Module, name: str, depth: int
) -> tuple[Symbol | None, bool]:
    values = module.constants.get(name)
    if not values or len(values) != 1:
        return None, True
    value = values[0]
    if isinstance(value, ast.Attribute):
        return _export_attribute_value_alias(state, module, value, depth)
    if not isinstance(value, ast.Name):
        return None, True
    resolved, complete = _resolve_export_status(
        state, module, value.id, depth + 1
    )
    if resolved is not None:
        return resolved, complete
    if not complete:
        return None, False
    return _builtin_exception_symbol(module, value.id), True


def _export_attribute_value_alias(
    state: ScanState,
    module: Module,
    value: ast.Attribute,
    depth: int,
) -> tuple[Symbol | None, bool]:
    if is_import_builtins_call(value.value):
        return (
            Symbol(
                "external", "builtins", value.attr, external_module="builtins"
            ),
            True,
        )
    if isinstance(value.value, ast.Name):
        path = _alias_import_path(module, value.value.id)
    else:
        scope = Scope(module=module, fn=None, bindings={})
        path = module_path(state, scope, value.value)
    if path is None:
        return None, True
    target = lookup_module(state, path)
    if target is not None:
        return _resolve_export_status(
            state, target, value.attr, depth + 1
        )
    return (
        Symbol("external", path, value.attr, external_module=path),
        True,
    )


def _export_candidates(
    state: ScanState, module: Module, name: str, depth: int
):
    yield _export_function_or_class(module, name)
    yield _export_import(state, module, name, depth)
    yield _export_alias(state, module, name)
    yield _export_value_alias(state, module, name, depth)
    yield _export_constant(module, name)


def _resolve_export_candidates(
    state: ScanState, module: Module, name: str, depth: int
) -> tuple[Symbol | None, bool]:
    complete = True
    for candidate, candidate_complete in _export_candidates(
        state, module, name, depth
    ):
        complete = complete and candidate_complete
        if candidate is not None:
            return candidate, complete
    return None, complete


def _resolve_export_status(
    state: ScanState,
    module: Module,
    name: str,
    depth: int,
) -> tuple[Symbol | None, bool]:
    if depth > 12:
        return None, False
    identity = (module.name + "|" + module.relative, name)
    cache_key = (
        module.name + "|" + module.relative + "|" + name,
        12 - depth,
    )
    if cache_key in state.export_cache:
        return state.export_cache[cache_key], True
    if name in module.ambiguous:
        state.export_cache[cache_key] = None
        return None, True
    if identity in state.export_active:
        return None, False
    state.export_active.add(identity)
    try:
        result, complete = _resolve_export_candidates(
            state, module, name, depth
        )
    finally:
        state.export_active.discard(identity)
    if complete:
        state.export_cache[cache_key] = result
    return result, complete


def resolve_export(
    state: ScanState, module: Module, name: str, depth: int = 0
) -> Symbol | None:
    result, _ = _resolve_export_status(state, module, name, depth)
    return result


def _in_symbol_tables(module: Module, name: str) -> bool:
    tables = (
        module.functions,
        module.classes,
        module.import_bindings,
        module.module_aliases,
        module.constants,
        module.ambiguous,
    )
    for table in tables:
        if name in table:
            return True
    return False


def module_has_name(module: Module, name: str) -> bool:
    if module.star_imports:
        return True
    return _in_symbol_tables(module, name)


def _is_parameter(scope: Scope, name: str) -> bool:
    if scope.fn is None:
        return False
    return name in function_params(scope.fn)


def shadowed_name(scope: Scope, name: str) -> bool:
    if _is_parameter(scope, name):
        return True
    if scope.bindings.get(name):
        return True
    return name in scope.module.ambiguous


def _local_kind(scope: Scope, name: str, prefix: str) -> str | None:
    entries = scope.bindings.get(name, [])
    if len(entries) != 1:
        return None
    rhs, kind = entries[0]
    if rhs is not None:
        return None
    if not kind.startswith(prefix):
        return None
    return kind[len(prefix) :]


def local_module_alias(scope: Scope, name: str) -> str | None:
    return _local_kind(scope, name, "local_module:")


def _normalize_local_module(scope: Scope, raw: str) -> str | None:
    level = len(raw) - len(raw.lstrip("."))
    target = raw[level:] or None
    return import_module_name(scope.module, target, level)


def local_from_import(scope: Scope, name: str) -> tuple[str, str] | None:
    payload = _local_kind(scope, name, "local_import:")
    if payload is None:
        return None
    module, separator, original = payload.partition(":")
    if not separator:
        return None
    normalized = _normalize_local_module(scope, module)
    if normalized is None:
        return f"<invalid_relative:{module}>", original
    return normalized, original


def builtin_available(scope: Scope, name: str) -> bool:
    if module_has_name(scope.module, name):
        return False
    return not shadowed_name(scope, name)


def _builtin_exception_symbol(module: Module, name: str) -> Symbol | None:
    if module_has_name(module, name):
        return None
    if name not in BUILTIN_EXCEPTIONS and name not in _BUILTIN_CALLABLES:
        return None
    return Symbol("external", "builtins", name, external_module=BUILTIN_MODULE)


def symbol(state: ScanState, module: Module, name: str) -> Symbol | None:
    result = resolve_export(state, module, name)
    if result is not None:
        return result
    return _builtin_exception_symbol(module, name)


def _module_import_path(module: Module, name: str) -> str | None:
    if name in module.module_aliases:
        return module.module_aliases[name]
    binding = module.import_bindings.get(name)
    if binding is None:
        return None
    _, imported_module, original, _ = binding
    if not imported_module:
        return original
    return f"{imported_module}.{original}"


def _assigned_module_path(
    state: ScanState, scope: Scope, name: str, seen: set[str]
) -> str | None:
    if name in seen:
        return None
    seen.add(name)
    entries = scope.bindings.get(name, [])
    if len(entries) != 1:
        return None
    rhs, kind = entries[0]
    if kind not in {"assign", "ann"} or not isinstance(rhs, ast.Name):
        return None
    local = local_module_alias(scope, rhs.id)
    if local is not None:
        return local
    if not shadowed_name(scope, rhs.id):
        imported = _module_import_path(scope.module, rhs.id)
        if imported is not None:
            return imported
    return _assigned_module_path(state, scope, rhs.id, seen)


def _local_import_module_path(
    state: ScanState, scope: Scope, name: str
) -> tuple[bool, str | None]:
    local = local_from_import(scope, name)
    if local is None:
        return False, None
    module, original = local
    candidate = f"{module}.{original}" if module else original
    if module.startswith("<invalid_relative:"):
        return True, candidate
    if lookup_module(state, candidate) is not None:
        return True, candidate
    if lookup_module(state, module) is not None:
        return True, None
    return True, candidate


def _module_name_path(
    state: ScanState, scope: Scope, expr: ast.Name
) -> str | None:
    local_module = local_module_alias(scope, expr.id)
    if local_module is not None:
        return local_module
    found, imported = _local_import_module_path(state, scope, expr.id)
    if found:
        return imported
    assigned = _assigned_module_path(state, scope, expr.id, set())
    if assigned is not None:
        return assigned
    if shadowed_name(scope, expr.id):
        return None
    return _module_import_path(scope.module, expr.id)


def _attribute_module_path(
    state: ScanState, scope: Scope, expr: ast.Attribute
) -> str | None:
    base = module_path(state, scope, expr.value)
    if base is None:
        return None
    candidate = f"{base}.{expr.attr}"
    if lookup_module(state, candidate) is not None:
        return candidate
    if base.rsplit(".", 1)[-1] == expr.attr and lookup_module(state, base) is not None:
        return base
    return candidate


def module_path(
    state: ScanState, scope: Scope, expr: ast.AST
) -> str | None:
    if isinstance(expr, ast.Name):
        return _module_name_path(state, scope, expr)
    if isinstance(expr, ast.Attribute):
        return _attribute_module_path(state, scope, expr)
    return None


def _attribute_callee(
    state: ScanState, scope: Scope, func: ast.Attribute
) -> Symbol | None:
    path = module_path(state, scope, func.value)
    if path is None:
        return None
    target = lookup_module(state, path)
    if target is None:
        return _external_symbol(path, func.attr)
    return resolve_export(state, target, func.attr)


def _name_callee(
    state: ScanState, scope: Scope, name: str
) -> Symbol | None:
    local = local_from_import(scope, name)
    if local is not None:
        module, original = local
        return resolve_from_binding(state, module, original, 0)
    if local_module_alias(scope, name) is not None:
        return None
    if shadowed_name(scope, name):
        return None
    return symbol(state, scope.module, name)


def callee_symbol(
    state: ScanState, scope: Scope, func: ast.AST
) -> Symbol | None:
    if isinstance(func, ast.Name):
        return _name_callee(state, scope, func.id)
    if isinstance(func, ast.Attribute):
        return _attribute_callee(state, scope, func)
    return None


def _approved_function(value: Symbol) -> bool:
    if value.kind != "function":
        return False
    return (value.module, value.name) in _APPROVED_HELPER_PAIRS


def is_approved_helper(symbol_value: Symbol | None) -> bool:
    if symbol_value is None:
        return False
    return _approved_function(symbol_value)


def external_name_is_exception(name: str) -> bool:
    if name in _SPECIAL_EXCEPTION_NAMES:
        return True
    return name.endswith(EXCEPTION_NAME_SUFFIXES)
