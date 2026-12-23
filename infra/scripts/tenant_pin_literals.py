#!/usr/bin/env python3
"""Literal decoding helpers for ``check-tenant-pin.py``.

Go string literals and PostgreSQL Unicode identifier literals are decoded here
so the rules module and the SQL tokenizer can share one scalar-value check.
"""

from __future__ import annotations

_GO_SIMPLE_ESCAPES = {
    "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
    "t": "\t", "v": "\v", "\\": "\\", '"': '"', "'": "'",
}
_GO_HEX_WIDTHS = {"x": 2, "u": 4, "U": 8}
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_OCTAL_DIGITS = frozenset("01234567")


def _scalar_char(codepoint: int) -> str | None:
    """Return the Unicode scalar character for ``codepoint``, or None."""
    if codepoint < 0:
        return None
    if codepoint > 0x10FFFF:
        return None
    if 0xD800 <= codepoint <= 0xDFFF:
        return None
    return chr(codepoint)


def _decode_go_hex(
    body: str, escape: str, index: int
) -> tuple[str, int] | None:
    """Decode a Go hex escape (``x``, ``u``, ``U``) starting after it."""
    width = _GO_HEX_WIDTHS.get(escape)
    if width is None:
        return None
    digits = body[index:index + width]
    if len(digits) != width:
        return None
    try:
        codepoint = int(digits, 16)
    except ValueError:
        return None
    char = _scalar_char(codepoint)
    if char is None:
        return None
    return char, index + width


def _decode_go_octal(
    body: str, escape: str, index: int
) -> tuple[str, int] | None:
    """Decode a Go three-digit octal escape starting at ``escape``."""
    if index + 2 > len(body):
        return None
    digits = escape + body[index:index + 2]
    if any(digit not in _OCTAL_DIGITS for digit in digits):
        return None
    return chr(int(digits, 8)), index + 2


def _decode_go_escape(
    body: str, escape: str, index: int
) -> tuple[str, int] | None:
    """Decode one Go escape whose letter is ``escape`` at ``index - 1``."""
    simple = _GO_SIMPLE_ESCAPES.get(escape)
    if simple is not None:
        return simple, index
    decoded = _decode_go_hex(body, escape, index)
    if decoded is not None:
        return decoded
    return _decode_go_octal(body, escape, index)


def _go_string_content(body: str) -> str:
    """Decode the escape sequences of a Go interpreted string literal."""
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            out.append(char)
            index += 1
            continue
        index += 1
        if index >= len(body):
            out.append("\\")
            break
        escape = body[index]
        index += 1
        decoded = _decode_go_escape(body, escape, index)
        if decoded is not None:
            char, index = decoded
            out.append(char)
            continue
        out.append("\\")
        out.append(escape)
    return "".join(out)


def _string_literal_value(literal: str) -> str:
    """The decoded value of a Go string literal (raw or interpreted).

    A decoded NUL is replaced with a newline so an escape inside one literal
    cannot forge the guard's internal part separator or a second SQL statement.
    """
    if literal.startswith("`"):
        return literal[1:-1].replace("\x00", "\n")
    return _go_string_content(literal[1:-1]).replace("\x00", "\n")


def _unicode_inner_value(text: str) -> str:
    """Strip ``U&`` quotes and backslashes from a PostgreSQL identifier token."""
    value = text[2:].lstrip()
    value = value.removeprefix('\\"')
    value = value.removeprefix('"')
    value = value.removesuffix('\\"')
    value = value.removesuffix('"')
    return value.replace('""', '"')


def _decode_unicode_escape(
    value: str, index: int
) -> tuple[str, int] | None:
    """Decode one PostgreSQL ``U&`` identifier escape starting at ``index``."""
    plus = value[index] == "+"
    position = index + 1 if plus else index
    width = 6 if plus else 4
    digits = value[position:position + width]
    if len(digits) != width:
        return None
    if any(digit not in _HEX_DIGITS for digit in digits):
        return None
    char = _scalar_char(int(digits, 16))
    if char is None:
        return None
    return char, position + width


def _unicode_quoted_value(text: str, escape_char: str) -> str:
    """Decode a PostgreSQL ``U&"..."`` identifier token."""
    value = _unicode_inner_value(text)
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != escape_char:
            out.append(char)
            index += 1
            continue
        index += 1
        if index >= len(value):
            out.append(escape_char)
            break
        if value[index] == escape_char:
            out.append(escape_char)
            index += 1
            continue
        decoded = _decode_unicode_escape(value, index)
        if decoded is None:
            out.append(escape_char)
            continue
        char, index = decoded
        out.append(char)
    return "".join(out)
