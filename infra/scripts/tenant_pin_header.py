#!/usr/bin/env python3
"""Assignment and if/for header scope helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import NamedTuple

from tenant_pin_lexer import _match_pair
from tenant_pin_specs import _brace_depths, _token_ends_statement

_ASSIGN_OP = re.compile(
    r"(?<![=!<>])(?:[+\-*/%&|^]|<<|>>|&\^)?:?=(?!=)"
)
_HEADER_KEYWORD = re.compile(r"\b(if|for)\b")
_HEADER_PREFIX = re.compile(
    r"^(?:(?:case\b[^:]*:|default\s*:|[^\W\d]\w*\s*:"
    r"|else\b|if\b|for\b|switch\b|case\b|default\b)\s*)+"
)
_HEADER_BRACE_FOLLOW = frozenset("{(;,)].[+*/%&|^!<>=?:")
_HEADER_SPACE = frozenset(" \t\r")
_INLINE_SPACE = frozenset(" \t\r")
_STATEMENT_KEYWORDS = frozenset(
    {
        "break", "case", "const", "continue", "default", "defer", "else",
        "fallthrough", "for", "go", "goto", "if", "import", "package",
        "return", "select", "switch", "type", "var",
    }
)


class _BodyScan(NamedTuple):
    index: int
    parens: int
    brackets: int
    kind: str
    result: int | None = None


class _SemicolonScan(NamedTuple):
    index: int
    parens: int
    brackets: int
    semis: int
    result: bool | None


class _SegmentScan(NamedTuple):
    index: int
    brace_depth: int
    boundary: int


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


def _open_brace_segment_step(
    state: _SegmentScan, index: int
) -> _SegmentScan:
    if state.brace_depth > 0:
        return state._replace(
            index=index - 1, brace_depth=state.brace_depth - 1
        )
    return state._replace(boundary=index + 1)


def _newline_segment_step(
    code: str, state: _SegmentScan, index: int
) -> _SegmentScan:
    if _newline_is_boundary(code, index):
        return state._replace(boundary=index + 1)
    return state._replace(index=index - 1)


def _segment_step(code: str, state: _SegmentScan) -> _SegmentScan:
    index = state.index
    if index < 0:
        return state._replace(boundary=0)
    char = code[index]
    if char == "}":
        return state._replace(
            index=index - 1, brace_depth=state.brace_depth + 1
        )
    if char == "{":
        return _open_brace_segment_step(state, index)
    if state.brace_depth != 0:
        return state._replace(index=index - 1)
    if char == ";":
        return state._replace(boundary=index + 1)
    if char == "\n":
        return _newline_segment_step(code, state, index)
    return state._replace(index=index - 1)


def _header_segment_start(code: str, offset: int) -> int:
    """Start of the statement/header segment containing ``offset``."""
    state = _SegmentScan(offset - 1, 0, -1)
    while state.boundary == -1:
        state = _segment_step(code, state)
    return state.boundary


def _header_kind(code: str, offset: int) -> str | None:
    """``if``/``for`` when ``offset`` is inside such a statement's header."""
    start = _header_segment_start(code, offset)
    matches = list(_HEADER_KEYWORD.finditer(code[start:offset]))
    if not matches:
        return None
    return matches[-1].group(1)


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


def _line_end(code: str, start: int) -> int:
    newline = code.find("\n", start)
    carriage = code.find("\r", start)
    stops = [position for position in (newline, carriage) if position != -1]
    if not stops:
        return len(code)
    return min(stops)


def _first_word(segment: str) -> str:
    match = re.match(r"[^\W\d]\w*", segment.lstrip(" \t;"))
    if match is None:
        return ""
    return match.group(0)


def _starts_statement_keyword(segment: str) -> bool:
    return _first_word(segment) in _STATEMENT_KEYWORDS


def _paren_scan(state: _SemicolonScan) -> _SemicolonScan:
    if state.parens != 0:
        return state._replace(index=state.index + 1, parens=state.parens - 1)
    return state._replace(result=False)


def _bracket_scan(state: _SemicolonScan) -> _SemicolonScan:
    brackets = state.brackets - 1
    if brackets < 0:
        brackets = 0
    return state._replace(index=state.index + 1, brackets=brackets)


def _semicolon_scan(
    code: str, state: _SemicolonScan, kind: str
) -> _SemicolonScan:
    if kind == "if":
        return state._replace(result=False)
    if state.semis != 0:
        return state._replace(result=False)
    segment = code[state.index + 1:_line_end(code, state.index + 1)]
    if _starts_statement_keyword(segment):
        return state._replace(result=False)
    return state._replace(index=state.index + 1, semis=1)


def _bracket_step(
    state: _SemicolonScan, char: str
) -> _SemicolonScan | None:
    if char == "(":
        return state._replace(index=state.index + 1, parens=state.parens + 1)
    if char == ")":
        return _paren_scan(state)
    if char == "[":
        return state._replace(
            index=state.index + 1, brackets=state.brackets + 1
        )
    if char == "]":
        return _bracket_scan(state)
    return None


