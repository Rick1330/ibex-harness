#!/usr/bin/env python3
"""Parameter, result, and header-binding scope helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from itertools import accumulate
from typing import TYPE_CHECKING, NamedTuple

from tenant_pin_lexer import _match_pair
from tenant_pin_specs import (
    _brace_depths,
    _grouped_binding_offsets,
    _token_ends_statement,
    _top_level_spans,
)

if TYPE_CHECKING:
    from tenant_pin_rules import Unit

_PARAM_NAME = re.compile(r"\s*([^\W\d]\w*)")
_RESULT_TYPE_KEYWORDS = frozenset(
    {"map", "chan", "func", "struct", "interface"}
)
_BUILTIN_TYPE_TOKENS = frozenset(
    {
        "any", "bool", "byte", "comparable", "complex64", "complex128",
        "error", "float32", "float64", "int", "int8", "int16", "int32",
        "int64", "rune", "string", "uint", "uint8", "uint16", "uint32",
        "uint64", "uintptr",
    }
)
_HEADER_KEYWORD = re.compile(r"\b(if|for)\b")
_HEADER_PREFIX = re.compile(
    r"^(?:(?:case\b[^:]*:|default\s*:|[^\W\d]\w*\s*:"
    r"|else\b|if\b|for\b|switch\b|case\b|default\b)\s*)+"
)
_HEADER_BRACE_FOLLOW = frozenset("{(;,)].[+*/%&|^!<>=?:")
_HEADER_SPACE = frozenset(" \t\r")
_INLINE_SPACE = frozenset(" \t\r")


class UnitScope(NamedTuple):
    """Effective parameters and named results visible inside one unit."""

    params: str
    result_names: frozenset[str]


class _HeaderScan(NamedTuple):
    offset: int
    base: int
    depths: list[int]
    states: list[tuple[int, int]]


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
    return UnitScope(_effective_params(unit), _effective_result_names(unit))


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
    if rest.startswith("."):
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
    if re.fullmatch(r"[^\W\d]\w*", bare) is None:
        return None
    if bare in _BUILTIN_TYPE_TOKENS:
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
    return _local_binding(code, name, scope.params, scope.result_names)


def _parameter_shadows(
    name: str, params: str, result_names: frozenset[str] = frozenset()
) -> bool:
    if name in result_names:
        return True
    return re.search(rf"(?<![\w.]){re.escape(name)}\b", params) is not None


def _strip_header_prefix(lhs: str) -> str:
    """Remove repeated header/label prefixes before an assignment's LHS."""
    text = lhs.strip()
    match = _HEADER_PREFIX.match(text)
    if match is None:
        return text
    return text[match.end():].lstrip()


def _first_lhs_line_start(code: str, operator_start: int) -> int:
    starts = (code.rfind(char, 0, operator_start) for char in "\n;{}")
    return max(starts) + 1


def _previous_line_start(code: str, start: int) -> int:
    if start <= 0:
        return 0
    return code.rfind("\n", 0, start - 1) + 1


def _previous_line_ends_comma(code: str, start: int) -> bool:
    if start <= 0:
        return False
    prior_end = start - 1
    prior_start = code.rfind("\n", 0, prior_end) + 1
    return code[prior_start:prior_end].rstrip().endswith(",")


def _continuation_start(code: str, start: int) -> int:
    while _previous_line_ends_comma(code, start):
        start = _previous_line_start(code, start)
    return start


def _assignment_lhs(code: str, operator_start: int) -> str:
    """Text of the assignment's LHS before ``operator_start``."""
    start = _first_lhs_line_start(code, operator_start)
    start = _continuation_start(code, start)
    lhs = code[start:operator_start].strip()
    return _strip_header_prefix(lhs)


def _is_identifier_char(char: str) -> bool:
    if char.isalnum():
        return True
    return char == "_"


def _keyword_at(code: str, index: int, word: str) -> bool:
    if not code.startswith(word, index):
        return False
    after = index + len(word)
    if after >= len(code):
        return True
    return not _is_identifier_char(code[after])


def _inline_space_at(code: str, index: int) -> bool:
    if index < 0:
        return False
    if index >= len(code):
        return False
    return code[index] in _INLINE_SPACE


def _skip_inline_space(code: str, index: int) -> int:
    while _inline_space_at(code, index):
        index += 1
    return index


def _any_space_at(code: str, index: int) -> bool:
    if index < 0:
        return False
    if index >= len(code):
        return False
    return code[index].isspace()


def _skip_any_space(code: str, index: int) -> int:
    while _any_space_at(code, index):
        index += 1
    return index


def _header_space_at(code: str, index: int) -> bool:
    if index < 0:
        return False
    return code[index] in _HEADER_SPACE


def _newline_is_boundary(code: str, position: int) -> bool:
    left = position - 1
    while _header_space_at(code, left):
        left -= 1
    if left < 0:
        return True
    return _token_ends_statement(code, left)


def _is_segment_boundary(code: str, position: int) -> bool:
    if code[position] in "{};":
        return True
    return _newline_is_boundary(code, position)


def _header_segment_start(code: str, offset: int) -> int:
    """Start of the statement/header segment containing ``offset``."""
    prefix = code[:offset]
    matches = list(re.finditer(r"[{};\n]", prefix))
    boundary = next(
        (
            match.start()
            for match in reversed(matches)
            if _is_segment_boundary(code, match.start())
        ),
        -1,
    )
    return boundary + 1


def _header_kind(code: str, offset: int) -> str | None:
    """``if``/``for`` when ``offset`` is inside such a statement's header."""
    start = _header_segment_start(code, offset)
    matches = list(_HEADER_KEYWORD.finditer(code[start:offset]))
    if not matches:
        return None
    return matches[-1].group(1)


