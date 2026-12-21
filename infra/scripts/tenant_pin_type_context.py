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


def pointer_type_declaration(masked: str, index: int, before: str) -> bool:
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
    return _preceded_by(masked, position, r"(?:var|type)")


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
