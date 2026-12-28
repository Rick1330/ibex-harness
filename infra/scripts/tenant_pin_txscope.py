#!/usr/bin/env python3
"""Struct-tx shadow and assignment-target analysis for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from bisect import bisect_right
from typing import NamedTuple

from tenant_pin_grouped import (
    GROUPED_DECL,
    _grouped_binding_offsets,
    _lhs_items,
)
from tenant_pin_header import (
    _ASSIGN_OP,
    _assignment_lhs,
    _binding_end,
    _header_body_brace,
    _header_kind,
    _header_segment_start,
)
from tenant_pin_lexer import _match_pair
from tenant_pin_locals import _lhs_ident_names
from tenant_pin_specs import (
    SpecScan,
    _brace_depths,
    _nesting_depths,
    _spec_end,
    _spec_texts,
)


_DECL_LHS = re.compile(r"\b(?:var|const)\b")
_CASE_WORD = re.compile(r"\b(?:case|default)\b")
_TYPE_GUARD_TAIL = re.compile(r"\.\s*\(\s*type\s*\)")


class _OwnTexts(NamedTuple):
    """Unit-relative raw-string newlines and nocomment text."""

    raw_newlines: frozenset[int] = frozenset()
    nocomment: str | None = None


class _TxFieldQuery(NamedTuple):
    """One receiver/parameter wrapper variable and its body text."""

    body: str
    variable: str
    fields: set[str] | frozenset[str]
    texts: _OwnTexts = _OwnTexts()


class _ShadowContext(NamedTuple):
    """Precomputed body views shared by the shadow analysis helpers."""

    code: str
    depths: list[int]
    starts: list[int]
    ends: list[int]
    cases: dict[int, tuple[int, ...]]
    scan: SpecScan
    query: _TxFieldQuery


def _block_ends(code: str, depths: list[int]) -> list[int]:
    """Enclosing block close offset for every position, computed once."""
    last = len(code) - 1
    next_close: dict[int, int] = {}
    ends = [last] * len(code)
    for index in range(len(code) - 1, -1, -1):
        depth = depths[index]
        if code[index] == "}":
            next_close[depth] = index
        ends[index] = next_close.get(depth, last)
    return ends


def _block_starts(code: str) -> list[int]:
    """Enclosing block open offset for every position, computed once."""
    stack: list[int] = []
    starts = [0] * len(code)
    for index, char in enumerate(code):
        starts[index] = stack[-1] if stack else 0
        if char == "{":
            stack.append(index)
            continue
        if char != "}":
            continue
        if not stack:
            continue
        stack.pop()
    return starts


def _case_positions(code: str, depths: list[int]) -> dict[int, tuple[int, ...]]:
    positions: dict[int, list[int]] = {}
    for match in _CASE_WORD.finditer(code):
        depth = depths[match.start()]
        positions.setdefault(depth, []).append(match.start())
    return {depth: tuple(items) for depth, items in positions.items()}


def _case_scope_end(
    context: _ShadowContext, offset: int, scope_end: int
) -> int:
    """End of the implicit switch/select clause containing ``offset``.

    A declaration directly in a case/default clause ends at the next clause
    keyword or the enclosing switch brace; nested clauses sit at a deeper brace
    depth and keep their own block boundaries.
    """
    candidates = context.cases.get(context.depths[offset])
    if candidates is None:
        return scope_end
    block_start = context.starts[offset]
    if block_start >= offset:
        return scope_end
    if scope_end <= block_start:
        return scope_end
    index = bisect_right(candidates, offset)
    if index == 0:
        return scope_end
    if index >= len(candidates):
        return scope_end
    if candidates[index - 1] <= block_start:
        return scope_end
    next_case = candidates[index]
    if next_case >= scope_end:
        return scope_end
    return next_case


def _declaration_shadow_start(
    scan: SpecScan, code: str, start: int, scope_end: int
) -> int:
    end = _spec_end(scan, start)
    if end > scope_end:
        return scope_end
    return end


def _header_shadow_start(
    scan: SpecScan, code: str, start: int, kind: str
) -> int:
    body = _header_body_brace(code, start, kind)
    end = _spec_end(scan, start)
    if body == -1:
        return end
    if end >= body:
        return body
    if code[end:end + 1] == ";":
        return end
    return body


def _strip_lhs_star(item: str) -> str:
    text = item.strip()
    while text.startswith("*"):
        text = text[1:].lstrip()
    return text


def _item_targets_wrapper(
    item: str, name: str, fields: set[str] | frozenset[str]
) -> bool:
    text = _strip_lhs_star(item)
    if text == name:
        return True
    match = re.match(rf"{re.escape(name)}\s*\.\s*([^\W\d]\w*)", text)
    if match is None:
        return False
    return match.group(1) in fields


def _lhs_targets_variable(
    lhs: str, name: str, fields: set[str] | frozenset[str]
) -> bool:
    return any(
        _item_targets_wrapper(item, name, fields)
        for item in _lhs_items(lhs)
    )


def _switch_guard_span(
    code: str, match: re.Match[str]
) -> tuple[int, int] | None:
    """Span of a type-switch guard's switch-local scope after an initializer."""
    current_start = _header_segment_start(code, match.start())
    semi = current_start - 1
    if semi < 0:
        return None
    if code[semi] != ";":
        return None
    if _header_kind(code, semi) != "switch":
        return None
    body = _header_body_brace(code, match.end(), "switch")
    if body == -1:
        return None
    tail = code[match.end():body]
    if _TYPE_GUARD_TAIL.search(tail) is None:
        return None
    close = _match_pair(code, body, "{", "}")
    if close == -1:
        return None
    return body, close