def _paren_bracket_step(
    state: tuple[int, int], char: str
) -> tuple[int, int]:
    parens, brackets = state
    if char == "(":
        return parens + 1, brackets
    if char == ")":
        return parens - 1, brackets
    if char == "[":
        return parens, brackets + 1
    if char == "]":
        return parens, max(0, brackets - 1)
    return state


def _is_unbalanced_close(char: str, state: tuple[int, int]) -> bool:
    if char != ")":
        return False
    return state[0] == 0


def _is_header_open_brace(char: str, state: tuple[int, int]) -> bool:
    if char != "{":
        return False
    if state[0] != 0:
        return False
    return state[1] == 0


def _line_end(code: str, start: int) -> int:
    newline = code.find("\n", start)
    carriage = code.find("\r", start)
    stops = [position for position in (newline, carriage) if position != -1]
    if not stops:
        return len(code)
    return min(stops)


_STATEMENT_KEYWORDS = (
    "break", "case", "const", "continue", "default", "defer", "else", "fallthrough",
    "for", "func", "go", "goto", "if", "import", "package", "range", "return",
    "select", "switch", "type", "var",
)


def _starts_statement_keyword(segment: str) -> bool:
    text = segment.lstrip(" \t;")
    word = text.split(None, 1)[0] if text else ""
    word = word.rstrip("{(")
    return word in _STATEMENT_KEYWORDS


def _header_brace_after_semicolon(code: str, start: int) -> bool:
    """True when a header continuation reaches another body brace before EOL."""
    segment = code[start:_line_end(code, start)]
    if _starts_statement_keyword(segment):
        return False
    states = list(accumulate(segment, _paren_bracket_step, initial=(0, 0)))
    brace = next(
        (
            index
            for index, char in enumerate(segment)
            if _is_header_open_brace(char, states[index])
        ),
        -1,
    )
    if brace == -1:
        return False
    unbalanced = next(
        (
            index
            for index, char in enumerate(segment)
            if _is_unbalanced_close(char, states[index])
        ),
        len(segment),
    )
    return brace < unbalanced


def _brace_continues(code: str, close: int) -> bool:
    """True when the brace closed at ``close`` is inside a still-open header."""
    cursor = _skip_inline_space(code, close + 1)
    if cursor >= len(code):
        return False
    char = code[cursor]
    if char == ";":
        return _header_brace_after_semicolon(code, cursor + 1)
    return char in _HEADER_BRACE_FOLLOW


def _is_body_candidate(
    char: str, state: tuple[int, int], depth: int, base: int
) -> bool:
    if char != "{":
        return False
    if depth != base:
        return False
    if state[0] != 0:
        return False
    return state[1] == 0


def _next_after_header_brace(code: str, candidate: int) -> int:
    close = _match_pair(code, candidate, "{", "}")
    if close == -1:
        return -1
    if not _brace_continues(code, close):
        return -1
    return close + 1


def _find_header_body(code: str, index: int, scan: _HeaderScan) -> int:
    candidate = next(
        (
            position
            for position in range(index, len(code))
            if _is_body_candidate(
                code[position],
                scan.states[position - scan.offset],
                scan.depths[position],
                scan.base,
            )
        ),
        -1,
    )
    if candidate == -1:
        return -1
    next_index = _next_after_header_brace(code, candidate)
    if next_index == -1:
        return candidate
    return _find_header_body(code, next_index, scan)


def _header_body_brace(code: str, offset: int) -> int:
    """Offset of the body ``{`` of the if/for header containing ``offset``."""
    depths = _brace_depths(code)
    suffix = code[offset:]
    states = list(accumulate(suffix, _paren_bracket_step, initial=(0, 0)))
    scan = _HeaderScan(offset, depths[offset], depths, states)
    return _find_header_body(code, offset, scan)


def _body_close(code: str, brace: int) -> int:
    close = _match_pair(code, brace, "{", "}")
    return len(code) - 1 if close == -1 else close


def _else_branch_brace(code: str, close: int) -> int:
    cursor = _skip_any_space(code, close + 1)
    if not _keyword_at(code, cursor, "else"):
        return -1
    cursor = _skip_any_space(code, cursor + len("else"))
    if _keyword_at(code, cursor, "if"):
        return _header_body_brace(code, cursor + len("if"))
    if cursor >= len(code):
        return -1
    if code[cursor] != "{":
        return -1
    return cursor


def _else_chain_end(code: str, close: int) -> int:
    """End offset of an ``if`` statement, including every ``else`` branch."""
    branch = _else_branch_brace(code, close)
    if branch == -1:
        return close
    body_end = _body_close(code, branch)
    return _else_chain_end(code, body_end)


def _header_binding_end(code: str, offset: int) -> int | None:
    """Scoped end of an ``if``/``for`` header binding, or ``None``."""
    kind = _header_kind(code, offset)
    if kind is None:
        return None
    brace = _header_body_brace(code, offset)
    if brace == -1:
        return None
    end = _body_close(code, brace)
    if kind == "if":
        return _else_chain_end(code, end)
    return end


def _closes_block(char: str, depth: int, base: int) -> bool:
    if char != "}":
        return False
    return depth == base


def _block_end(code: str, offset: int) -> int:
    depths = _brace_depths(code)
    base = depths[offset]
    return next(
        (
            index
            for index in range(offset, len(code))
            if _closes_block(code[index], depths[index], base)
        ),
        len(code) - 1,
    )


def _binding_end(code: str, offset: int) -> int:
    header_end = _header_binding_end(code, offset)
    if header_end is None:
        return _block_end(code, offset)
    return header_end
