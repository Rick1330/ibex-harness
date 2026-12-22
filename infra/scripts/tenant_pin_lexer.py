#!/usr/bin/env python3
"""Lexing helpers for ``check-tenant-pin.py``.

The guard keeps parsing, rule predicates, literal decoding, and SQL
table-reference helpers in separate modules. This module holds the context-free
scanning: comments and string/rune literals are blanked so braces and keywords
inside SQL or prose cannot steer the parser, while a second copy keeps string
contents (the SQL lives there) and drops only comments. Balanced delimiters are
matched here too, because every later parser step needs them.

Stdlib only. Imported by ``check-tenant-pin.py`` from the same directory.
"""

from __future__ import annotations

from itertools import accumulate


def _blank(chars: list[str], start: int, end: int) -> None:
    """Replace a span with spaces, preserving newlines and offsets."""
    for index in range(start, end):
        if chars[index] != "\n":
            chars[index] = " "


def lex(source: str) -> tuple[str, str]:
    """Return (masked, nocomment), without raw-string newline offsets."""
    masked, nocomment, _ = lex_with_raw_newlines(source)
    return masked, nocomment


def lex_with_raw_newlines(source: str) -> tuple[str, str, frozenset[int]]:
    """Return (masked, nocomment, raw_newline_offsets).

    ``masked`` has comments and every string/rune literal blanked, so braces and
    keywords inside SQL or prose cannot steer the parser. ``nocomment`` keeps
    string contents -- the SQL lives there -- while dropping comments, so a
    commented-out query is not mistaken for a live read. Raw-string newlines
    remain newlines in both copies, so their offsets are recorded explicitly.
    """
    masked = list(source)
    nocomment = list(source)
    raw_newlines: set[int] = set()
    index = 0
    while index < len(source):
        if source[index] == "`":
            end = _scan_raw_string(source, index, masked)
            raw_newlines.update(
                position
                for position in range(index + 1, end)
                if source[position] == "\n"
            )
            index = end
        else:
            index = _scan_token(source, index, masked, nocomment)
    return "".join(masked), "".join(nocomment), frozenset(raw_newlines)


def _scan_token(source: str, index: int, masked: list[str], nocomment: list[str]) -> int:
    """Mask the token at ``index`` and return the offset just past it.

    Only ``masked`` loses string literal text. ``nocomment`` keeps it, because
    the SQL the guard reads lives inside Go string literals.
    """
    char = source[index]
    if char == "/":
        return _scan_slash(source, index, masked, nocomment)
    if char in ('"', "'"):
        return _scan_string(source, index, masked)
    if char == "`":
        return _scan_raw_string(source, index, masked)
    return index + 1


def _scan_slash(source: str, index: int, masked: list[str], nocomment: list[str]) -> int:
    """Mask a line or block comment; a lone ``/`` just advances one character."""
    if source.startswith("//", index):
        end = _line_comment_end(source, index)
    elif source.startswith("/*", index):
        end = _block_comment_end(source, index)
    else:
        return index + 1
    _blank(masked, index, end)
    _blank(nocomment, index, end)
    return end


def _line_comment_end(source: str, index: int) -> int:
    """Offset of the newline that ends the ``//`` comment at ``index``."""
    end = source.find("\n", index)
    return len(source) if end == -1 else end


def _block_comment_end(source: str, index: int) -> int:
    """Offset just past the ``*/`` that closes the comment, or the text end."""
    end = source.find("*/", index + 2)
    return len(source) if end == -1 else end + 2


def _scan_string(source: str, index: int, masked: list[str]) -> int:
    """Blank the interpreted string or rune literal that starts at ``index``.

    A backslash escapes the next byte, so the scan skips two characters at a
    time. An unterminated literal runs to the end of the source.
    """
    quote = source[index]
    end = index + 1
    while end < len(source):
        if source[end] == "\\":
            end += 2
            continue
        if source[end] == quote:
            end += 1
            break
        end += 1
    end = min(end, len(source))
    _blank(masked, index, end)
    return end


def _scan_raw_string(source: str, index: int, masked: list[str]) -> int:
    """Blank the backquoted string at ``index``; an unterminated one runs on."""
    end = source.find("`", index + 1)
    end = len(source) if end == -1 else end + 1
    _blank(masked, index, end)
    return end


def _match_pair(text: str, start: int, opening: str, closing: str) -> int:
    """Offset of the ``closing`` that balances ``opening`` at ``start``; -1 if none.

    ``start`` is always the opening character. The first index whose running
    nesting depth falls back to zero is the matching close; deriving the depths
    with a generator keeps the loop free of a nested branch. The initial depth
    belongs to ``start`` itself, so the depths are enumerated from ``start``,
    not ``start + 1``.
    """
    deltas = (_nesting_delta(char, opening, closing) for char in text[start + 1:])
    depths = accumulate(deltas, initial=1)
    return next(
        (index for index, depth in enumerate(depths, start) if depth == 0),
        -1,
    )


def _nesting_delta(char: str, opening: str, closing: str) -> int:
    """How much one character changes the nesting depth."""
    return (char == opening) - (char == closing)
