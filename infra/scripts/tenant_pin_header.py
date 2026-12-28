#!/usr/bin/env python3
"""Assignment and if/for/switch header scope helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from typing import NamedTuple

from tenant_pin_lexer import _match_pair
from tenant_pin_specs import _brace_depths, _nesting_depths, _token_ends_statement

_ASSIGN_OP = re.compile(
    r"(?<![=!<>])(?:[+\-*/%&|^]|<<|>>|&\^)?:?=(?!=)"
)
_HEADER_KEYWORD = re.compile(r"\b(if|for|switch)\b")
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
_INC_OP = re.compile(r"\+\+|--")
_LABEL_TAIL = re.compile(r"^\s*[^\W\d]\w*\s*:")
_GUARD_DECL = re.compile(r"^\s*[^\W\d]\w*\s*:=")
_RANGE_WORD = re.compile(r"\brange\b")


class _BodyScan(NamedTuple):
    index: int
    parens: int
    brackets: int
    kind: str
    start: int
    semis: int = 0
    result: int | None = None


class _SemicolonScan(NamedTuple):
    index: int
    parens: int
    brackets: int
    semis: int
    header: int
    result: bool | None
    brace: int = -1


class _SegmentScan(NamedTuple):
    index: int
    brace_depth: int
    boundary: int


class _HeaderScanContext(NamedTuple):
    code: str
    kind: str
    header: int
    semis: int
    brace: int


class _HeaderTail(NamedTuple):
    code: str
    kind: str
    header: int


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


def _header_kind_start(code: str, offset: int) -> tuple[str, int] | None:
    """Header keyword and its offset when ``offset`` is inside such a header."""
    start = _header_segment_start(code, offset)
    matches = list(_HEADER_KEYWORD.finditer(code[start:offset]))
    if not matches:
        return None
    last = matches[-1]
    return last.group(1), start + last.start()


def _header_kind(code: str, offset: int) -> str | None:
    """``if``/``for``/``switch`` when ``offset`` is inside such a header."""
    found = _header_kind_start(code, offset)
    if found is None:
        return None
    return found[0]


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


def _top_level_text(text: str) -> str:
    depths = _nesting_depths(text)
    return "".join(
        char if depths[index] == 0 else " "
        for index, char in enumerate(text)
    )


def _top_level_type_guard(prefix: str) -> bool:
    depths = _nesting_depths(prefix)
    for match in re.finditer(r"\.\s*\(", prefix):
        if depths[match.start()] != 0:
            continue
        opening = prefix.find("(", match.start())
        closing = _match_pair(prefix, opening, "(", ")")
        if closing == -1:
            continue
        if prefix[opening + 1:closing].strip() == "type":
            return True
    return False


def _for_semicolon_limit(prefix: str) -> int:
    if _RANGE_WORD.search(_top_level_text(prefix)) is not None:
        return 0
    return 2


def _header_semicolon_limit(kind: str, prefix: str) -> int:
    if kind == "for":
        return _for_semicolon_limit(prefix)
    if kind != "switch":
        return 1
    if _top_level_type_guard(prefix):
        return _top_level_text(prefix).count(";")
    return 1


def _operand_end_char(char: str) -> bool:
    if char.isalnum():
        return True
    return char in "_)]}"


def _top_level_send(top: str) -> bool:
    for match in re.finditer(r"<-", top):
        before = top[:match.start()].rstrip()
        if not before:
            continue
        if _operand_end_char(before[-1]):
            return True
    return False


def _tail_type_guard_ok(prefix: str, top: str) -> bool:
    if _INC_OP.search(top) is not None:
        return False
    assignments = _ASSIGN_OP.findall(top)
    if not assignments:
        return True
    if len(assignments) != 1:
        return False
    if assignments[0] != ":=":
        return False
    return _GUARD_DECL.match(prefix.strip()) is not None


def _tail_expr_ok(prefix: str, top: str, kind: str) -> bool:
    stripped = prefix.strip()
    if _starts_statement_keyword(stripped):
        return False
    if not stripped:
        return kind != "if"
    if _ASSIGN_OP.search(top) is not None:
        return False
    if _INC_OP.search(top) is not None:
        return False
    if ":" in top:
        return False
    if _top_level_send(top):
        return False
    return True


def _type_guard_tail_ok(prefix: str, top: str, kind: str) -> bool:
    if kind != "switch":
        return False
    return _tail_type_guard_ok(prefix, top)


def _for_tail_ok(prefix: str, top: str) -> bool:
    if _LABEL_TAIL.match(prefix) is not None:
        return False
    return not _top_level_send(top)


def _tail_prefix_ok(prefix: str, kind: str) -> bool:
    """True when the text after a header ``;`` is a valid header tail."""
    if _starts_statement_keyword(prefix.lstrip()):
        return False
    top = _top_level_text(prefix)
    if _top_level_type_guard(prefix):
        return _type_guard_tail_ok(prefix, top, kind)
    if kind == "for":
        return _for_tail_ok(prefix, top)
    return _tail_expr_ok(prefix, top, kind)


def _semicolon_scan(
    code: str, state: _SemicolonScan, kind: str
) -> _SemicolonScan:
    limit = _header_semicolon_limit(kind, code[state.header:state.index])
    if state.semis + 1 > limit:
        return state._replace(result=False)
    cursor = _skip_any_space(code, state.index + 1)
    segment = code[cursor:_line_end(code, cursor)]
    if _starts_statement_keyword(segment):
        return state._replace(result=False)
    return state._replace(index=state.index + 1, semis=state.semis + 1)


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


def _newline_semicolon_step(
    code: str, state: _SemicolonScan
) -> _SemicolonScan:
    if state.parens != 0:
        return state._replace(index=state.index + 1)
    if state.brackets != 0:
        return state._replace(index=state.index + 1)
    if _newline_is_boundary(code, state.index):
        return state._replace(result=False)
    return state._replace(index=state.index + 1)


def _brace_continues_header(
    context: _HeaderScanContext,
    close: int,
) -> bool:
    code = context.code
    cursor = _skip_inline_space(code, close + 1)
    if cursor >= len(code):
        return False
    char = code[cursor]
    if char != ";":
        return char in _HEADER_BRACE_FOLLOW
    prefix = code[context.header:context.brace]
    limit = _header_semicolon_limit(context.kind, prefix)
    if context.semis + 1 > limit:
        return False
    tail = _HeaderTail(code, context.kind, context.header)
    return _header_brace_after_semicolon(
        tail, cursor + 1, context.semis + 1
    )


def _semicolon_brace_step(
    code: str, state: _SemicolonScan, kind: str
) -> _SemicolonScan:
    close = _match_pair(code, state.index, "{", "}")
    if close == -1:
        return state._replace(result=True, brace=state.index)
    context = _HeaderScanContext(
        code, kind, state.header, state.semis, state.index
    )
    if _brace_continues_header(context, close):
        return state._replace(index=close + 1)
    return state._replace(result=True, brace=state.index)


def _semicolon_top_step(
    code: str, state: _SemicolonScan, kind: str, char: str
) -> _SemicolonScan:
    if char == ";":
        return _semicolon_scan(code, state, kind)
    if char == "{":
        return _semicolon_brace_step(code, state, kind)
    return state._replace(index=state.index + 1)


def _semicolon_step(
    code: str, state: _SemicolonScan, kind: str
) -> _SemicolonScan:
    if state.index >= len(code):
        return state._replace(result=False)
    char = code[state.index]
    if char == "\r":
        return state._replace(index=state.index + 1)
    if char == "\n":
        return _newline_semicolon_step(code, state)
    bracket_state = _bracket_step(state, char)
    if bracket_state is not None:
        return bracket_state
    if state.parens != 0:
        return state._replace(index=state.index + 1)
    if state.brackets != 0:
        return state._replace(index=state.index + 1)
    return _semicolon_top_step(code, state, kind, char)


def _header_brace_after_semicolon(
    context: _HeaderTail,
    start: int,
    initial_semis: int,
) -> bool:
    """True when an explicit header ``;`` still leads to the body brace."""
    state = _SemicolonScan(
        start, 0, 0, initial_semis, context.header, None
    )
    while state.result is None:
        state = _semicolon_step(context.code, state, context.kind)
    if not state.result:
        return False
    return _tail_prefix_ok(context.code[start:state.brace], context.kind)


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


def _body_semicolon_step(state: _BodyScan) -> _BodyScan:
    return state._replace(index=state.index + 1, semis=state.semis + 1)


def _body_candidate_step(code: str, state: _BodyScan) -> _BodyScan:
    close = _match_pair(code, state.index, "{", "}")
    if close == -1:
        return state._replace(result=state.index)
    context = _HeaderScanContext(
        code, state.kind, state.start, state.semis, state.index
    )
    if _brace_continues_header(context, close):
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
    if char == ";":
        return _body_semicolon_step(state)
    if char == "{":
        return _body_candidate_step(code, state)
    return state._replace(index=state.index + 1)


def _header_body_start(code: str, offset: int, kind: str) -> int:
    found = _header_kind_start(code, offset)
    if found is not None and found[0] == kind:
        return found[1]
    return _header_segment_start(code, offset)


def _header_body_brace(code: str, offset: int, kind: str) -> int:
    """Offset of the body ``{`` of the if/for/switch header at ``offset``."""
    start = _header_body_start(code, offset, kind)
    semis = _top_level_text(code[start:offset]).count(";")
    state = _BodyScan(offset, 0, 0, kind, start, semis)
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
    """Scoped end of an ``if``/``for``/``switch`` header binding, or ``None``."""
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
