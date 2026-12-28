#!/usr/bin/env python3
"""Parameter, result, and local binding scope helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable, NamedTuple

from tenant_pin_header import _ASSIGN_OP, _assignment_lhs
from tenant_pin_lexer import _match_pair
from tenant_pin_specs import (
    GROUPED_DECL,
    _IDENT_FULL,
    _grouped_binding_offsets,
    _grouped_spec_names,
    _lhs_items,
    _split_grouped_specs,
    _top_level_spans,
)

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

_PARAM_NAME = re.compile(r"\s*([^\W\d]\w*)")
_RESULT_TYPE_KEYWORDS = frozenset(
    {"map", "chan", "func", "struct", "interface"}
)
_DECL_NAMES = re.compile(
    r"\b(?:var|const)\s+((?:[^\W\d]\w*\s*,\s*)*[^\W\d]\w*)"
)


class UnitScope(NamedTuple):
    """Effective parameters, named results, and enclosing locals."""

    params: str
    result_names: frozenset[str]
    enclosing_local_names: frozenset[str] = frozenset()


def _strip_outer_parens(text: str) -> str:
    if not text.startswith("("):
        return text
    if not text.endswith(")"):
        return text
    return text[1:-1]


def _split_parameter_items(params: str) -> list[str]:
    """Split a masked Go parameter list on its top-level commas."""
    text = _strip_outer_parens(params.strip())
    return [text[start:end] for start, end in _top_level_spans(text)]


def _parameter_name(item: str) -> str | None:
    text = item.lstrip()
    match = _PARAM_NAME.match(text)
    if match is None:
        return None
    if text[match.end():].startswith("."):
        return None
    return match.group(1)


def _parameter_names(params: str) -> set[str]:
    """Bound parameter names, ignoring package-qualified type selectors."""
    names = (_parameter_name(item) for item in _split_parameter_items(params))
    return {name for name in names if name is not None}


def _combined_params(groups: tuple[str, ...]) -> str:
    """One syntactically valid parameter list from several parenthesized groups."""
    bodies = [_strip_outer_parens(group.strip()).strip() for group in groups]
    return f"({', '.join(body for body in bodies if body)})"


def _effective_params(unit: Unit) -> str:
    """Own and lexically enclosing parameter lists as one list."""
    return _combined_params((unit.params, *unit.enclosing_params))


def _effective_result_names(unit: Unit) -> frozenset[str]:
    """Own and lexically enclosing named result parameters."""
    return unit.result_names | unit.enclosing_result_names


def _unit_scope(unit: Unit) -> UnitScope:
    return UnitScope(
        _effective_params(unit),
        _effective_result_names(unit),
        unit.enclosing_local_names,
    )


def _call_site_scope(unit: Unit) -> UnitScope:
    return UnitScope(
        _combined_params(unit.enclosing_params),
        unit.enclosing_result_names,
        unit.enclosing_local_names,
    )


def _named_result_item(item: str) -> bool:
    """True when one result-list item declares a name, not just a type."""
    text = item.strip()
    match = _PARAM_NAME.match(text)
    if match is None:
        return False
    if match.group(1) in _RESULT_TYPE_KEYWORDS:
        return False
    rest = text[match.end():]
    if not rest:
        return False
    trimmed = rest.lstrip()
    if trimmed.startswith("."):
        return False
    return rest[0].isspace()


def _named_result_name(item: str) -> str | None:
    """The declared name in a clearly named result item, or ``None``."""
    if not _named_result_item(item):
        return None
    match = _PARAM_NAME.match(item.strip())
    if match is None:
        return None
    return match.group(1)


def _grouped_result_name(item: str, is_named: bool) -> str | None:
    if is_named:
        return None
    bare = item.strip()
    if _IDENT_FULL.fullmatch(bare) is None:
        return None
    return bare


def _result_list_items(text: str) -> list[str] | None:
    if not text.startswith("("):
        return None
    closing = _match_pair(text, 0, "(", ")")
    if closing == -1:
        return None
    return [
        text[1 + start:1 + end]
        for start, end in _top_level_spans(text[1:closing])
    ]


def _explicit_result_names(items: list[str]) -> set[str]:
    names = (_named_result_name(item) for item in items)
    return {name for name in names if name is not None}


def _leading_result_names(items: list[str], named: list[bool]) -> set[str]:
    names = (
        _grouped_result_name(item, flag)
        for item, flag in zip(items[:-1], named[:-1])
    )
    return {name for name in names if name is not None}


def _named_result_names(tail: str) -> frozenset[str]:
    """Names declared by a parenthesized named result list; empty otherwise."""
    items = _result_list_items(tail.strip())
    if items is None:
        return frozenset()
    named = [_named_result_item(item) for item in items]
    if not any(named):
        return frozenset()
    explicit = _explicit_result_names(items)
    leading = _leading_result_names(items, named)
    return frozenset(explicit | leading)


def _bound_by_params(name: str, params: str) -> bool:
    if not params:
        return False
    return name in _parameter_names(params)


def _local_binding(
    code: str,
    name: str,
    params: str = "",
    result_names: frozenset[str] = frozenset(),
) -> bool:
    """True when parameters or ``code`` declare/assign the bare identifier."""
    if name in result_names:
        return True
    if _bound_by_params(name, params):
        return True
    word = re.escape(name)
    if re.search(rf"\b(?:var|const)\s+(?:[^\W\d]\w*\s*,\s*)*{word}\b", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*(?:,\s*[^\W\d]\w*\s*)*:=", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*=(?!=)", code):
        return True
    return bool(_grouped_binding_offsets(name, code))


def _local_binding_in_scope(code: str, name: str, scope: UnitScope) -> bool:
    if name in scope.enclosing_local_names:
        return True
    return _local_binding(code, name, scope.params, scope.result_names)


def _parameter_shadows(
    name: str, params: str, result_names: frozenset[str] = frozenset()
) -> bool:
    if name in result_names:
        return True
    return name in _parameter_names(params)


def _lhs_ident_names(lhs: str) -> set[str]:
    items = _lhs_items(lhs)
    return {
        item for item in items if _IDENT_FULL.fullmatch(item) is not None
    }


def _short_decl_names(code: str, match: re.Match[str]) -> set[str]:
    if not match.group(0).endswith(":="):
        return set()
    return _lhs_ident_names(_assignment_lhs(code, match.start()))


def _short_declaration_names(code: str) -> set[str]:
    groups = (
        _short_decl_names(code, match)
        for match in _ASSIGN_OP.finditer(code)
    )
    return {name for group in groups for name in group}


def _declared_names(code: str) -> set[str]:
    groups = (
        _lhs_ident_names(match.group(1))
        for match in _DECL_NAMES.finditer(code)
    )
    return {name for group in groups for name in group}


def _grouped_names_for_match(
    code: str, match: re.Match[str]
) -> set[str]:
    opening = code.find("(", match.start())
    closing = _match_pair(code, opening, "(", ")")
    if closing == -1:
        return set()
    specs = _split_grouped_specs(code[opening + 1:closing])
    return {
        name
        for _, spec in specs
        for name in _grouped_spec_names(spec)
    }


def _grouped_binding_names(code: str) -> set[str]:
    groups = (
        _grouped_names_for_match(code, match)
        for match in GROUPED_DECL.finditer(code)
    )
    return {name for group in groups for name in group}


def _local_binding_names(code: str) -> frozenset[str]:
    """Names locally declared/assigned in ``code``."""
    names = _short_declaration_names(code)
    names.update(_declared_names(code))
    names.update(_grouped_binding_names(code))
    return frozenset(names)


def _offset_in_body(offset: int, start: int, end: int) -> bool:
    if offset < start:
        return False
    return offset <= end


def _unit_raw_newlines(
    unit: Unit, raw_newlines: frozenset[int]
) -> frozenset[int]:
    start, end = unit.body
    return frozenset(
        offset - start
        for offset in raw_newlines
        if _offset_in_body(offset, start, end)
    )


def _propagate_local_names(
    unit: Unit, inherited: frozenset[str] = frozenset()
) -> None:
    unit.enclosing_local_names = inherited
    child_inherited = inherited | unit.local_names
    for child in unit.children:
        _propagate_local_names(child, child_inherited)


def _flatten(roots: list[Unit]) -> list[Unit]:
    """Every unit, parents before their children."""
    units: list[Unit] = []
    for root in roots:
        units.append(root)
        units.extend(_flatten(root.children))
    return units


def _initialize_unit_scopes(
    roots: list[Unit],
    masked: str,
    raw_newlines: frozenset[int],
    own_masked: Callable[[str, Unit], str],
) -> None:
    units = _flatten(roots)
    for unit in units:
        code = own_masked(masked, unit)
        unit.local_names = _local_binding_names(code)
        unit.raw_newlines = _unit_raw_newlines(unit, raw_newlines)
    for root in roots:
        _propagate_local_names(root)


def _line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1
