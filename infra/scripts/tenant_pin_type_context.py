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
from bisect import bisect_left, bisect_right
from functools import lru_cache

_POINTER_DECL_LINE = re.compile(
    r"^(?:var\s+|type\s+)?(?:[^\W\d]\w*\s*,\s*)*[^\W\d]\w*\s*\*$"
)
_DECL_PREFIX = re.compile(r"^(?:var|type)\s+")
_DELIMITER = re.compile(r"[{}()]")
NO_SEMICOLON_BEFORE = frozenset("=+-*/%&|^<>,.:?!([{")
_OPENERS = frozenset("([{")
_CLOSERS = frozenset(")]}")
_PRECEDED_WINDOW = 256


class _PointerContext:
    """Linear-time query helpers for one masked/source pair."""

    def __init__(
        self,
        masked: str,
        source: str,
        raw_newlines: frozenset[int],
    ) -> None:
        self.masked = masked
        self.source = source
        self.raw_newlines = raw_newlines
        self._spec_starts: dict[int, list[int]] = {}
        self._delimiter_positions: list[int] = []
        self._openings_after: list[tuple[str, int] | None] = []
        self._build_openings()

    def _build_openings(self) -> None:
        braces: list[int] = []
        parens: list[int] = []
        for index, char in enumerate(self.masked):
            if char == "{":
                braces.append(index)
            elif char == "}":
                if braces:
                    braces.pop()
            elif char == "(":
                parens.append(index)
            elif char == ")":
                if parens:
                    parens.pop()
            else:
                continue
            self._delimiter_positions.append(index)
            if braces and (not parens or braces[-1] > parens[-1]):
                self._openings_after.append(("{", braces[-1]))
            elif parens:
                self._openings_after.append(("(", parens[-1]))
            else:
                self._openings_after.append(None)

    def unmatched_opening(self, index: int) -> tuple[str, int] | None:
        position = bisect_left(self._delimiter_positions, index) - 1
        if position < 0:
            return None
        return self._openings_after[position]

    def spec_start(self, start: int, end: int) -> int:
        starts = self._spec_starts.get(start)
        if starts is None:
            starts = self._build_spec_starts(start)
            self._spec_starts[start] = starts
        position = bisect_right(starts, end) - 1
        return starts[position] if position >= 0 else start

    def _build_spec_starts(self, start: int) -> list[int]:
        starts = [start]
        depth = 0
        cursor = start
        while cursor < len(self.masked):
            char = self.masked[cursor]
            if char in _OPENERS:
                depth += 1
            elif char in _CLOSERS:
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and self._is_separator(cursor):
                starts.append(cursor + 1)
            cursor += 1
        return starts

    def _is_separator(self, cursor: int) -> bool:
        if self.masked[cursor] == ";":
            return True
        if self.masked[cursor] != "\n":
            return False
        if cursor in self.raw_newlines:
            return False
        previous = cursor - 1
        while previous >= 0 and self.source[previous].isspace():
            previous -= 1
        if previous < 0:
            return False
        return self.source[previous] not in NO_SEMICOLON_BEFORE


@lru_cache(maxsize=8)
def _pointer_context(
    masked: str,
    source: str,
    raw_newlines: frozenset[int],
) -> _PointerContext:
    return _PointerContext(masked, source, raw_newlines)


def pointer_type_declaration(
    masked: str,
    index: int,
    before: str,
    nocomment: str | None = None,
    raw_newlines: frozenset[int] | None = None,
) -> bool:
    """True when ``before`` ends a pointer-to-function type declaration line."""
    line = before.rsplit("\n", 1)[-1].strip()
    if _POINTER_DECL_LINE.match(line) is None:
        return False
    if _DECL_PREFIX.match(line):
        return True
    source = masked if nocomment is None else nocomment
    context = _pointer_context(
        masked, source, raw_newlines if raw_newlines is not None else frozenset()
    )
    opening = context.unmatched_opening(index)
    if opening is None:
        return False
    char, position = opening
    if char == "{":
        return _preceded_by(masked, position, r"struct")
    if not _preceded_by(masked, position, r"(?:var|type)"):
        return False
    start = context.spec_start(position + 1, index)
    return not _has_top_level_assign(masked[start:index])


def _spec_start(
    masked: str,
    source: str,
    start: int,
    end: int,
    raw_newlines: frozenset[int] | None = None,
) -> int:
    """Return the start of the grouped-declaration spec containing ``end``."""
    context = _pointer_context(
        masked, source, raw_newlines if raw_newlines is not None else frozenset()
    )
    return context.spec_start(start, end)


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


def _is_spec_separator(
    masked: str,
    source: str,
    cursor: int,
    raw_newlines: frozenset[int] | None = None,
) -> bool:
    if masked[cursor] == ";":
        return True
    if masked[cursor] != "\n":
        return False
    if raw_newlines is not None and cursor in raw_newlines:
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
    start = max(0, position - _PRECEDED_WINDOW)
    return re.search(rf"\b{keyword}\s*$", masked[start:position]) is not None
