#!/usr/bin/env python3
"""Package const resolution and shadowing helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from tenant_pin_scope import (  # noqa: F401 - re-exported for existing callers
    _assignment_lhs,
    _binding_end,
    _effective_params,
    _effective_result_names,
    _local_binding,
    _named_result_names,
    _parameter_shadows,
    _unit_scope,
)
from tenant_pin_specs import (  # noqa: F401 - _package_consts is re-exported
    _grouped_binding_offsets,
    _lhs_items,
    _package_consts,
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
_ASSIGN_OP = re.compile(
    r"(?<![=!<>])(?:[+\-*/%&|^]|<<|>>|&\^)?:?=(?!=)"
)


def _sql_const_uses(code: str) -> list[tuple[str, int]]:
    """Bare const names and offsets in the SQL argument position of a call."""
    return [
        (match.group(1), match.start(1))
        for pattern in (CONTEXT_SQL_ARG, PLAIN_SQL_ARG)
        for match in pattern.finditer(code)
    ]


def _assignment_entry(
    name: str, code: str, match: re.Match[str]
) -> tuple[int, bool] | None:
    lhs = _assignment_lhs(code, match.start())
    if name not in _lhs_items(lhs):
        return None
    return match.end(), match.group(0).endswith(":=")


def _assignment_offsets(name: str, code: str) -> list[tuple[int, bool]]:
    """Offsets where ``name`` is a bare LHS item, and whether it is ``:=``."""
    entries = (
        _assignment_entry(name, code, match)
        for match in _ASSIGN_OP.finditer(code)
    )
    return [entry for entry in entries if entry is not None]


def _declaration_offsets(name: str, code: str) -> list[int]:
    """Offsets where a local declaration binds ``name``."""
    ident = r"[^\W\d]\w*"
    word = re.escape(name)
    pattern = re.compile(
        rf"\b(?:var|const)\s+(?:{ident}[ \t]*,[ \t]*)*{word}\b"
    )
    offsets = [match.end() for match in pattern.finditer(code)]
    declared = (
        offset
        for offset, declaration in _assignment_offsets(name, code)
        if declaration
    )
    offsets.extend(declared)
    offsets.extend(_grouped_binding_offsets(name, code))
    return offsets


def _binding_offsets(name: str, code: str) -> list[int]:
    """Offsets in the body where a local declaration binds ``name``."""
    return _declaration_offsets(name, code)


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
    name: str, code: str, declarations: list[int]
) -> list[int]:
    """Bare assignments that mutate a package binding outside a local shadow."""
    return [
        offset
        for offset, declaration in _assignment_offsets(name, code)
        if _reassigned_outside_shadow(offset, declaration, code, declarations)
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
    name: str, code: str, declarations: list[int], position: int
) -> bool:
    return any(
        offset <= position
        for offset in _package_reassign_offsets(name, code, declarations)
    )


def _shadowed_at(name: str, unit: Unit, code: str, position: int) -> bool:
    """True when a local binding or package reassignment hides the const."""
    scope = _unit_scope(unit)
    if _parameter_shadows(name, scope.params, scope.result_names):
        return True
    declarations = _declaration_offsets(name, code)
    if _declared_shadow(code, declarations, position):
        return True
    return _package_reassigned(name, code, declarations, position)


def _resolved_use(
    name: str,
    position: int,
    context: tuple[Unit, str, dict[str, str], set[str]],
) -> list[str]:
    unit, code, consts, seen = context
    if name in seen:
        return []
    if name not in consts:
        return []
    if _shadowed_at(name, unit, code, position):
        return []
    seen.add(name)
    return [consts[name]]


def _resolved_consts(code: str, unit: Unit, consts: dict[str, str]) -> list[str]:
    """Package const values the unit uses as SQL, minus names it shadows."""
    values: list[str] = []
    seen: set[str] = set()
    context = (unit, code, consts, seen)
    for name, position in _sql_const_uses(code):
        values.extend(_resolved_use(name, position, context))
    return values
