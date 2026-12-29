#!/usr/bin/env python3
"""SQL scanning helpers for ``check-tenant-pin.py`` GUC predicates.

This module owns the linear scanners that find SQL comments and quoted
regions (single-quoted strings, ``E'...'`` escape strings, ``$tag$`` dollar
strings, and double-quoted identifiers) and the statement-text normalisation
built on them. It also owns the grouping-paren balance and quote-aware
format-marker checks, so ``tenant_pin_rules.py`` keeps the predicates and
statement grammar.

Stdlib only. Imported by ``check-tenant-pin.py`` from the same directory.
"""

from __future__ import annotations

import re

from tenant_pin_sql import _block_comment_end

_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_]\w*)?\$")


def _comment_end(text: str, index: int) -> int:
    """Offset just past the SQL comment at ``index``; ``index`` when none.

    Both comment forms are recognised: a block comment (``/* ... */``) and a
    line comment (``-- ...``) that runs to the newline. PostgreSQL block
    comments nest, so the body is scanned with a depth count. An unterminated
    comment runs to the end of the text, which is how SQL's lexer treats it.
    """
    if text.startswith("/*", index):
        return _block_comment_end(text, index)
    if text.startswith("--", index):
        newline = text.find("\n", index + 2)
        return len(text) if newline == -1 else newline + 1
    return index


def _strip_leading_comments(text: str) -> int:
    """Offset of the first token after leading SQL comments and whitespace.

    A statement may begin after one or more comments, so the guard skips them
    before anchoring the statement grammar. This walks the text once: whitespace
    advances one character, a comment is skipped in a single ``find`` over a
    span no later comment overlaps, and the first other character ends the walk.
    There is no regex quantifier over comment alternatives, so the cost is
    linear and a crafted literal cannot drive it into backtracking.
    """
    index = 0
    length = len(text)
    while index < length:
        if text[index].isspace():
            index += 1
            continue
        end = _comment_end(text, index)
        if end == index:
            break
        index = end
    return index


def _is_escaped_char(char: str, backslash_escapes: bool) -> bool:
    if not backslash_escapes:
        return False
    return char == "\\"


def _is_doubled_quote(text: str, index: int, quote: str) -> bool:
    if index + 1 >= len(text):
        return False
    return text[index + 1] == quote


def _skip_quoted_body(
    text: str, index: int, quote: str, backslash_escapes: bool
) -> int:
    length = len(text)
    while index < length:
        if _is_escaped_char(text[index], backslash_escapes):
            index += 2
            continue
        if text[index] != quote:
            index += 1
            continue
        if _is_doubled_quote(text, index, quote):
            index += 2
            continue
        return index + 1
    return length


def _skip_sql_quoted(text: str, index: int, quote: str) -> int:
    """Offset just past a doubled-quote SQL string starting at ``index``."""
    return _skip_quoted_body(text, index + 1, quote, False)


def _skip_sql_estring(text: str, index: int) -> int:
    """Offset just past a PostgreSQL ``E'...'`` string starting at ``index``."""
    return _skip_quoted_body(text, index + 2, "'", True)


def _is_sql_estring_start(text: str, index: int) -> bool:
    """True when ``E'`` or ``e'`` opens an escape string at ``index``."""
    if text[index] not in ("E", "e"):
        return False
    if index + 1 >= len(text):
        return False
    if text[index + 1] != "'":
        return False
    if index == 0:
        return True
    return not (text[index - 1].isalnum() or text[index - 1] == "_")


def _is_dollar_quote_boundary(text: str, index: int) -> bool:
    """True when ``$`` at ``index`` cannot be part of a preceding identifier."""
    if index == 0:
        return True
    previous = text[index - 1]
    return not (previous.isalnum() or previous in "_$")


def _dollar_quote_end(text: str, index: int) -> int:
    if not _is_dollar_quote_boundary(text, index):
        return index
    match = _DOLLAR_TAG.match(text, index)
    if match is None:
        return index
    tag = match.group(0)
    close = text.find(tag, match.end())
    return len(text) if close == -1 else close + len(tag)


def _opaque_sql_end(text: str, index: int) -> int:
    """Offset past a quoted SQL region at ``index``; ``index`` when none."""
    if _is_sql_estring_start(text, index):
        return _skip_sql_estring(text, index)
    char = text[index]
    if char == "$":
        return _dollar_quote_end(text, index)
    if char in ("'", '"'):
        return _skip_sql_quoted(text, index, char)
    return index


