"""Small AST inspection helpers for the S14 guard."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterator

from .models import (
    EXCEPTION_ATTRS,
    UNSAFE_NODE_TYPES,
    Binding,
    Module,
)

LITERAL_TYPES = (str, int, float, bool, type(None))


def unparse(node: ast.AST) -> str:
    return ast.unparse(node)


def _is_literal_constant(node: ast.Constant) -> bool:
    return isinstance(node.value, LITERAL_TYPES)


def _is_tuple_literal(node: ast.Tuple) -> bool:
    return all(is_immutable_literal(elt) for elt in node.elts)


def _is_joined_constant(node: ast.JoinedStr) -> bool:
    return all(isinstance(value, ast.Constant) for value in node.values)


def _is_binop_literal(node: ast.BinOp) -> bool:
    return is_immutable_literal(node.left) and is_immutable_literal(node.right)


def _is_unary_literal(node: ast.UnaryOp) -> bool:
    return is_immutable_literal(node.operand)


def _is_immutable_collection_call(node: ast.Call) -> bool:
    if not isinstance(node.func, ast.Name):
        return False
    if node.func.id not in {"frozenset", "tuple"}:
        return False
    return all(_is_collection_element(arg) for arg in node.args)


def _is_collection_element(node: ast.AST) -> bool:
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        return all(_is_collection_element(item) for item in node.elts)
    return is_immutable_literal(node)


def is_immutable_literal(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return _is_literal_constant(node)
    if isinstance(node, ast.Tuple):
        return _is_tuple_literal(node)
    if isinstance(node, ast.JoinedStr):
        return _is_joined_constant(node)
    if isinstance(node, ast.BinOp):
        return _is_binop_literal(node)
    if isinstance(node, ast.UnaryOp):
        return _is_unary_literal(node)
    if isinstance(node, ast.Call):
        return _is_immutable_collection_call(node)
    return False


def iter_scope_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield nodes in one lexical scope; nested definitions are excluded."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, UNSAFE_NODE_TYPES):
            continue
        yield child
        yield from iter_scope_nodes(child)


def _definition_header_roots(boundary: ast.AST) -> list[ast.AST]:
    if isinstance(boundary, ast.Lambda):
        return [boundary.args]
    if isinstance(boundary, (ast.FunctionDef, ast.AsyncFunctionDef)):
        roots: list[ast.AST] = [boundary.args]
        roots.extend(boundary.decorator_list)
        if boundary.returns is not None:
            roots.append(boundary.returns)
        roots.extend(getattr(boundary, "type_params", ()))
        return roots
    if isinstance(boundary, ast.ClassDef):
        roots = [*boundary.bases, *boundary.decorator_list]
        roots.extend(keyword.value for keyword in boundary.keywords)
        roots.extend(getattr(boundary, "type_params", ()))
        return roots
    return []


def _iter_header_tree(node: ast.AST) -> Iterator[ast.AST]:
    if isinstance(node, UNSAFE_NODE_TYPES):
        for root in _definition_header_roots(node):
            yield from _iter_header_tree(root)
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _iter_header_tree(child)


def _iter_binding_children(node: ast.AST) -> Iterator[ast.AST]:
    if isinstance(
        node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    ):
        yield from node.body
        return
    yield from ast.iter_child_nodes(node)


def iter_binding_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Yield scope nodes plus nested definition headers, excluding bodies."""
    for child in _iter_binding_children(node):
        if isinstance(child, UNSAFE_NODE_TYPES):
            for root in _definition_header_roots(child):
                yield from _iter_header_tree(root)
            continue
        yield child
        yield from iter_binding_nodes(child)


def function_params(fn: ast.AST) -> list[str]:
    args = fn.args  # type: ignore[attr-defined]
    names = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
    if args.vararg is not None:
        names.append(args.vararg.arg)
    if args.kwarg is not None:
        names.append(args.kwarg.arg)
    return names


def positional_param_names(fn: ast.AST) -> list[str]:
    args = fn.args  # type: ignore[attr-defined]
    return [arg.arg for arg in args.posonlyargs + args.args]


