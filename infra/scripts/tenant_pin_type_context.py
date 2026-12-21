#!/usr/bin/env python3
"""Go function-type declaration contexts for ``check-tenant-pin.py``.

A ``name *func()`` line is a pointer-to-function type only inside a declaration
context: a line that starts with ``var``/``type``, a struct body, or a grouped
``var (...)`` / ``type (...)`` declaration. A multiline multiplication such as
``factor * func() int { ... }()`` inside a composite literal is expression
context and must still be parsed as a func literal.
"""

from __future__ import annotations

import re

_POINTER_DECL_LINE = re.compile(
    r"^(?:var\s+|type\s+)?(?:[^\W\d]\w*\s*,\s*)*[^\W\d]\w*\s*\*$"
)
_DECL_PREFIX = re.compile(r"^(?:var|type)\s+")
_DELIMITER = re.compile(r"[{}()]")
NO_SEMICOLON_BEFORE = frozenset("=+-*/%&|^<>,.:?!([{")


def pointer_type_declaration(
    masked: str,
    index: int,
    before: str,
    nocomment: str | None = None,
) -> bool:
    """True when ``before`` ends a pointer-to-function type declaration line."""
    line = before.rsplit("\n", 1)[-1].strip()
    if _POINTER_DECL_LINE.match(line) is None:
        return False
    if _DECL_PREFIX.match(line):
        return True
    opening = _unmatched_opening(masked, index)
    if opening is None:
        return False
    char, position = opening
    if char == "{":
        return _preceded_by(masked, position, r"struct")
    if not _preceded_by(masked, position, r"(?:var|type)"):
        return False
    source = masked if nocomment is None else nocomment
    start = _spec_start(masked, source, position + 1, index)
    return not _has_top_level_assign(masked[start:index])


def _spec_start(masked: str, source: str, start: int, end: int) -> int:
    state = (0, start)
    for cursor in range(start, end):
        state = _spec_step(masked, source, cursor, state)
    return state[1]


def _spec_step(
    masked: str,
    source: str,
    cursor: int,
    state: tuple[int, int],
) -> tuple[int, int]:
    depth, spec_start = state
    char = masked[cursor]
    if char in "([{":
        return depth + 1, spec_start
    if char in ")]}":
        return max(0, depth - 1), spec_start
    if depth:
        return depth, spec_start
    if _is_spec_separator(masked, source, cursor):
        return depth, cursor + 1
    return depth, spec_start


def _is_spec_separator(masked: str, source: str, cursor: int) -> bool:
    if masked[cursor] == ";":
        return True
    if masked[cursor] != "\n":
        return False
    match = re.search(r"(\S)\s*$", source[:cursor])
    if match is None:
        return False
    return match.group(1) not in NO_SEMICOLON_BEFORE


def _has_top_level_assign(text: str) -> bool:
    depth = 0
    for index, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif _is_assign_at(text, index, depth):
            return True
    return False


def _is_assign_at(text: str, index: int, depth: int) -> bool:
    if depth != 0:
        return False
    if text[index] != "=":
        return False
    previous = text[index - 1] if index > 0 else ""
    following = text[index + 1] if index + 1 < len(text) else ""
    if previous in "=!<>:":
        return False
    return following != "="


def _unmatched_opening(masked: str, index: int) -> tuple[str, int] | None:
    brace_depth = 0
    paren_depth = 0
    matches = list(_DELIMITER.finditer(masked[:index]))
    for match in reversed(matches):
        char = match.group()
        if _is_unmatched_opening(char, brace_depth, paren_depth):
            return char, match.start()
        brace_depth, paren_depth = _delimiter_step(
            char, brace_depth, paren_depth
        )
    return None


def _is_unmatched_opening(
    char: str, brace_depth: int, paren_depth: int
) -> bool:
    if char == "{":
        return brace_depth == 0
    if char == "(":
        return paren_depth == 0
    return False


def _delimiter_step(
    char: str, brace_depth: int, paren_depth: int
) -> tuple[int, int]:
    if char == "}":
        brace_depth += 1
    elif char == ")":
        paren_depth += 1
    elif char == "{":
        brace_depth = max(0, brace_depth - 1)
    elif char == "(":
        paren_depth = max(0, paren_depth - 1)
    return brace_depth, paren_depth


def _preceded_by(masked: str, position: int, keyword: str) -> bool:
    return re.search(rf"\b{keyword}\s*$", masked[:position]) is not None