def _strip_comments(text: str) -> str:
    """Remove SQL comments, replacing each with a single space.

    A comment is never evidence, so the pin and GUC predicates read this text:
    a commented-out ``pgtenant.PinOrg`` or ``SET LOCAL ROLE ibex_app`` must not
    satisfy the pin. One space, not an empty string, keeps tokens a comment
    separated from fusing into a token SQL would not have (``SE/*x*/T`` is not
    ``SET``). Quoted strings and identifiers -- including ``$tag$`` dollar-quoted
    bodies -- are copied verbatim so a ``/*`` or ``--`` inside a SQL string value
    is not treated as a comment, and block comments nest. Linear: each
    character is copied once and each comment span is found once.
    """
    parts: list[str] = []
    index = 0
    last = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end != index:
            index = opaque_end
            continue
        end = _comment_end(text, index)
        if end == index:
            index += 1
            continue
        parts.append(text[last:index])
        parts.append(" ")
        index = end
        last = end
    parts.append(text[last:])
    return "".join(parts)


def _statement_text(literal: str) -> str:
    """The literal from its first token on, with every comment removed.

    The leading-comment walk handles the prefix; ``_strip_comments`` handles a
    comment between the remaining tokens. The result is what the anchored
    statement grammars match, so a statement behind a comment is still seen
    while text inside a comment is never part of the statement.
    """
    start = _strip_leading_comments(literal)
    return _strip_comments(literal[start:])


def _paren_step(text: str, index: int, depth: int) -> tuple[int, int, bool]:
    opaque_end = _opaque_sql_end(text, index)
    if opaque_end != index:
        return opaque_end, depth, False
    char = text[index]
    if char == "(":
        return index + 1, depth + 1, False
    if char == ")":
        depth -= 1
        return index + 1, depth, depth == 0
    return index + 1, depth, False


def _closing_paren(text: str, opening: int) -> int:
    """Offset just past the ``)`` matching the ``(`` at ``opening``."""
    depth = 0
    index = opening
    while index < len(text):
        index, depth, done = _paren_step(text, index, depth)
        if done:
            return index
    return len(text)


def _matching_paren_end(text: str, opening: int) -> int:
    """Offset just past the matching ``)``, or ``-1`` when it is unclosed."""
    depth = 0
    index = opening
    while index < len(text):
        index, depth, done = _paren_step(text, index, depth)
        if done:
            return index
    return -1


def _strip_leading_statement_separators(text: str) -> str:
    """``text`` with leading whitespace and empty-statement ``;`` removed."""
    rest = text.lstrip()
    while rest.startswith(";"):
        rest = rest[1:].lstrip()
    return rest


def _statement_opener(text: str) -> str:
    """``text`` after leading whitespace, empty statements, and grouping ``(``."""
    rest = _strip_leading_statement_separators(text)
    while rest.startswith("("):
        rest = _strip_leading_statement_separators(rest[1:])
    return rest


def _group_balance_step(char: str, depth: int) -> tuple[int, bool]:
    if char == "(":
        return depth + 1, True
    if char != ")":
        return depth, True
    depth -= 1
    return depth, depth >= 0


def _statement_groups_balanced(text: str) -> bool:
    """True when every grouping paren in the statement is matched.

    A query wrapper such as ``(SELECT ...)`` or a parenthesized nested query
    in ``CREATE ... AS (SELECT ...)`` is bounded only when its grouping parens
    close; an unclosed fragment is not write evidence. Quoted SQL regions are
    skipped so a literal ``(`` or ``)`` in a value does not affect the count,
    and an unmatched ``)`` is rejected as well.
    """
    depth = 0
    index = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end != index:
            index = opaque_end
            continue
        depth, balanced = _group_balance_step(text[index], depth)
        if not balanced:
            return False
        index += 1
    return depth == 0


def _search_outside_sql_quotes(text: str, pattern: re.Pattern[str]) -> bool:
    """True when ``pattern`` matches SQL text outside quoted regions.

    Single-quoted strings (including doubled ``''``), ``E'...'`` escape
    strings, ``$tag$`` dollar-quoted strings, and double-quoted identifiers are
    opaque, so a Go format marker used as a SQL value or identifier is not
    mistaken for a format string. Unquoted text -- including SQL operators --
    is searched as-is.
    """
    index = 0
    segment_start = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end == index:
            index += 1
            continue
        if pattern.search(text[segment_start:index]) is not None:
            return True
        index = opaque_end
        segment_start = opaque_end
    return pattern.search(text[segment_start:]) is not None


def _search_inside_sql_quotes(text: str, pattern: re.Pattern[str]) -> bool:
    """True when ``pattern`` matches text inside a quoted SQL region."""
    index = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end == index:
            index += 1
            continue
        if pattern.search(text[index:opaque_end]) is not None:
            return True
        index = opaque_end
    return False
