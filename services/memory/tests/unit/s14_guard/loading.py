"""Load and index memory source modules for the S14 guard."""

from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path

from .ast_utils import bindings_map, getattr_call_attr
from .class_patches import collect_class_patches
from .models import (
    SKIP_DIRECTORIES,
    Module,
    ScanState,
    Violation,
)
from .resolver import lookup_module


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
    if level == 0:
        return target or ""
    parts = module.name.split(".") if module.name else []
    package = parts if module.relative.endswith("__init__.py") else parts[:-1]
    if level > len(package):
        return ""
    base = package[: len(package) - level + 1]
    if target:
        base.extend(target.split("."))
    return ".".join(base)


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


def _mark_top_level_rebindings(module: Module) -> None:
    top_bindings = bindings_map(module.tree)
    for name in list(module.constants):
        entries = top_bindings.get(name, [])
        if len(entries) != 1:
            module.ambiguous.add(name)
            continue
        rhs, kind = entries[0]
        if kind == "unpack":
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
    _mark_top_level_rebindings(module)

    if _uses_dynamic_globals(module):
        module.ambiguous.update(module.constants)


def _declared_names(module: Module, node_type: type[ast.AST]) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(module.tree):
        if isinstance(node, node_type):
            names.update(node.names)  # type: ignore[attr-defined]
    return names


def _mark_globals_ambiguous(state: ScanState, mutated: set[str]) -> None:
    for module in state.modules.values():
        for name in mutated:
            if name in module.constants:
                module.ambiguous.add(name)


def _import_alias_target(
    state: ScanState, node: ast.Import, name: str
) -> Module | None:
    for alias in node.names:
        local = alias.asname or alias.name.split(".")[0]
        if local == name:
            return lookup_module(state, alias.name)
    return None


def _import_from_alias_target(
    state: ScanState, node: ast.ImportFrom, name: str
) -> Module | None:
    imported = "." * node.level + (node.module or "")
    for alias in node.names:
        local = alias.asname or alias.name
        if local != name:
            continue
        candidate = f"{imported}.{alias.name}" if imported else alias.name
        target = lookup_module(state, candidate)
        if target is not None:
            return target
    return None


def _node_import_target(
    state: ScanState, node: ast.AST, name: str
) -> Module | None:
    if isinstance(node, ast.Import):
        return _import_alias_target(state, node, name)
    if isinstance(node, ast.ImportFrom):
        return _import_from_alias_target(state, node, name)
    return None


def _function_import_target(
    state: ScanState, module: Module, name: str
) -> Module | None:
    for node in ast.walk(module.tree):
        target = _node_import_target(state, node, name)
        if target is not None:
            return target
    return None


def _assign_rhs_for_name(node: ast.AST, name: str) -> str | None:
    if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Name):
        return None
    if any(
        isinstance(target, ast.Name) and target.id == name for target in node.targets
    ):
        return node.value.id
    return None


def _ann_rhs_for_name(node: ast.AST, name: str) -> str | None:
    if not isinstance(node, ast.AnnAssign):
        return None
    if not isinstance(node.value, ast.Name):
        return None
    if not isinstance(node.target, ast.Name) or node.target.id != name:
        return None
    return node.value.id


def _assigned_value_name(node: ast.AST, name: str) -> str | None:
    assigned = _assign_rhs_for_name(node, name)
    if assigned is not None:
        return assigned
    return _ann_rhs_for_name(node, name)


def _assigned_alias_targets(module: Module, name: str) -> list[str]:
    targets: list[str] = []
    for node in ast.walk(module.tree):
        value_name = _assigned_value_name(node, name)
        if value_name is not None:
            targets.append(value_name)
    return targets


def _top_alias_target(
    state: ScanState, module: Module, name: str
) -> Module | None:
    alias = module.module_aliases.get(name)
    if alias is not None:
        return lookup_module(state, alias)
    binding = module.import_bindings.get(name)
    if binding is None:
        return None
    _, imported_module, original, _ = binding
    candidate = f"{imported_module}.{original}" if imported_module else original
    return lookup_module(state, candidate)


def _assigned_target_module(
    state: ScanState, module: Module, name: str, depth: int
) -> Module | None:
    for target_name in _assigned_alias_targets(module, name):
        target = _alias_target_module(state, module, target_name, depth + 1)
        if target is not None:
            return target
    return None