def keyword_only_param_names(fn: ast.AST) -> list[str]:
    args = fn.args  # type: ignore[attr-defined]
    return [arg.arg for arg in args.kwonlyargs]


def parameter_defaults(fn: ast.AST) -> dict[str, ast.AST]:
    args = fn.args  # type: ignore[attr-defined]
    positional = args.posonlyargs + args.args
    defaults: dict[str, ast.AST] = {}
    if args.defaults:
        aligned = positional[-len(args.defaults) :]
        defaults.update(
            (param.arg, default)
            for param, default in zip(aligned, args.defaults, strict=True)
        )
    for param, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        if default is not None:
            defaults[param.arg] = default
    return defaults


def import_module_name(
    module: Module, target: str | None, level: int
) -> str | None:
    if level == 0:
        return target or ""
    parts = module.name.split(".") if module.name else []
    if module.relative.rsplit("/", 1)[-1] == "__init__.py":
        package = parts
    else:
        package = parts[:-1]
    if level > len(package) + 1:
        return None
    base = package[: len(package) - level + 1]
    if target:
        base.extend(target.split("."))
    return ".".join(base)


def _add_binding(
    bindings: dict[str, list[Binding]],
    name: str,
    rhs: ast.AST | None,
    kind: str,
) -> None:
    bindings[name].append((rhs, kind))


def target_bound_names(target: ast.AST) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return target_bound_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for element in target.elts:
            names |= target_bound_names(element)
        return names
    return set()


def _record_unpack_ref_target(
    bindings: dict[str, list[Binding]], target: ast.AST, value: ast.AST
) -> None:
    if isinstance(target, ast.Name):
        _add_binding(bindings, target.id, value, "unpack_ref")
        return
    if isinstance(target, ast.Starred):
        _record_unpack_ref_target(bindings, target.value, value)
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            _record_unpack_ref_target(bindings, element, value)


def has_starred_element(node: ast.AST) -> bool:
    if not isinstance(node, (ast.Tuple, ast.List)):
        return False
    return any(isinstance(element, ast.Starred) for element in node.elts)


def _can_pair_unpack(target: ast.AST, value: ast.AST) -> bool:
    if not isinstance(target, (ast.Tuple, ast.List)):
        return False
    if not isinstance(value, (ast.Tuple, ast.List)):
        return False
    if has_starred_element(target) or has_starred_element(value):
        return False
    return len(target.elts) == len(value.elts)


def _starred_target_index(node: ast.Tuple | ast.List) -> int | None:
    indexes = [
        index
        for index, element in enumerate(node.elts)
        if isinstance(element, ast.Starred)
    ]
    if len(indexes) != 1:
        return None
    return indexes[0]


def _record_unpack_fallback(
    bindings: dict[str, list[Binding]],
    target: ast.AST,
    value: ast.AST,
) -> None:
    if not isinstance(target, (ast.Tuple, ast.List)):
        _record_unpack_ref_target(bindings, target, value)
        return
    if not isinstance(value, (ast.Tuple, ast.List)):
        _record_unpack_ref_target(bindings, target, value)
        return
    if has_starred_element(value):
        _record_unpack_ref_target(bindings, target, value)
        return
    star_index = _starred_target_index(target)
    if star_index is None:
        _record_unpack_ref_target(bindings, target, value)
        return
    target_count = len(target.elts)
    value_count = len(value.elts)
    trailing_count = target_count - star_index - 1
    if value_count < target_count - 1:
        _record_unpack_ref_target(bindings, target, value)
        return
    for index in range(star_index):
        _record_unpack_pair(
            bindings, target.elts[index], value.elts[index]
        )
    slice_end = value_count - trailing_count
    synthetic = ast.List(
        elts=list(value.elts[star_index:slice_end]),
        ctx=ast.Load(),
    )
    _record_unpack_ref_target(
        bindings, target.elts[star_index], synthetic
    )
    for offset in range(1, trailing_count + 1):
        _record_unpack_pair(
            bindings,
            target.elts[target_count - offset],
            value.elts[value_count - offset],
        )