def _semicolon_top_step(
    code: str, state: _SemicolonScan, kind: str, char: str
) -> _SemicolonScan:
    if char == ";":
        return _semicolon_scan(code, state, kind)
    if char == "{":
        return state._replace(result=True)
    return state._replace(index=state.index + 1)


def _semicolon_step(
    code: str, state: _SemicolonScan, kind: str
) -> _SemicolonScan:
    if state.index >= len(code):
        return state._replace(result=False)
    char = code[state.index]
    if char in "\n\r":
        return state._replace(result=False)
    bracket_state = _bracket_step(state, char)
    if bracket_state is not None:
        return bracket_state
    if state.parens != 0:
        return state._replace(index=state.index + 1)
    if state.brackets != 0:
        return state._replace(index=state.index + 1)
    return _semicolon_top_step(code, state, kind, char)


def _header_brace_after_semicolon(
    code: str, start: int, kind: str
) -> bool:
    """True when a header continuation reaches another body brace before EOL."""
    segment = code[start:_line_end(code, start)]
    if _starts_statement_keyword(segment):
        return False
    state = _SemicolonScan(start, 0, 0, 0, None)
    while state.result is None:
        state = _semicolon_step(code, state, kind)
    return state.result


def _brace_continues(code: str, close: int, kind: str) -> bool:
    """True when the brace closed at ``close`` is inside a still-open header."""
    cursor = _skip_inline_space(code, close + 1)
    if cursor >= len(code):
        return False
    char = code[cursor]
    if char == ";":
        return _header_brace_after_semicolon(code, cursor + 1, kind)
    return char in _HEADER_BRACE_FOLLOW


def _body_paren_step(state: _BodyScan) -> _BodyScan:
    if state.parens == 0:
        return state._replace(result=-1)
    return state._replace(index=state.index + 1, parens=state.parens - 1)


def _body_bracket_close(state: _BodyScan) -> _BodyScan:
    brackets = state.brackets - 1
    if brackets < 0:
        brackets = 0
    return state._replace(index=state.index + 1, brackets=brackets)


def _body_bracket_step(
    state: _BodyScan, char: str
) -> _BodyScan | None:
    if char == "(":
        return state._replace(index=state.index + 1, parens=state.parens + 1)
    if char == ")":
        return _body_paren_step(state)
    if char == "[":
        return state._replace(
            index=state.index + 1, brackets=state.brackets + 1
        )
    if char == "]":
        return _body_bracket_close(state)
    return None


def _body_candidate_step(code: str, state: _BodyScan) -> _BodyScan:
    close = _match_pair(code, state.index, "{", "}")
    if close == -1:
        return state._replace(result=state.index)
    if _brace_continues(code, close, state.kind):
        return state._replace(index=close + 1)
    return state._replace(result=state.index)


def _body_scan_step(code: str, state: _BodyScan) -> _BodyScan:
    if state.index >= len(code):
        return state._replace(result=-1)
    char = code[state.index]
    bracket_state = _body_bracket_step(state, char)
    if bracket_state is not None:
        return bracket_state
    if state.parens != 0:
        return state._replace(index=state.index + 1)
    if state.brackets != 0:
        return state._replace(index=state.index + 1)
    if char == "{":
        return _body_candidate_step(code, state)
    return state._replace(index=state.index + 1)


def _header_body_brace(code: str, offset: int, kind: str) -> int:
    """Offset of the body ``{`` of the if/for header containing ``offset``."""
    state = _BodyScan(offset, 0, 0, kind)
    while state.result is None:
        state = _body_scan_step(code, state)
    return state.result


def _body_close(code: str, brace: int) -> int:
    close = _match_pair(code, brace, "{", "}")
    return len(code) - 1 if close == -1 else close


def _else_branch_brace(code: str, close: int) -> int:
    cursor = _skip_any_space(code, close + 1)
    if not _keyword_at(code, cursor, "else"):
        return -1
    cursor = _skip_any_space(code, cursor + len("else"))
    if _keyword_at(code, cursor, "if"):
        return _header_body_brace(code, cursor + len("if"), "if")
    if cursor >= len(code):
        return -1
    if code[cursor] != "{":
        return -1
    return cursor


def _else_chain_end(code: str, close: int) -> int:
    """End offset of an ``if`` statement, including every ``else`` branch."""
    position = close
    branch = _else_branch_brace(code, position)
    while branch != -1:
        position = _body_close(code, branch)
        branch = _else_branch_brace(code, position)
    return position


def _header_binding_end(code: str, offset: int) -> int | None:
    """Scoped end of an ``if``/``for`` header binding, or ``None``."""
    kind = _header_kind(code, offset)
    if kind is None:
        return None
    brace = _header_body_brace(code, offset, kind)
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