def _alias_target_module(
    state: ScanState, module: Module, name: str, depth: int = 0
) -> Module | None:
    if depth > 8:
        return None
    top = _top_alias_target(state, module, name)
    if top is not None:
        return top
    imported = _function_import_target(state, module, name)
    if imported is not None:
        return imported
    return _assigned_target_module(state, module, name, depth)


def _expr_module_path(module: Module, expr: ast.AST) -> str | None:
    if isinstance(expr, ast.Name):
        return module.module_aliases.get(expr.id, expr.id)
    if not isinstance(expr, ast.Attribute):
        return None
    base = _expr_module_path(module, expr.value)
    if base is None:
        return None
    return f"{base}.{expr.attr}"


def _resolve_module_reference(
    state: ScanState, module: Module, expr: ast.AST
) -> Module | None:
    if isinstance(expr, ast.Name):
        return _alias_target_module(state, module, expr.id)
    if isinstance(expr, ast.Attribute):
        path = _expr_module_path(module, expr)
        if path is None:
            return None
        return lookup_module(state, path)
    return None


def _mark_reference_ambiguous(
    state: ScanState, module: Module, reference: ast.AST, attribute: str
) -> None:
    target_module = _resolve_module_reference(state, module, reference)
    if target_module is None:
        return
    if attribute in target_module.constants:
        target_module.ambiguous.add(attribute)


def _mark_attr_cross_write(
    state: ScanState, module: Module, target: ast.Attribute
) -> None:
    _mark_reference_ambiguous(state, module, target.value, target.attr)


def _attr_container_reference(base: ast.Attribute) -> ast.AST | None:
    if base.attr != "__dict__":
        return None
    return base.value


def _call_container_reference(base: ast.Call) -> ast.AST | None:
    attr = getattr_call_attr(base)
    if attr == "__dict__" and len(base.args) == 2:
        return base.args[0]
    if not isinstance(base.func, ast.Name) or base.func.id != "vars":
        return None
    if len(base.args) != 1:
        return None
    return base.args[0]


def _container_reference(base: ast.AST) -> ast.AST | None:
    if isinstance(base, ast.Attribute):
        return _attr_container_reference(base)
    if isinstance(base, ast.Call):
        return _call_container_reference(base)
    return None


def _dict_subscript_key(target: ast.Subscript) -> tuple[ast.AST, str] | None:
    slice_value = target.slice
    if not isinstance(slice_value, ast.Constant):
        return None
    if not isinstance(slice_value.value, str):
        return None
    reference = _container_reference(target.value)
    if reference is None:
        return None
    return reference, slice_value.value


def _mark_subscript_cross_write(
    state: ScanState, module: Module, target: ast.Subscript
) -> None:
    key = _dict_subscript_key(target)
    if key is None:
        return
    reference, attribute = key
    _mark_reference_ambiguous(state, module, reference, attribute)


def _mark_cross_write(state: ScanState, module: Module, target: ast.AST) -> None:
    if isinstance(target, ast.Attribute):
        _mark_attr_cross_write(state, module, target)
    elif isinstance(target, ast.Subscript):
        _mark_subscript_cross_write(state, module, target)


def _mark_cross_write_call(state: ScanState, module: Module, node: ast.Call) -> None:
    if len(node.args) < 2:
        return
    first, second = node.args[0], node.args[1]
    if not isinstance(second, ast.Constant) or not isinstance(second.value, str):
        return
    _mark_reference_ambiguous(state, module, first, second.value)


def _write_targets(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, (ast.Assign, ast.Delete)):
        return list(node.targets)
    if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        return [node.target]
    return []


def _process_cross_write_node(
    state: ScanState, module: Module, node: ast.AST
) -> None:
    if isinstance(node, ast.Call):
        _mark_cross_write_call(state, module, node)
        return
    for target in _write_targets(node):
        _mark_cross_write(state, module, target)


def _collect_cross_module_writes(state: ScanState) -> None:
    for module in state.by_relative.values():
        for node in ast.walk(module.tree):
            _process_cross_write_node(state, module, node)


def _collect_global_mutations(state: ScanState) -> None:
    mutated: set[str] = set()
    for module in state.by_relative.values():
        mutated.update(_declared_names(module, ast.Global))
        state.nonlocal_mutated.update(_declared_names(module, ast.Nonlocal))
    _mark_globals_ambiguous(state, mutated)
    collect_class_patches(state)
    _collect_cross_module_writes(state)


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
