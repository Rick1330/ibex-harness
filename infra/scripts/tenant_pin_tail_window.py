#!/usr/bin/env python3
"""ORDER/WINDOW clause helpers for tenant-pin GUC-tail parsing."""

from __future__ import annotations

from tenant_pin_tail_expr import (
    _is_ident_token,
    _is_punct,
    _is_word,
    _matching_paren_index,
    _parse_expr_from_operand,
    _parse_expr_list,
    _parse_operand,
)

def _consume_order_modifiers(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = _consume_collate(tokens, index)
    cursor = _consume_order_direction(tokens, cursor)
    cursor = _consume_using_operator(tokens, cursor)
    return _consume_nulls_order(tokens, cursor)

def _consume_collate(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "collate"):
        return index
    if not _is_ident_token(tokens, index + 1):
        return index
    return index + 2

def _consume_using_operator(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "using"):
        return index
    if index + 1 >= len(tokens):
        return index
    return index + 2

def _consume_order_direction(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_word(tokens, index, "asc"):
        return index + 1
    if _is_word(tokens, index, "desc"):
        return index + 1
    return index

def _consume_nulls_order(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "nulls"):
        return index
    if _is_word(tokens, index + 1, "first"):
        return index + 2
    if _is_word(tokens, index + 1, "last"):
        return index + 2
    return index

def _parse_order_items(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = index
    while True:
        cursor = _parse_expr_from_operand(tokens, cursor, open_case)
        if cursor == -1:
            return -1
        cursor = _consume_order_modifiers(tokens, cursor)
        if not _is_punct(tokens, cursor, ","):
            return cursor
        cursor += 1

def _parse_frame_bound(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_unbounded_bound(tokens, index)
    if cursor != -1:
        return cursor
    cursor = _parse_current_row_bound(tokens, index)
    if cursor != -1:
        return cursor
    cursor = _parse_operand(tokens, index, open_case)
    if cursor == -1:
        return -1
    return _parse_bound_direction(tokens, cursor)


def _parse_unbounded_bound(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_word(tokens, index, "unbounded"):
        return -1
    return _parse_bound_direction(tokens, index + 1)


def _parse_current_row_bound(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_word(tokens, index, "current"):
        return -1
    if not _is_word(tokens, index + 1, "row"):
        return -1
    return index + 2


def _parse_bound_direction(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if _is_word(tokens, index, "preceding"):
        return index + 1
    if _is_word(tokens, index, "following"):
        return index + 1
    return -1


def _parse_frame_exclusion(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_word(tokens, index, "exclude"):
        return index
    if _is_word(tokens, index + 1, "current"):
        return _parse_exclusion_suffix(tokens, index + 1, "row", index + 3)
    if _is_word(tokens, index + 1, "group"):
        return index + 2
    if _is_word(tokens, index + 1, "ties"):
        return index + 2
    if _is_word(tokens, index + 1, "no"):
        return _parse_exclusion_suffix(tokens, index + 1, "others", index + 3)
    return -1


def _parse_exclusion_suffix(
    tokens: list[tuple[str, str]], index: int, word: str, result: int
) -> int:
    if _is_word(tokens, index + 1, word):
        return result
    return -1


def _parse_window_frame(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = index + 1
    if _is_word(tokens, cursor, "between"):
        cursor = _parse_frame_bound(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
        if not _is_word(tokens, cursor, "and"):
            return -1
        cursor = _parse_frame_bound(tokens, cursor + 1, open_case)
    else:
        cursor = _parse_frame_bound(tokens, cursor, open_case)
    if cursor == -1:
        return -1
    return _parse_frame_exclusion(tokens, cursor)


def _parse_window_body(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    close = _matching_paren_index(tokens, index)
    if close == -1:
        return -1
    inner = tokens[index:close]
    cursor = _parse_window_partition(inner, 0, open_case)
    if cursor == -1:
        return -1
    cursor = _parse_window_order(inner, cursor, open_case)
    if cursor == -1:
        return -1
    cursor = _parse_window_clause(inner, cursor, open_case)
    if cursor == -1:
        return -1
    return close + 1 if cursor == len(inner) else -1


def _parse_window_partition(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "partition"):
        return index
    if not _is_word(tokens, index + 1, "by"):
        return -1
    return _parse_expr_list(tokens, index + 2, open_case)


def _parse_window_order(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "order"):
        return index
    if not _is_word(tokens, index + 1, "by"):
        return -1
    return _parse_order_items(tokens, index + 2, open_case)


_FRAME_KEYWORDS = frozenset({"rows", "range", "groups"})


def _parse_window_clause(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if index >= len(tokens):
        return index
    if tokens[index][0] != "word":
        return index
    if tokens[index][1] not in _FRAME_KEYWORDS:
        return index
    return _parse_window_frame(tokens, index, open_case)
