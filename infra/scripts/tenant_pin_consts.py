#!/usr/bin/env python3
"""Package const resolution and shadowing helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from tenant_pin_lexer import _match_pair, _nesting_delta
from tenant_pin_literals import _string_literal_value

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

CONTEXT_SQL_ARG = re.compile(
    r"\b(?:QueryContext|QueryRowContext|ExecContext)\s*\(\s*"
    r"(?:[^(),]|\([^()]*\))*,\s*([^\W\d]\w*)\s*[,)]"
)
PLAIN_SQL_ARG = re.compile(
    r"\b(?:Query|QueryRow|Exec)\s*\(\s*([^\W\d]\w*)\s*[,)]"
)
CONST_DECL = re.compile(
    r'^[ \t]*(?:const[ \t]+|var[ \t]+)?([^\W\d]\w*)[ \t]*(?:string[ \t]*)?=[ \t]*'
    r'("(?:[^"\\]|\\.)*"|`[^`]*`)(?![ \t]*\+)',
    re.MULTILINE,
)
GROUPED_DECL = re.compile(r"\b(?:var|const)\s*\(")


def _line_depths(masked: str) -> dict[int, int]:
    """Brace depth at the start of every line."""
    depths = {0: 0}
    depth = 0
    for index, char in enumerate(masked):
        depth += _nesting_delta(char, "{", "}")
        if char == "\n":
            depths[index + 1] = depth
    return depths


def _package_consts(masked: str, nocomment: str) -> dict[str, str]:
    """Package-level string const/var values, for resolving SQL arguments."""
    depths = _line_depths(masked)
    consts: dict[str, str] = {}
    for match in CONST_DECL.finditer(nocomment):
        prefix = slice(match.start(), match.start(1))
        if masked[prefix] != nocomment[prefix]:
            continue
        line = nocomment.rfind("\n", 0, match.start()) + 1
        if depths.get(line, 1) == 0:
            consts[match.group(1)] = _string_literal_value(match.group(2))
    return consts


def _sql_const_uses(code: str) -> list[tuple[str, int]]:
    """Bare const names and offsets in the SQL argument position of a call."""
    uses: list[tuple[str, int]] = []
    for pattern in (CONTEXT_SQL_ARG, PLAIN_SQL_ARG):
        uses.extend(
            (match.group(1), match.start(1)) for match in pattern.finditer(code)
        )
    return uses


def _split_grouped_specs(body: str) -> list[tuple[int, str]]:
    """Split a grouped ``var``/``const`` body into top-level specs."""
    specs: list[tuple[int, str]] = []
    depth = 0
    start = 0
    for index, char in enumerate(body):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and char in "\n;":
            specs.append((start, body[start:index]))
            start = index + 1
    specs.append((start, body[start:]))
    return [(pos, text) for pos, text in specs if text.strip()]


_LEADING_IDENT = re.compile(r"[^\W\d]\w*")


def _grouped_spec_names(spec: str) -> set[str]:
    head = spec.split("=", 1)[0]
    names: set[str] = set()
    for item in _lhs_items(head):
        match = _LEADING_IDENT.match(item)
        if match is not None:
            names.add(match.group(0))
    return names


def _grouped_match_offsets(
    code: str, match: re.Match[str], name: str
) -> list[int]:
    opening = code.find("(", match.start())
    closing = _match_pair(code, opening, "(", ")")
    if closing == -1:
        return []
    body = code[opening + 1:closing]
    return [
        opening + 1 + start
        for start, spec in _split_grouped_specs(body)
        if name in _grouped_spec_names(spec)
    ]


def _grouped_binding_offsets(name: str, code: str) -> list[int]:
    """Offsets where a grouped ``var (...)`` / ``const (...)`` binds ``name``."""
    offsets: list[int] = []
    for match in GROUPED_DECL.finditer(code):
        offsets.extend(_grouped_match_offsets(code, match, name))
    return offsets


_ASSIGN_OP = re.compile(
    r"(?<![=!<>])(?:[+\-*/%&|^]|<<|>>|&\^)?:?=(?!=)"
)


def _assignment_lhs(code: str, operator_start: int) -> str:
    """Text of the assignment's LHS before ``operator_start``."""
    line_start = max(
        code.rfind(char, 0, operator_start) for char in "\n;{}"
    ) + 1
    start = line_start
    while start > 0:
        prior_end = start - 1
        prior_start = code.rfind("\n", 0, prior_end) + 1
        if not code[prior_start:prior_end].rstrip().endswith(","):
            break
        start = prior_start
    lhs = code[start:operator_start].strip()
    return re.sub(r"^(?:if|for|switch|case|else)\b\s*", "", lhs)


