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
NO_SEMICOLON_BEFORE = frozenset("=+-*/%&|^<>,.:?!([{")
_OPENERS = frozenset("([{")
_CLOSERS = frozenset(")]}")
_PRECEDED_WINDOW = 256
_DELIMITER_KIND = {
    "{": ("brace", True),
    "}": ("brace", False),
    "(": ("paren", True),
    ")": ("paren", False),
}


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
        stacks: dict[str, list[int]] = {"brace": [], "paren": []}
        for index, char in enumerate(self.masked):
            if not _track_delimiter(stacks, char, index):
                continue
            self._delimiter_positions.append(index)
            self._openings_after.append(_top_opening(stacks))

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
        for cursor in range(start, len(self.masked)):
            depth, stop = _spec_depth_step(self.masked[cursor], depth)
            if stop:
                break
            self._record_boundary(starts, cursor, depth)
        return starts

    def _record_boundary(self, starts: list[int], cursor: int, depth: int) -> None:
        if _is_spec_boundary(self, cursor, depth):
            starts.append(cursor + 1)

    def _is_separator(self, cursor: int) -> bool:
        if self.masked[cursor] == ";":
            return True
        if self.masked[cursor] != "\n" or cursor in self.raw_newlines:
            return False
        previous = _previous_nonspace(self.source, cursor)
        if previous < 0:
            return False
        return self.source[previous] not in NO_SEMICOLON_BEFORE


def _track_delimiter(
    stacks: dict[str, list[int]], char: str, index: int
) -> bool:
    kind = _DELIMITER_KIND.get(char)
    if kind is None:
        return False
    name, opening = kind
    if opening:
        stacks[name].append(index)
    elif stacks[name]:
        stacks[name].pop()
    return True


def _top_opening(stacks: dict[str, list[int]]) -> tuple[str, int] | None:
    candidates = [
        (label, values[-1])
        for label, values in (("{", stacks["brace"]), ("(", stacks["paren"]))
        if values
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[1])


def _spec_depth_step(char: str, depth: int) -> tuple[int, bool]:
    if char in _OPENERS:
        return depth + 1, False
    if char in _CLOSERS:
        return max(0, depth - 1), depth == 0
    return depth, False


def _is_spec_boundary(
    context: _PointerContext, cursor: int, depth: int
) -> bool:
    char = context.masked[cursor]
    if char in _OPENERS:
        return False
    if char in _CLOSERS:
        return False
    if depth:
        return False
    return context._is_separator(cursor)


def _previous_nonspace(source: str, cursor: int) -> int:
    previous = cursor - 1
    while previous >= 0 and source[previous].isspace():
        previous -= 1
    return previous


@lru_cache(maxsize=8)
def _pointer_context(
    masked: str,
    source: str,
    raw_newlines: frozenset[int],
) -> _PointerContext:
    return _PointerContext(masked, source, raw_newlines)


def make_pointer_context(
    masked: str,
    source: str | None,
    raw_newlines: frozenset[int] | None,
) -> _PointerContext:
    return _pointer_context(
        masked,
        masked if source is None else source,
        frozenset() if raw_newlines is None else raw_newlines,
    )


def pointer_type_declaration(
    masked: str,
    index: int,
    before: str,
    context: _PointerContext | None = None,
) -> bool:
    """True when ``before`` ends a pointer-to-function type declaration line."""
    line = before.rsplit("\n", 1)[-1].strip()
    if _POINTER_DECL_LINE.match(line) is None:
        return False
    if _DECL_PREFIX.match(line):
        return True
    active = context or make_pointer_context(masked, None, None)
    opening = active.unmatched_opening(index)
    if opening is None:
        return False
    char, position = opening
    if char == "{":
        return _preceded_by(masked, position, r"struct")
    if not _preceded_by(masked, position, r"(?:var|type)"):
        return False
    start = active.spec_start(position + 1, index)
    return not _has_top_level_assign(masked[start:index])


def _has_top_level_assign(text: str) -> bool:
    depth = 0
    for index, char in enumerate(text):
        if char in _OPENERS:
            depth += 1
        elif char in _CLOSERS:
            depth = max(0, depth - 1)
        elif _is_assign_at(text, index, depth):
            return True
    return False


def _is_assign_at(text: str, index: int, depth: int) -> bool:
    if depth != 0 or text[index] != "=":
        return False
    previous = text[index - 1] if index > 0 else ""
    following = text[index + 1] if index + 1 < len(text) else ""
    if previous in "=!<>:":
        return False
    return following != "="


def _preceded_by(masked: str, position: int, keyword: str) -> bool:
    start = max(0, position - _PRECEDED_WINDOW)
    return re.search(rf"\b{keyword}\s*$", masked[start:position]) is not None
