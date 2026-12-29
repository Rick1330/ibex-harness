#!/usr/bin/env python3
"""Shared token and relation helpers for later-statement validation."""

from __future__ import annotations

from typing import Callable

from tenant_pin_tail_expr import (
    _RESERVED_WORDS,
    _is_ident_token,
    _is_punct,
    _is_word,
    _is_word_token,
    _parse_expr_from_operand,
    _parse_operand,
    _parse_type_name,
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


def _alias_end(tokens: list[tuple[str, str]], cursor: int) -> int:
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
    return _alias_end(tokens, cursor)


def _comma_list_end(
    tokens: list[tuple[str, str]], index: int, item_end
) -> int:
    cursor = item_end(tokens, index)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = item_end(tokens, cursor + 1)
        if cursor == -1:
            return -1
    return cursor


def _target_list_end(
    tokens: list[tuple[str, str]], cursor: int, *, allow_alias: bool
) -> int:
    def item_end(ts: list[tuple[str, str]], ix: int) -> int:
        return _relation_target_end(ts, ix, allow_alias=allow_alias)

    return _comma_list_end(tokens, cursor, item_end)


def _matches_word_sequence(
    tokens: list[tuple[str, str]], index: int, sequence: tuple[str, ...]
) -> bool:
    for offset, word in enumerate(sequence):
        if not _is_word(tokens, index + offset, word):
            return False
    return True


def _prepare_types_end(tokens: list[tuple[str, str]], index: int) -> int:
    """End of an optional ``PREPARE name (type, ...)`` type list."""
    if not _is_punct(tokens, index, "("):
        return index
    cursor = index + 1
    if _is_punct(tokens, cursor, ")"):
        return cursor + 1
    while True:
        cursor = _parse_type_name(tokens, cursor)
        if cursor == -1:
            return -1
        if _is_punct(tokens, cursor, ")"):
            return cursor + 1
        if not _is_punct(tokens, cursor, ","):
            return -1
        cursor += 1


_ItemEnd = Callable[[list[tuple[str, str]], int], int]


def _option_group_end(
    tokens: list[tuple[str, str]], index: int, item_end: _ItemEnd
) -> int:
    """End of a non-empty ``(option [, ...])`` group, or ``-1``."""
    if not _is_punct(tokens, index, "("):
        return -1
    cursor = index + 1
    while True:
        cursor = item_end(tokens, cursor)
        if cursor == -1:
            return -1
        if _is_punct(tokens, cursor, ")"):
            return cursor + 1
        if not _is_punct(tokens, cursor, ","):
            return -1
        cursor += 1


def _is_option_boundary(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_punct(tokens, index, ","):
        return True
    return _is_punct(tokens, index, ")")


def _is_boolean_option_token(token: tuple[str, str]) -> bool:
    if token[0] == "number":
        return token[1] in ("0", "1")
    if token[0] != "word":
        return False
    return token[1] in ("true", "false", "on", "off")


def _boolean_option_value_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if _is_option_boundary(tokens, index):
        return index
    if index >= len(tokens):
        return -1
    if not _is_boolean_option_token(tokens[index]):
        return -1
    return index + 1


def _enum_option_value_end(
    tokens: list[tuple[str, str]], index: int, values: frozenset[str]
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token[0] != "word":
        return -1
    if token[1] not in values:
        return -1
    return index + 1


_EXPLAIN_BOOLEAN_OPTIONS = frozenset(
    {
        "analyze", "analyse", "verbose", "costs", "settings", "generic_plan",
        "buffers", "wal", "timing", "summary", "memory",
    }
)
_EXPLAIN_FORMAT_VALUES = frozenset({"text", "json", "xml", "yaml"})
_EXPLAIN_SERIALIZE_VALUES = frozenset({"text", "binary"})


def _explain_option_item_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token[0] != "word":
        return -1
    name = token[1]
    cursor = index + 1
    if name in _EXPLAIN_BOOLEAN_OPTIONS:
        return _boolean_option_value_end(tokens, cursor)
    if name == "format":
        return _enum_option_value_end(tokens, cursor, _EXPLAIN_FORMAT_VALUES)
    if name == "serialize":
        return _enum_option_value_end(tokens, cursor, _EXPLAIN_SERIALIZE_VALUES)
    return -1


def _explain_options_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    """End of a validated ``EXPLAIN (option [, ...])`` group, or ``-1``."""
    return _option_group_end(tokens, index, _explain_option_item_end)


def _is_name_token(tokens: list[tuple[str, str]], index: int) -> bool:
    if index >= len(tokens):
        return False
    return tokens[index][0] in ("word", "quoted", "string")


def _assignment_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_operand(tokens, index, open_case)
    if cursor == -1:
        return -1
    if not _is_punct(tokens, cursor, "="):
        return -1
    return _parse_expr_from_operand(tokens, cursor + 1, open_case)


def _assignments_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _assignment_end(tokens, index, open_case)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _assignment_end(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
    return cursor


def _returning_alias_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if tokens[cursor - 1] == ("punct", "*"):
        return cursor
    return _alias_end(tokens, cursor)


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
    def item_end(ts: list[tuple[str, str]], ix: int) -> int:
        return _returning_item_end(ts, ix, open_case)

    return _comma_list_end(tokens, index, item_end)