def _lhs_items(lhs: str) -> list[str]:
    """Split an assignment LHS on top-level commas."""
    items: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(lhs):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            items.append(lhs[start:index].strip())
            start = index + 1
    items.append(lhs[start:].strip())
    return items


def _assignment_offsets(name: str, code: str) -> list[tuple[int, bool]]:
    """Offsets where ``name`` is a bare LHS item, and whether it is ``:=``."""
    offsets: list[tuple[int, bool]] = []
    for match in _ASSIGN_OP.finditer(code):
        lhs = _assignment_lhs(code, match.start())
        if name in _lhs_items(lhs):
            offsets.append((match.end(), match.group(0).endswith(":=")))
    return offsets


def _declaration_offsets(name: str, code: str) -> list[int]:
    """Offsets where a local declaration binds ``name``."""
    ident = r"[^\W\d]\w*"
    word = re.escape(name)
    offsets = [
        match.end()
        for match in re.finditer(
            rf"\b(?:var|const)\s+(?:{ident}[ \t]*,[ \t]*)*{word}\b",
            code,
        )
    ]
    offsets.extend(
        offset for offset, declaration in _assignment_offsets(name, code)
        if declaration
    )
    return offsets + _grouped_binding_offsets(name, code)


def _binding_offsets(name: str, code: str) -> list[int]:
    """Offsets in the body where a local declaration binds ``name``."""
    return _declaration_offsets(name, code)


def _split_parameter_items(params: str) -> list[str]:
    """Split a masked Go parameter list on its top-level commas."""
    text = params.strip()
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    items: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            items.append(text[start:index])
            start = index + 1
    items.append(text[start:])
    return items


_PARAM_NAME = re.compile(r"\s*([^\W\d]\w*)")


def _parameter_names(params: str) -> set[str]:
    """Bound parameter names, ignoring package-qualified type selectors."""
    names: set[str] = set()
    for item in _split_parameter_items(params):
        text = item.lstrip()
        match = _PARAM_NAME.match(text)
        if match is None:
            continue
        if text[match.end():].startswith("."):
            continue
        names.add(match.group(1))
    return names


def _local_binding(code: str, name: str, params: str = "") -> bool:
    """True when parameters or ``code`` declare/assign the bare identifier."""
    if params and name in _parameter_names(params):
        return True
    word = re.escape(name)
    if re.search(rf"\b(?:var|const)\s+(?:[^\W\d]\w*\s*,\s*)*{word}\b", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*(?:,\s*[^\W\d]\w*\s*)*:=", code):
        return True
    if re.search(rf"(?<![\w.]){word}\s*=(?!=)", code):
        return True
    return bool(_grouped_binding_offsets(name, code))


def _package_reassign_offsets(
    name: str, code: str, declarations: list[int]
) -> list[int]:
    """Bare assignments that mutate a package binding outside a local shadow."""
    offsets: list[int] = []
    for offset, declaration in _assignment_offsets(name, code):
        if declaration:
            continue
        if any(start <= offset <= _block_end(code, start) for start in declarations):
            continue
        offsets.append(offset)
    return offsets


def _brace_depth(code: str, limit: int) -> int:
    depth = 0
    for char in code[:limit]:
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
    return depth


def _block_scan_step(char: str, depth: int, base: int) -> tuple[int, bool]:
    if char == "{":
        return depth + 1, False
    if char != "}":
        return depth, False
    return depth - 1, depth - 1 < base


def _block_end(code: str, offset: int) -> int:
    base = _brace_depth(code, offset)
    depth = base
    for index in range(offset, len(code)):
        depth, closed = _block_scan_step(code[index], depth, base)
        if closed:
            return index
    return len(code) - 1


def _binding_shadows(code: str, offset: int, position: int) -> bool:
    if offset > position:
        return False
    return position <= _block_end(code, offset)


def _parameter_shadows(name: str, params: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(name)}\b", params) is not None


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
    if _parameter_shadows(name, unit.params):
        return True
    declarations = _declaration_offsets(name, code)
    if _declared_shadow(code, declarations, position):
        return True
    return _package_reassigned(name, code, declarations, position)


def _resolved_consts(code: str, unit: Unit, consts: dict[str, str]) -> list[str]:
    """Package const values the unit uses as SQL, minus names it shadows."""
    values: list[str] = []
    seen: set[str] = set()
    for name, position in _sql_const_uses(code):
        if name in seen:
            continue
        if name not in consts:
            continue
        if _shadowed_at(name, unit, code, position):
            continue
        values.append(consts[name])
        seen.add(name)
    return values