def _record_unpack_pair(
    bindings: dict[str, list[Binding]],
    target: ast.AST,
    value: ast.AST,
) -> None:
    if isinstance(target, ast.Starred):
        _record_unpack_ref_target(bindings, target, value)
        return
    if isinstance(target, ast.Name):
        _add_binding(bindings, target.id, value, "unpack_assign")
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        if _can_pair_unpack(target, value):
            for item_target, item_value in zip(
                target.elts, value.elts, strict=True  # type: ignore[arg-type]
            ):
                _record_unpack_pair(bindings, item_target, item_value)
            return
        _record_unpack_fallback(bindings, target, value)


def _record_assign_target(
    bindings: dict[str, list[Binding]], target: ast.AST, value: ast.AST
) -> None:
    if isinstance(target, ast.Name):
        _add_binding(bindings, target.id, value, "assign")
        return
    if isinstance(target, (ast.Tuple, ast.List)):
        if _can_pair_unpack(target, value):
            _record_unpack_pair(bindings, target, value)
            return
        _record_unpack_fallback(bindings, target, value)


def _record_assign(bindings: dict[str, list[Binding]], node: ast.Assign) -> None:
    for target in node.targets:
        _record_assign_target(bindings, target, node.value)


def _record_ann_assign(bindings: dict[str, list[Binding]], node: ast.AnnAssign) -> None:
    if node.value is None:
        return
    if isinstance(node.target, ast.Name):
        _add_binding(bindings, node.target.id, node.value, "ann")


def _record_aug_assign(bindings: dict[str, list[Binding]], node: ast.AugAssign) -> None:
    if isinstance(node.target, ast.Name):
        _add_binding(bindings, node.target.id, None, "aug")


def _record_target_names(
    bindings: dict[str, list[Binding]],
    target: ast.AST | None,
    kind: str,
) -> None:
    if target is None:
        return
    for element in ast.walk(target):
        if isinstance(element, ast.Name):
            _add_binding(bindings, element.id, None, kind)


def _record_loop(bindings: dict[str, list[Binding]], node: ast.AST) -> None:
    for name in target_bound_names(node.target):  # type: ignore[attr-defined]
        _add_binding(bindings, name, node.iter, "loop")  # type: ignore[attr-defined]


def _record_with(bindings: dict[str, list[Binding]], node: ast.AST) -> None:
    for item in node.items:  # type: ignore[attr-defined]
        _record_target_names(bindings, item.optional_vars, "with")


def _record_except(bindings: dict[str, list[Binding]], node: ast.ExceptHandler) -> None:
    if node.name:
        _add_binding(bindings, node.name, None, "except")


def _record_walrus(bindings: dict[str, list[Binding]], node: ast.NamedExpr) -> None:
    if isinstance(node.target, ast.Name):
        _add_binding(bindings, node.target.id, node.value, "walrus")


def _record_match(bindings: dict[str, list[Binding]], node: ast.AST) -> None:
    if node.name:  # type: ignore[attr-defined]
        _add_binding(bindings, node.name, None, "match")  # type: ignore[attr-defined]


def _record_match_mapping(
    bindings: dict[str, list[Binding]], node: ast.MatchMapping
) -> None:
    if node.rest:
        _add_binding(bindings, node.rest, None, "match")


def _record_decl(bindings: dict[str, list[Binding]], node: ast.AST) -> None:
    kind = type(node).__name__.lower()
    for name in node.names:  # type: ignore[attr-defined]
        _add_binding(bindings, name, None, kind)


def _record_local_import(
    bindings: dict[str, list[Binding]], node: ast.Import
) -> None:
    for alias in node.names:
        if alias.asname:
            local, full = alias.asname, alias.name
        else:
            local = alias.name.split(".")[0]
            full = local
        _add_binding(bindings, local, None, f"local_module:{full}")


def _record_type_alias(
    bindings: dict[str, list[Binding]], node: ast.AST
) -> None:
    name = node.name  # type: ignore[attr-defined]
    if isinstance(name, ast.Name):
        _add_binding(bindings, name.id, None, "type_alias")


def _record_local_import_from(
    bindings: dict[str, list[Binding]], node: ast.ImportFrom
) -> None:
    module = "." * node.level + (node.module or "")
    for alias in node.names:
        if alias.name == "*":
            continue
        local = alias.asname or alias.name
        kind = f"local_import:{module}:{alias.name}"
        _add_binding(bindings, local, None, kind)


