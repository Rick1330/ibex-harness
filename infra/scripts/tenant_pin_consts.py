#!/usr/bin/env python3
"""Package const resolution and shadowing helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

from tenant_pin_header import (  # noqa: F401 - re-exported for callers
    _ASSIGN_OP,
    _assignment_lhs,
    _binding_end,
    _header_body_brace,
    _header_kind,
)
from tenant_pin_locals import _local_binding  # noqa: F401 - re-exported
from tenant_pin_scope import (  # noqa: F401 - re-exported for callers
    _effective_params,
    _effective_result_names,
    _named_result_names,
    _parameter_shadows,
    _unit_scope,
)
from tenant_pin_grouped import _grouped_binding_offsets, _lhs_items
from tenant_pin_specs import (  # noqa: F401 - _package_consts is re-exported
    SpecScan,
    SpecTexts,
    _nesting_depths,
    _package_consts,
    _spec_end,
)

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

CONTEXT_SQL_ARG = re.compile(
    r"\b(?:QueryContext|QueryRowContext|ExecContext)\s*\(\s*"
    r"(?:[^(),]|\([^()]*\))*,\s*([^\W\d]\w*)\s*[,)]"
)
PLAIN_SQL_ARG = re.compile(
    r"\b(?:Query|QueryRow|Exec)\s*\(\s*([^\W\d]\w*)\s*[,)]"
)


class _ResolveContext(NamedTuple):
    unit: Unit
    scan: SpecScan
    consts: dict[str, str]
    seen: set[str]


def _sql_const_uses(code: str) -> list[tuple[str, int]]:
    """Bare const names and offsets in the SQL argument position of a call."""
    return [
        (match.group(1), match.start(1))
        for pattern in (CONTEXT_SQL_ARG, PLAIN_SQL_ARG)
        for match in pattern.finditer(code)
    ]


def _is_top_semicolon(scan: SpecScan, position: int, base: int) -> bool:
    if scan.masked[position] != ";":
        return False
    return scan.depths[position] == base


def _next_semicolon(scan: SpecScan, start: int, limit: int) -> int:
    base = scan.depths[start]
    return next(
        (
            position
            for position in range(start, limit)
            if _is_top_semicolon(scan, position, base)
        ),
        -1,
    )


def _declaration_scope_end(scan: SpecScan, start: int) -> int:
    kind = _header_kind(scan.masked, start)
    if kind is None:
        return _spec_end(scan, start)
    body = _header_body_brace(scan.masked, start, kind)
    if body == -1:
        return _spec_end(scan, start)
    semicolon = _next_semicolon(scan, start, body)
    if semicolon == -1:
        return body
    return semicolon


def _assignment_entry(
    name: str, scan: SpecScan, match: re.Match[str]
) -> tuple[int, bool] | None:
    code = scan.masked
    lhs = _assignment_lhs(code, match.start())
    if name not in _lhs_items(lhs):
        return None
    if not match.group(0).endswith(":="):
        return match.end(), False
    return _declaration_scope_end(scan, match.end()), True


def _assignment_offsets(
    name: str, scan: SpecScan
) -> list[tuple[int, bool]]:
    """Offsets where ``name`` is a bare LHS item, and whether it is ``:=``."""
    entries = (
        _assignment_entry(name, scan, match)
        for match in _ASSIGN_OP.finditer(scan.masked)
    )
    return [entry for entry in entries if entry is not None]


def _declaration_offsets(name: str, scan: SpecScan) -> list[int]:
    """Offsets where a local declaration binds ``name``."""
    code = scan.masked
    ident = r"[^\W\d]\w*"
    word = re.escape(name)
    pattern = re.compile(
        rf"\b(?:var|const)\s+(?:{ident}[ \t]*,[ \t]*)*{word}\b"
    )
    offsets = [match.end() for match in pattern.finditer(code)]
    declared = (
        offset
        for offset, declaration in _assignment_offsets(name, scan)
        if declaration
    )
    offsets.extend(declared)
    offsets.extend(
        _grouped_binding_offsets(
            name, code, scan.texts.raw_newlines, scan.texts.nocomment
        )
    )
    return offsets


def _binding_offsets(name: str, code: str) -> list[int]:
    """Offsets in the body where a local declaration binds ``name``."""
    scan = SpecScan(code, SpecTexts(), _nesting_depths(code))
    return _declaration_offsets(name, scan)


def _reassigned_outside_shadow(
    offset: int,
    declaration: bool,
    code: str,
    declarations: list[int],
) -> bool:
    if declaration:
        return False
    in_shadow = any(
        start <= offset <= _binding_end(code, start)
        for start in declarations
    )
    if in_shadow:
        return False
    return True


def _package_reassign_offsets(
    name: str, scan: SpecScan, declarations: list[int]
) -> list[int]:
    """Bare assignments that mutate a package binding outside a local shadow."""
    return [
        offset
        for offset, declaration in _assignment_offsets(name, scan)
        if _reassigned_outside_shadow(
            offset, declaration, scan.masked, declarations
        )
    ]


def _binding_shadows(code: str, offset: int, position: int) -> bool:
    if offset > position:
        return False
    return position <= _binding_end(code, offset)


def _declared_shadow(
    code: str, declarations: list[int], position: int
) -> bool:
    return any(
        _binding_shadows(code, offset, position) for offset in declarations
    )


def _package_reassigned(
    name: str, scan: SpecScan, declarations: list[int], position: int
) -> bool:
    return any(
        offset <= position
        for offset in _package_reassign_offsets(name, scan, declarations)
    )


def _shadowed_at(
    name: str, unit: Unit, scan: SpecScan, position: int
) -> bool:
    """True when a local binding or package reassignment hides the const."""
    scope = _unit_scope(unit)
    if _parameter_shadows(name, scope.params, scope.result_names):
        return True
    if name in scope.enclosing_local_names:
        return True
    declarations = _declaration_offsets(name, scan)
    if _declared_shadow(scan.masked, declarations, position):
        return True
    return _package_reassigned(name, scan, declarations, position)


def _const_invalid_at(
    consts: dict[str, str], name: str, absolute_position: int
) -> bool:
    method = getattr(consts, "var_invalid_at", None)
    if method is None:
        return False
    return method(name, absolute_position)


def _resolved_use(
    name: str,
    position: int,
    context: _ResolveContext,
) -> list[str]:
    unit = context.unit
    if name in context.seen:
        return []
    if name not in context.consts:
        return []
    absolute_position = unit.body[0] + position
    if _const_invalid_at(context.consts, name, absolute_position):
        return []
    if _shadowed_at(name, unit, context.scan, position):
        return []
    context.seen.add(name)
    return [context.consts[name]]


def _resolved_consts(
    code: str,
    unit: Unit,
    consts: dict[str, str],
    text: str | None = None,
) -> list[str]:
    """Package const values the unit uses as SQL, minus names it shadows."""
    if text is None:
        text = code
    scan = SpecScan(
        code,
        SpecTexts(unit.raw_newlines, text),
        _nesting_depths(code),
    )
    values: list[str] = []
    context = _ResolveContext(unit, scan, consts, set())
    for name, position in _sql_const_uses(code):
        values.extend(_resolved_use(name, position, context))
    return values