def _colon_decl_shadow(
    context: _ShadowContext,
    match: re.Match[str],
) -> tuple[tuple[int, int] | None, bool]:
    code = context.code
    name = context.query.variable
    lhs = _assignment_lhs(code, match.start())
    if name not in _lhs_ident_names(lhs):
        return None, False
    kind = _header_kind(code, match.end())
    if kind is not None:
        start = _header_shadow_start(context.scan, code, match.end(), kind)
        return (start, _binding_end(code, match.end())), False
    guard = _switch_guard_span(code, match)
    if guard is not None:
        return guard, False
    if context.depths[match.start()] <= 1:
        return None, True
    scope_end = _case_scope_end(
        context, match.start(), context.ends[match.start()]
    )
    start = _declaration_shadow_start(
        context.scan, code, match.end(), scope_end
    )
    return (start, scope_end), False


def _var_decl_shadows(
    context: _ShadowContext,
) -> tuple[bool, list[tuple[int, int]]]:
    code = context.code
    name = context.query.variable
    ident = r"[^\W\d]\w*"
    pattern = re.compile(
        rf"\b(?:var|const)\s+(?:{ident}\s*,\s*)*{re.escape(name)}\b"
    )
    reject = False
    shadows: list[tuple[int, int]] = []
    for match in pattern.finditer(code):
        if context.depths[match.start()] <= 1:
            reject = True
            continue
        scope_end = _case_scope_end(
            context, match.start(), context.ends[match.start()]
        )
        start = _declaration_shadow_start(
            context.scan, code, match.end(), scope_end
        )
        shadows.append((start, scope_end))
    return reject, shadows


def _grouped_decl_shadows(
    context: _ShadowContext,
) -> tuple[bool, list[tuple[int, int]]]:
    query = context.query
    reject = False
    shadows: list[tuple[int, int]] = []
    offsets = _grouped_binding_offsets(
        query.variable,
        context.code,
        query.texts.raw_newlines,
        query.texts.nocomment,
    )
    for offset in offsets:
        if context.depths[offset] <= 1:
            reject = True
            continue
        scope_end = _case_scope_end(
            context, offset, context.ends[offset]
        )
        start = _declaration_shadow_start(
            context.scan, context.code, offset, scope_end
        )
        shadows.append((start, scope_end))
    return reject, shadows


def _offset_in_spans(offset: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= offset <= end for start, end in spans)


def _grouped_ranges(code: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for match in GROUPED_DECL.finditer(code):
        opening = code.find("(", match.start())
        closing = _match_pair(code, opening, "(", ")")
        if closing != -1:
            ranges.append((opening, closing))
    return ranges


def _plain_rebinds(
    context: _ShadowContext,
    shadows: list[tuple[int, int]],
) -> bool:
    code = context.code
    query = context.query
    ranges = _grouped_ranges(code)
    for match in _ASSIGN_OP.finditer(code):
        if match.group(0).endswith(":="):
            continue
        if _offset_in_spans(match.start(), ranges):
            continue
        lhs = _assignment_lhs(code, match.start())
        if _DECL_LHS.search(lhs) is not None:
            continue
        if not _lhs_targets_variable(lhs, query.variable, query.fields):
            continue
        if _offset_in_spans(match.start(), shadows):
            continue
        return True
    return False


def _variable_rebinding_shadows(
    query: _TxFieldQuery,
) -> tuple[bool, list[tuple[int, int]]]:
    """Reject-all flag and shadow spans for one receiver/param variable."""
    code = query.body
    depths = _brace_depths(code)
    ends = _block_ends(code, depths)
    starts = _block_starts(code)
    cases = _case_positions(code, depths)
    scan = SpecScan(
        code,
        _spec_texts(query.texts.raw_newlines, query.texts.nocomment),
        _nesting_depths(code),
    )
    context = _ShadowContext(code, depths, starts, ends, cases, scan, query)
    shadows: list[tuple[int, int]] = []
    for match in _ASSIGN_OP.finditer(code):
        if not match.group(0).endswith(":="):
            continue
        shadow, reject = _colon_decl_shadow(context, match)
        if reject:
            return True, []
        if shadow is not None:
            shadows.append(shadow)
    var_reject, var_shadows = _var_decl_shadows(context)
    if var_reject:
        return True, []
    shadows.extend(var_shadows)
    grouped_reject, grouped_shadows = _grouped_decl_shadows(context)
    if grouped_reject:
        return True, []
    shadows.extend(grouped_shadows)
    if _plain_rebinds(context, shadows):
        return True, []
    return False, shadows


def _field_positions(
    body: str,
    variable: str,
    fields: set[str] | frozenset[str],
) -> list[int]:
    positions: list[int] = []
    word = re.escape(variable)
    for field in fields:
        pattern = rf"(?<![\w.]){word}\s*\.\s*{re.escape(field)}\b"
        positions.extend(
            match.start() for match in re.finditer(pattern, body)
        )
    return positions


def _tx_field_status(
    query: _TxFieldQuery,
) -> tuple[bool, bool]:
    """``(rejected, used)`` for one receiver/param wrapper variable."""
    reject, shadows = _variable_rebinding_shadows(query)
    if reject:
        return True, False
    positions = _field_positions(query.body, query.variable, query.fields)
    if not positions:
        return False, False
    shadowed = any(
        _offset_in_spans(position, shadows) for position in positions
    )
    return False, not shadowed


def _tx_field_used(query: _TxFieldQuery) -> bool:
    """True when every own tx-field use is unshadowed and unreassigned."""
    return _tx_field_status(query)[1]
