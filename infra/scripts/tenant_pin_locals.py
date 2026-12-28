#!/usr/bin/env python3
"""Local binding, local-name extraction, and unit scope initialization.

Local declaration names and header-scoped shadow spans feed conservative
pin-helper shadowing; nested func literals inherit only bindings visible at
their body start (plus unit-wide conservative locals).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Callable, NamedTuple

from tenant_pin_grouped import (
    _grouped_binding_names,
    _grouped_binding_offsets,
    _lhs_items,
)
from tenant_pin_header import (
    _ASSIGN_OP,
    _assignment_lhs,
    _binding_end,
    _header_kind,
)
from tenant_pin_specs import _IDENT_FULL

from tenant_pin_scope import UnitScope, _bound_by_params

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

_DECL_NAMES = re.compile(
    r"\b(?:var|const)\s+((?:[^\W\d]\w*\s*,\s*)*[^\W\d]\w*)"
)
_EMPTY_SCOPE = UnitScope("", frozenset())


class _UnitScopeSource(NamedTuple):
    """File texts and unit-view callbacks needed to initialize unit scopes."""

    masked: str
    nocomment: str
    raw_newlines: frozenset[int]
    own_masked: Callable[[str, Unit], str]
    own_text: Callable[[str, Unit], str]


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
        if match.group(0).endswith(":=")
        if _header_kind(code, match.end()) is None
    )
    return {name for group in groups for name in group}


def _header_local_entries(code: str) -> tuple[tuple[str, int, int], ...]:
    """Scoped spans of short declarations made in if/for/switch headers."""
    entries: list[tuple[str, int, int]] = []
    for match in _ASSIGN_OP.finditer(code):
        if not match.group(0).endswith(":="):
            continue
        if _header_kind(code, match.end()) is None:
            continue
        end = _binding_end(code, match.end())
        for name in _lhs_ident_names(_assignment_lhs(code, match.start())):
            entries.append((name, match.end(), end))
    return tuple(entries)


def _declared_names(code: str) -> set[str]:
    groups = (
        _lhs_ident_names(match.group(1))
        for match in _DECL_NAMES.finditer(code)
    )
    return {name for group in groups for name in group}


def _local_binding_names(
    code: str,
    raw_newlines: frozenset[int] = frozenset(),
    nocomment: str | None = None,
) -> frozenset[str]:
    """Names locally declared/assigned in ``code``."""
    names = _short_declaration_names(code)
    names.update(_declared_names(code))
    names.update(_grouped_binding_names(code, raw_newlines, nocomment))
    return frozenset(names)


def _local_binding(
    code: str,
    name: str,
    scope: UnitScope = _EMPTY_SCOPE,
) -> bool:
    """True when parameters or ``code`` declare/assign the bare identifier."""
    if name in scope.result_names:
        return True
    if _bound_by_params(name, scope.params):
        return True
    word = re.escape(name)
    if re.search(rf"\b(?:var|const)\s+(?:[^\W\d]\w*\s*,\s*)*{word}\b", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*(?:,\s*[^\W\d]\w*\s*)*:=", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*=(?!=)", code):
        return True
    return bool(
        _grouped_binding_offsets(
            name, code, scope.raw_newlines, scope.nocomment
        )
    )


def _local_binding_in_scope(
    code: str,
    name: str,
    scope: UnitScope,
) -> bool:
    if name in scope.enclosing_local_names:
        return True
    return _local_binding(code, name, scope)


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


def _visible_local_spans(
    unit: Unit, child: Unit
) -> frozenset[str]:
    offset = child.body[0] - unit.body[0]
    return frozenset(
        name
        for name, start, end in unit.local_spans
        if start <= offset <= end
    )


def _propagate_local_names(
    unit: Unit, inherited: frozenset[str] = frozenset()
) -> None:
    unit.enclosing_local_names = inherited
    base = inherited | unit.local_names
    for child in unit.children:
        child_inherited = base | _visible_local_spans(unit, child)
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
    source: _UnitScopeSource,
) -> None:
    units = _flatten(roots)
    for unit in units:
        code = source.own_masked(source.masked, unit)
        unit.own_nocomment = source.own_text(source.nocomment, unit)
        unit.raw_newlines = _unit_raw_newlines(unit, source.raw_newlines)
        unit.local_names = _local_binding_names(
            code, unit.raw_newlines, unit.own_nocomment
        )
        unit.local_spans = _header_local_entries(code)
    for root in roots:
        _propagate_local_names(root)


def _line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1