BINDING_HANDLERS = {
    ast.Assign: _record_assign,
    ast.AnnAssign: _record_ann_assign,
    ast.AugAssign: _record_aug_assign,
    ast.For: _record_loop,
    ast.AsyncFor: _record_loop,
    ast.With: _record_with,
    ast.AsyncWith: _record_with,
    ast.ExceptHandler: _record_except,
    ast.NamedExpr: _record_walrus,
    ast.MatchAs: _record_match,
    ast.MatchStar: _record_match,
    ast.MatchMapping: _record_match_mapping,
    ast.Global: _record_decl,
    ast.Nonlocal: _record_decl,
    ast.Import: _record_local_import,
    ast.ImportFrom: _record_local_import_from,
}
if hasattr(ast, "TypeAlias"):
    BINDING_HANDLERS[ast.TypeAlias] = _record_type_alias


def _record_scope_node(
    bindings: dict[str, list[Binding]], node: ast.AST
) -> None:
    handler = BINDING_HANDLERS.get(type(node))
    if handler is not None:
        handler(bindings, node)


def _record_nested_definitions(
    bindings: dict[str, list[Binding]], node: ast.AST
) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _add_binding(bindings, child.name, None, "definition")
            continue
        if isinstance(child, ast.Lambda):
            continue
        _record_nested_definitions(bindings, child)


def bindings_map(fn: ast.AST) -> dict[str, list[Binding]]:
    bindings: dict[str, list[Binding]] = defaultdict(list)
    for node in iter_binding_nodes(fn):
        _record_scope_node(bindings, node)
    _record_nested_definitions(bindings, fn)
    return bindings


def detail_leaves(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.Dict):
        return _dict_leaves(node)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return _sequence_leaves(node)
    return [node]


def _dict_leaves(node: ast.Dict) -> list[ast.AST]:
    leaves: list[ast.AST] = []
    for key, value in zip(node.keys, node.values):
        if key is not None:
            leaves.extend(detail_leaves(key))
        if value is not None:
            leaves.extend(detail_leaves(value))
    return leaves


def _sequence_leaves(node: ast.List | ast.Tuple | ast.Set) -> list[ast.AST]:
    leaves: list[ast.AST] = []
    for element in node.elts:
        leaves.extend(detail_leaves(element))
    return leaves


def is_import_builtins_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if not isinstance(node.func, ast.Name) or node.func.id != "__import__":
        return False
    if not node.args or node.keywords:
        return False
    first = node.args[0]
    return isinstance(first, ast.Constant) and first.value == "builtins"


def getattr_call_attr_shape(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if len(node.args) not in {2, 3} or node.keywords:
        return None
    attr = node.args[1]
    if not isinstance(attr, ast.Constant) or not isinstance(attr.value, str):
        return None
    return attr.value


def getattr_call_attr(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if not isinstance(node.func, ast.Name) or node.func.id != "getattr":
        return None
    return getattr_call_attr_shape(node)


def is_vars_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if not isinstance(node.func, ast.Name) or node.func.id != "vars":
        return False
    return len(node.args) == 1 and not node.keywords


def _constant_mutation_key(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Constant):
        return None
    if not isinstance(node.value, str):
        return None
    if node.value not in EXCEPTION_ATTRS:
        return None
    return node.value


def _base_subscript_mutation_attr(base: ast.AST) -> str | None:
    if is_vars_call(base):
        return "vars"
    if not isinstance(base, ast.Attribute):
        return None
    if base.attr in EXCEPTION_ATTRS:
        return base.attr
    return None


def _subscript_mutation_attr(target: ast.Subscript) -> str | None:
    key = _constant_mutation_key(target.slice)
    if key is not None:
        return key
    return _base_subscript_mutation_attr(target.value)


def mutation_attr(target: ast.AST) -> str | None:
    if isinstance(target, ast.Attribute):
        return target.attr if target.attr in EXCEPTION_ATTRS else None
    if isinstance(target, ast.Subscript):
        return _subscript_mutation_attr(target)
    return None
