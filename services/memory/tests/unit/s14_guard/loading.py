"""Load and index memory source modules for the S14 guard."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

from .ast_utils import (
    bindings_map,
    getattr_call_attr,
    import_module_name,
)
from .class_patches import collect_class_patches
from .cross_writes import collect_cross_module_writes, module_bound_names
from .models import (
    BUILTIN_EXCEPTIONS,
    SKIP_DIRECTORIES,
    Module,
    ScanState,
    Violation,
)

_DYNAMIC_TRUSTED_NAMES = BUILTIN_EXCEPTIONS | frozenset(
    {
        "len",
        "type",
        "tuple",
        "frozenset",
        "str",
        "int",
        "bool",
        "float",
        "list",
        "dict",
        "set",
        "isinstance",
        "issubclass",
        "super",
        "object",
        "setattr",
        "delattr",
        "getattr",
        "vars",
        "globals",
        "exec",
    }
)


def _source_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    result: list[Path] = []
    for path in root.rglob("*.py"):
        try:
            relative = path.relative_to(root)
        except ValueError:
            continue
        if _is_skipped(relative):
            continue
        result.append(path)
    return sorted(result)


def _is_skipped(relative: Path) -> bool:
    for part in relative.parts[:-1]:
        if part in SKIP_DIRECTORIES:
            return True
        if part.startswith("."):
            return True
    return False


def _module_name(relative: Path) -> str:
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _module_keys(state: ScanState, module: Module) -> set[str]:
    keys = {module.name}
    if state.root.name == "app":
        keys.add("app." + module.name if module.name else "app")
    return keys


def _register_module(state: ScanState, module: Module) -> None:
    state.by_relative[module.relative] = module
    for key in _module_keys(state, module):
        existing = state.modules.get(key)
        if existing is not None and existing is not module:
            existing.ambiguous.add(module.name)
        state.modules[key] = module


def _index_function(
    module: Module,
    stmt: ast.FunctionDef | ast.AsyncFunctionDef,
    seen: dict[str, int],
) -> None:
    module.functions[stmt.name].append(stmt)
    seen[stmt.name] += 1


def _index_class(module: Module, stmt: ast.ClassDef, seen: dict[str, int]) -> None:
    module.classes[stmt.name].append(stmt)
    seen[stmt.name] += 1


def _index_tuple_assign(
    module: Module,
    target: ast.Tuple | ast.List,
    value: ast.AST,
    seen: dict[str, int],
) -> None:
    if not isinstance(value, (ast.Tuple, ast.List)):
        return
    if len(target.elts) != len(value.elts):
        return
    for item_target, item_value in zip(target.elts, value.elts, strict=True):
        if isinstance(item_target, ast.Name):
            module.constants[item_target.id].append(item_value)
            seen[item_target.id] += 1


def _index_assign_pair(
    module: Module,
    target: ast.AST,
    value: ast.AST,
    seen: dict[str, int],
) -> None:
    if isinstance(target, ast.Name):
        module.constants[target.id].append(value)
        seen[target.id] += 1
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        _index_tuple_assign(module, target, value, seen)


def _index_assign(module: Module, stmt: ast.Assign, seen: dict[str, int]) -> None:
    for target in stmt.targets:
        _index_assign_pair(module, target, stmt.value, seen)


def _index_ann_assign(
    module: Module, stmt: ast.AnnAssign, seen: dict[str, int]
) -> None:
    if not isinstance(stmt.target, ast.Name):
        return
    if stmt.value is None:
        return
    module.constants[stmt.target.id].append(stmt.value)
    seen[stmt.target.id] += 1


def _import_module_name(module: Module, target: str | None, level: int) -> str:
    normalized = import_module_name(module, target, level)
    if normalized is not None:
        return normalized
    return f"<invalid_relative:{level}:{target or ''}>"


def _index_import_from(
    module: Module, stmt: ast.ImportFrom, seen: dict[str, int]
) -> None:
    imported_module = _import_module_name(module, stmt.module, stmt.level)
    for alias in stmt.names:
        if alias.name == "*":
            module.star_imports = True
            continue
        local = alias.asname or alias.name
        module.import_bindings[local] = (1, imported_module, alias.name, False)
        seen[local] += 1


def _import_local_name(alias: ast.alias) -> tuple[str, str]:
    if alias.asname:
        return alias.asname, alias.name
    local = alias.name.split(".")[0]
    return local, local


def _index_import(module: Module, stmt: ast.Import, seen: dict[str, int]) -> None:
    for alias in stmt.names:
        local, full = _import_local_name(alias)
        module.module_aliases[local] = full
        seen[local] += 1


INDEX_HANDLERS = {
    ast.FunctionDef: _index_function,
    ast.AsyncFunctionDef: _index_function,
    ast.ClassDef: _index_class,
    ast.Assign: _index_assign,
    ast.AnnAssign: _index_ann_assign,
    ast.ImportFrom: _index_import_from,
    ast.Import: _index_import,
}


def _index_statement(module: Module, stmt: ast.AST, seen: dict[str, int]) -> None:
    handler = INDEX_HANDLERS.get(type(stmt))
    if handler is not None:
        handler(module, stmt, seen)


def _mark_ambiguous(module: Module, seen: dict[str, int]) -> None:
    for name, count in seen.items():
        if count > 1:
            module.ambiguous.add(name)


def _mark_top_level_rebindings(
    module: Module, seen: dict[str, int]
) -> None:
    top_bindings = bindings_map(module.tree)
    for name, entries in top_bindings.items():
        if len(entries) != seen.get(name, 0):
            module.ambiguous.add(name)
            continue
        if name not in module.constants:
            continue
        rhs, kind = entries[0] if entries else (None, "")
        if kind in {"unpack", "unpack_assign"}:
            continue
        if kind not in {"assign", "ann"} or rhs is None:
            module.ambiguous.add(name)


_DYNAMIC_NAMES = {"globals", "exec"}


def _is_named_dynamic(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id in _DYNAMIC_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr in _DYNAMIC_NAMES
    return False


def _is_imported_dynamic(node: ast.AST) -> bool:
    if not isinstance(node, ast.ImportFrom):
        return False
    if node.module != "builtins":
        return False
    return any(alias.name in _DYNAMIC_NAMES for alias in node.names)


def _is_getattr_dynamic(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    return getattr_call_attr(node) in _DYNAMIC_NAMES


def _is_dynamic_globals_node(node: ast.AST) -> bool:
    if _is_named_dynamic(node):
        return True
    if _is_imported_dynamic(node):
        return True
    return _is_getattr_dynamic(node)


def _uses_dynamic_globals(module: Module) -> bool:
    return any(_is_dynamic_globals_node(node) for node in ast.walk(module.tree))


def _add_module_alias_targets(
    module: Module, stmt: ast.Assign, alias: str
) -> bool:
    changed = False
    for target in stmt.targets:
        if not isinstance(target, ast.Name):
            continue
        if target.id in module.module_aliases:
            continue
        module.module_aliases[target.id] = alias
        changed = True
    return changed


def _record_module_alias_statement(module: Module, stmt: ast.stmt) -> bool:
    if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Name):
        return False
    alias = module.module_aliases.get(stmt.value.id)
    if alias is None:
        return False
    return _add_module_alias_targets(module, stmt, alias)


def _record_module_alias_pass(module: Module) -> bool:
    changed = False
    for stmt in module.tree.body:
        if _record_module_alias_statement(module, stmt):
            changed = True
    return changed


def _record_module_aliases(module: Module) -> None:
    for _ in range(4):
        if not _record_module_alias_pass(module):
            return


def _index_module(module: Module) -> None:
    seen: dict[str, int] = defaultdict(int)
    for stmt in module.tree.body:
        _index_statement(module, stmt, seen)
    _mark_ambiguous(module, seen)
    _record_module_aliases(module)
    _mark_top_level_rebindings(module, seen)

    if _uses_dynamic_globals(module):
        module.dynamic_globals = True
        module.ambiguous.update(module_bound_names(module))
        module.ambiguous.update(_DYNAMIC_TRUSTED_NAMES)


def _declared_names(module: Module, node_type: type[ast.AST]) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(module.tree):
        if isinstance(node, node_type):
            names.update(node.names)  # type: ignore[attr-defined]
    return names


def _mark_globals_ambiguous(state: ScanState) -> None:
    for module in state.by_relative.values():
        for name in _declared_names(module, ast.Global):
            module.ambiguous.add(name)


def _function_global_bindings(
    fn: ast.AST,
) -> dict[str, list[tuple[ast.AST | None, str]]]:
    bindings = bindings_map(fn)
    result: dict[str, list[tuple[ast.AST | None, str]]] = {}
    for name, entries in bindings.items():
        if not any(kind == "global" for _, kind in entries):
            continue
        result[name] = [
            (rhs, kind)
            for rhs, kind in entries
            if kind in {"assign", "ann", "unpack_assign"}
            and rhs is not None
        ]
    return result


def _collect_global_bindings(module: Module) -> None:
    for node in ast.walk(module.tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for name, entries in _function_global_bindings(node).items():
            module.global_bindings.setdefault(name, []).extend(entries)


def _collect_global_mutations(state: ScanState) -> None:
    for module in state.by_relative.values():
        state.nonlocal_mutated.update(_declared_names(module, ast.Nonlocal))
        _collect_global_bindings(module)
    _mark_globals_ambiguous(state)
    collect_cross_module_writes(state)
    collect_class_patches(state)
    state.export_cache.clear()
    state.export_active.clear()


def _parse_module(state: ScanState, path: Path) -> Module | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as exc:
        line = exc.lineno if isinstance(exc, SyntaxError) else 0
        state.report(
            Violation(
                file=str(path),
                line=line or 0,
                kind="syntax_error",
                function="<module>",
                message_expr="",
                unresolved=("syntax_error",),
            )
        )
        return None
    relative = path.relative_to(state.root).as_posix()
    module = Module(
        path=path,
        relative=relative,
        name=_module_name(path.relative_to(state.root)),
        tree=tree,
    )
    _register_module(state, module)
    _index_module(module)
    return module


def load_state(state: ScanState) -> str | None:
    if not state.root.is_dir():
        return "missing_root"
    files = _source_files(state.root)
    if not files:
        return "empty_root"
    for path in files:
        _parse_module(state, path)
    _collect_global_mutations(state)
    return None
