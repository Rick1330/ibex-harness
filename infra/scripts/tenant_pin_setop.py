#!/usr/bin/env python3
"""Bounded query-expression and set-operator grammar for tenant-pin parsing.

Supports a parenthesized query component followed by ``UNION``/``INTERSECT``/
``EXCEPT`` chains (with optional ``ALL``/``DISTINCT`` modifiers) and bounded
``ORDER BY``/``LIMIT``/``OFFSET``/``FETCH`` trailing clauses. Depth, term, and
trailing-clause bounds return ``None`` (indeterminate), so callers keep write
evidence while denying certified pin credit instead of silently losing a
write. Stdlib only.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from tenant_pin_tail_expr import (
    _is_punct,
    _is_word,
    _is_word_token,
    _matching_paren_index,
    _parse_expr_from_operand,
)
from tenant_pin_tail_window import _parse_order_items

QUERY_TERM_STARTERS = frozenset({"select", "with", "values", "table"})
_MAX_GROUP_DEPTH = 16
_MAX_SETOP_TERMS = 32
_MAX_TRAILING_CLAUSES = 8
_SETOP_WORDS = frozenset({"union", "intersect", "except"})
_SETOP_TOKENS = frozenset({("word", word) for word in _SETOP_WORDS})
_SETOP_MODIFIERS = frozenset({"all", "distinct"})


@dataclass(frozen=True)
class _QueryContext:
    open_case: int
    parse_statement: Callable[[list[tuple[str, str]], int], bool | None]
    allowed_starters: frozenset[str] | None
    depth: int = 0


def _is_setop_word(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word_token(tokens, index):
        return False
    return tokens[index][1] in _SETOP_WORDS


def _contains_setop(tokens: list[tuple[str, str]]) -> bool:
    return any(token in _SETOP_TOKENS for token in tokens)


def _is_row_word(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "row"):
        return True
    return _is_word(tokens, index, "rows")


def _is_fetch_direction(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "first"):
        return True
    return _is_word(tokens, index, "next")


def _is_word_pair(
    tokens: list[tuple[str, str]], index: int, left: str, right: str
) -> bool:
    if not _is_word(tokens, index, left):
        return False
    return _is_word(tokens, index + 1, right)


_LOGICAL_WORDS = frozenset({"and", "or"})


def _iter_top_level_tokens(
    tokens: list[tuple[str, str]], start: int, end: int
) -> Iterator[tuple[int, tuple[str, str], int]]:
    depth = 0
    for cursor in range(start, end):
        token = tokens[cursor]
        if token == ("punct", "("):
            depth += 1
            continue
        if token == ("punct", ")"):
            depth = max(0, depth - 1)
            continue
        yield cursor, token, depth


def _word_at_depth(
    token: tuple[str, str], depth: int, words: frozenset[str]
) -> bool:
    if depth != 0:
        return False
    if token[0] != "word":
        return False
    return token[1] in words


def _has_top_level_logical(
    tokens: list[tuple[str, str]], start: int, end: int
) -> bool:
    return any(
        _word_at_depth(token, depth, _LOGICAL_WORDS)
        for _cursor, token, depth in _iter_top_level_tokens(tokens, start, end)
    )


def _limit_expression_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    end = _parse_expr_from_operand(tokens, index, open_case)
    if end == -1:
        return -1
    if _has_top_level_logical(tokens, index, end):
        return -1
    return end


def _clause_expression_suffix_end(
    tokens: list[tuple[str, str]],
    start: int,
    open_case: int,
    suffix_end: Callable[[list[tuple[str, str]], int], int],
) -> int:
    cursor = _limit_expression_end(tokens, start, open_case)
    if cursor == -1:
        return -1
    return suffix_end(tokens, cursor)


def _percent_suffix_end(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if _is_word(tokens, cursor, "percent"):
        return cursor + 1
    return cursor


def _row_suffix_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if _is_row_word(tokens, cursor):
        return cursor + 1
    return cursor


def _fetch_count_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_row_word(tokens, index):
        return index
    return _clause_expression_suffix_end(
        tokens, index, open_case, _percent_suffix_end
    )


def _fetch_clause_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "fetch"):
        return -1
    cursor = index + 1
    if not _is_fetch_direction(tokens, cursor):
        return -1
    cursor = _fetch_count_end(tokens, cursor + 1, open_case)
    if cursor == -1:
        return -1
    if not _is_row_word(tokens, cursor):
        return -1
    cursor += 1
    if _is_word(tokens, cursor, "only"):
        return cursor + 1
    if _is_word_pair(tokens, cursor, "with", "ties"):
        return cursor + 2
    return -1


def _offset_clause_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    return _clause_expression_suffix_end(
        tokens, index + 1, open_case, _row_suffix_end
    )


def _trailing_clause_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_word_pair(tokens, index, "order", "by"):
        return _parse_order_items(tokens, index + 2, open_case)
    if _is_word(tokens, index, "limit"):
        return _limit_expression_end(tokens, index + 1, open_case)
    if _is_word(tokens, index, "offset"):
        return _offset_clause_end(tokens, index, open_case)
    if _is_word(tokens, index, "fetch"):
        return _fetch_clause_end(tokens, index, open_case)
    return index


def _trailing_clauses_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int | None:
    cursor = index
    clauses = 0
    while cursor < len(tokens):
        if clauses >= _MAX_TRAILING_CLAUSES:
            return None
        following = _trailing_clause_end(tokens, cursor, open_case)
        if following == -1:
            return -1
        if following == cursor:
            return cursor
        cursor = following
        clauses += 1
    return cursor


def _top_level_setop_index(
    tokens: list[tuple[str, str]], start: int
) -> int:
    for cursor, token, depth in _iter_top_level_tokens(
        tokens, start, len(tokens)
    ):
        if _word_at_depth(token, depth, _SETOP_WORDS):
            return cursor
    return len(tokens)


def _term_start_allowed(
    tokens: list[tuple[str, str]], start: int, context: _QueryContext
) -> bool:
    if context.allowed_starters is None:
        return True
    if not _is_word_token(tokens, start):
        return False
    return tokens[start][1] in context.allowed_starters


def _plain_term_end(
    tokens: list[tuple[str, str]], start: int, context: _QueryContext
) -> int | None:
    if not _term_start_allowed(tokens, start, context):
        return -1
    end = _top_level_setop_index(tokens, start)
    if end == start:
        return -1
    status = context.parse_statement(tokens[start:end], context.open_case)
    if status is None:
        return None
    if status:
        return end
    return -1


def _child_context(context: _QueryContext) -> _QueryContext:
    return _QueryContext(
        context.open_case,
        context.parse_statement,
        context.allowed_starters,
        context.depth + 1,
    )


def _paren_term_end(
    tokens: list[tuple[str, str]], start: int, context: _QueryContext
) -> int | None:
    close = _matching_paren_index(tokens, start + 1)
    if close == -1:
        return -1
    inner_status = _query_chain_ok(
        tokens[start + 1:close], _child_context(context)
    )
    if inner_status is None:
        return None
    if not inner_status:
        return -1
    return close + 1


def _term_end(
    tokens: list[tuple[str, str]], start: int, context: _QueryContext
) -> int | None:
    if _is_punct(tokens, start, "("):
        return _paren_term_end(tokens, start, context)
    return _plain_term_end(tokens, start, context)


def _consume_setop_modifier(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if not _is_word_token(tokens, cursor):
        return cursor
    if tokens[cursor][1] not in _SETOP_MODIFIERS:
        return cursor
    return cursor + 1


def _setop_operator_end(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if not _is_setop_word(tokens, cursor):
        return -1
    cursor = _consume_setop_modifier(tokens, cursor + 1)
    if cursor >= len(tokens):
        return -1
    return cursor


def _tail_end_status(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> bool | None:
    end = _trailing_clauses_end(tokens, index, open_case)
    if end is None:
        return None
    if end == -1:
        return False
    return end == len(tokens)


def _consume_query_chain(
    tokens: list[tuple[str, str]],
    context: _QueryContext,
    cursor: int,
    term_number: int,
) -> bool | None:
    while cursor < len(tokens):
        if term_number > _MAX_SETOP_TERMS:
            return None
        end = _term_end(tokens, cursor, context)
        if end is None:
            return None
        if end == -1:
            return False
        if end == len(tokens):
            return True
        if not _is_setop_word(tokens, end):
            return _tail_end_status(tokens, end, context.open_case)
        next_cursor = _setop_operator_end(tokens, end)
        if next_cursor == -1:
            return False
        cursor = next_cursor
        term_number += 1
    return False


def _query_chain_ok(
    tokens: list[tuple[str, str]], context: _QueryContext
) -> bool | None:
    if not tokens:
        return False
    if context.depth > _MAX_GROUP_DEPTH:
        return None
    return _consume_query_chain(tokens, context, 0, 1)


def query_expression_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: Callable[[list[tuple[str, str]], int], bool | None],
    allowed_starters: frozenset[str] | None = None,
) -> bool | None:
    """Tri-state: True valid, False malformed, None bound-indeterminate."""
    context = _QueryContext(open_case, parse_statement, allowed_starters)
    return _query_chain_ok(tokens, context)


_SYNTHETIC_FIRST_TERM = [("word", "select"), ("number", "1")]


def setop_tail_expression_ok(
    tokens: list[tuple[str, str]],
    index: int,
    open_case: int,
    depth: int,
) -> bool | None:
    """Validate a set-op tail with a synthetic first term and given depth."""
    from tenant_pin_tail_clause import _later_source_statement_ok

    context = _QueryContext(
        open_case, _later_source_statement_ok, QUERY_TERM_STARTERS, depth
    )
    return _query_chain_ok(_SYNTHETIC_FIRST_TERM + tokens[index:], context)
