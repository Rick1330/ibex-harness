#!/usr/bin/env python3
"""Shared token and relation helpers for later-statement validation."""

from __future__ import annotations

from tenant_pin_tail_expr import (
    _RESERVED_WORDS,
    _is_ident_token,
    _is_punct,
    _is_word,
    _is_word_token,
    _parse_expr_from_operand,
    _skip_qualified_words,
)

_RELATION_ALIAS_STOP = frozenset(
    {
        "all", "as", "cross", "current_date", "current_time",
        "current_timestamp", "current_user", "default", "distinct", "else",
        "end", "except", "exists", "fetch", "for", "from", "full", "group",
        "having", "inner", "intersect", "into", "join", "lateral", "left",
        "limit", "localtime", "localtimestamp", "natural", "offset", "on",
        "only", "order", "outer", "returning", "right", "select",
        "session_user", "set", "system_user", "table", "then", "union",
        "user", "using", "values", "when", "where", "window", "with",
    }
)
_ALIAS_BLOCKED = _RESERVED_WORDS | _RELATION_ALIAS_STOP


def _word_in(tokens: list[tuple[str, str]], index: int, words: frozenset[str]) -> bool:
    return _is_word_token(tokens, index) and tokens[index][1] in words


def _alias_ident_ok(token: tuple[str, str]) -> bool:
    if token[0] == "quoted":
        return True
    if token[0] != "word":
        return False
    return token[1] not in _ALIAS_BLOCKED


def _qualified_name_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_ident_token(tokens, index):
        return -1
    return _skip_qualified_words(tokens, index + 1)


def _target_alias_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if _is_word(tokens, cursor, "as"):
        if cursor + 1 < len(tokens) and _alias_ident_ok(tokens[cursor + 1]):
            return cursor + 2
        return -1
    if cursor < len(tokens) and _alias_ident_ok(tokens[cursor]):
        return cursor + 1
    return cursor


def _relation_target_end(
    tokens: list[tuple[str, str]], index: int, *, allow_alias: bool
) -> int:
    cursor = index + 1 if _is_word(tokens, index, "only") else index
    cursor = _qualified_name_end(tokens, cursor)
    if cursor == -1:
        return -1
    if _is_punct(tokens, cursor, "*"):
        cursor += 1
    if not allow_alias:
        return cursor
    return _target_alias_end(tokens, cursor)


def _target_list_end(
    tokens: list[tuple[str, str]], cursor: int, *, allow_alias: bool
) -> int:
    cursor = _relation_target_end(tokens, cursor, allow_alias=allow_alias)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _relation_target_end(tokens, cursor + 1, allow_alias=allow_alias)
        if cursor == -1:
            return -1
    return cursor


def _matches_word_sequence(
    tokens: list[tuple[str, str]], index: int, sequence: tuple[str, ...]
) -> bool:
    for offset, word in enumerate(sequence):
        if not _is_word(tokens, index + offset, word):
            return False
    return True


def _is_name_token(tokens: list[tuple[str, str]], index: int) -> bool:
    if index >= len(tokens):
        return False
    return tokens[index][0] in ("word", "quoted", "string")


def _returning_alias_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if tokens[cursor - 1] == ("punct", "*"):
        return cursor
    if _is_word(tokens, cursor, "as"):
        if cursor + 1 < len(tokens) and _alias_ident_ok(tokens[cursor + 1]):
            return cursor + 2
        return -1
    if cursor < len(tokens) and _alias_ident_ok(tokens[cursor]):
        return cursor + 1
    return cursor


def _returning_item_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_expr_from_operand(tokens, index, open_case)
    if cursor == -1:
        return -1
    return _returning_alias_end(tokens, cursor)


def _returning_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _returning_item_end(tokens, index, open_case)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _returning_item_end(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
    return cursor
