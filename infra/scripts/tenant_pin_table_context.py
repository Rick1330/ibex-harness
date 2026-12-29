#!/usr/bin/env python3
"""Bounded TABLE-shorthand query contexts for tenant-pin SQL scanning.

Called by ``tenant_pin_sql.py`` while collecting tenant table references. The
helpers lazily import the shared SQL token primitives from that module so the
tokenizer/parser remains single-sourced and there is no import cycle at load.

Stdlib only.
"""

from __future__ import annotations

_EXPLAIN_OPTION_WORDS = frozenset({"analyze", "analyse", "verbose"})
_SQL_STATEMENT_STARTERS = frozenset(
    {
        "select", "with", "insert", "update", "delete", "merge", "values",
        "table", "create", "prepare", "declare", "explain", "copy", "lock",
        "truncate", "analyze", "call", "execute", "set", "reset", "begin",
        "start", "commit", "end", "rollback", "abort", "savepoint", "release",
        "deallocate", "do",
    }
)
_INSERT_SCAN_LIMIT = 128


def _first_word_between(
    tokens: list[tuple[str, str]], start: int, end: int
) -> str | None:
    for cursor in range(start, end + 1):
        kind, text = tokens[cursor]
        if kind == "word":
            return text.lower()
    return None


def _is_top_level_semicolon(
    tokens: list[tuple[str, str]],
    depths: list[int],
    cursor: int,
) -> bool:
    if depths[cursor] != 0:
        return False
    kind, text = tokens[cursor]
    if kind != "punct":
        return False
    return text == ";"


def _segment_start(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> int:
    cursor = index - 1
    while cursor >= 0:
        if _is_top_level_semicolon(tokens, depths, cursor):
            return cursor + 1
        cursor -= 1
    return 0


def _sql_statement_context(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> bool:
    start = _segment_start(tokens, depths, index)
    first = _first_word_between(tokens, start, index)
    if first is None:
        return False
    return first in _SQL_STATEMENT_STARTERS


def _is_explain_option_word(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    from tenant_pin_sql import _is_word

    return any(
        _is_word(tokens, index, word) for word in _EXPLAIN_OPTION_WORDS
    )


def _explain_table_context(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    from tenant_pin_sql import _is_word

    cursor = index - 1
    while _is_explain_option_word(tokens, cursor):
        cursor -= 1
    return _is_word(tokens, cursor, "explain")


def _paren_depth_step(token: tuple[str, str], depth: int) -> int:
    if token == ("punct", "("):
        return depth + 1
    if token == ("punct", ")"):
        return depth - 1
    return depth


def _column_group_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    from tenant_pin_sql import _is_punct

    if not _is_punct(tokens, index, "("):
        return index
    cursor = index
    depth = 0
    while cursor < len(tokens):
        depth = _paren_depth_step(tokens[cursor], depth)
        cursor += 1
        if depth == 0:
            return cursor
    return -1


def _insert_alias_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    from tenant_pin_sql import _is_identifier_token, _is_word

    if not _is_word(tokens, index, "as"):
        return index
    if not _is_identifier_token(tokens, index + 1):
        return -1
    return index + 2


def _overriding_kind_ok(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    from tenant_pin_sql import _is_word

    if _is_word(tokens, index, "system"):
        return True
    return _is_word(tokens, index, "user")


def _overriding_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    from tenant_pin_sql import _is_word

    if not _is_word(tokens, index, "overriding"):
        return index
    if not _overriding_kind_ok(tokens, index + 1):
        return -1
    if not _is_word(tokens, index + 2, "value"):
        return -1
    return index + 3


def _insert_target_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    from tenant_pin_sql import _is_punct, _parse_table_ref

    _name, after = _parse_table_ref(tokens, index)
    if after == index:
        return -1
    if _is_punct(tokens, after, "*"):
        after += 1
    after = _insert_alias_end(tokens, after)
    if after == -1:
        return -1
    after = _column_group_end(tokens, after)
    if after == -1:
        return -1
    return _overriding_end(tokens, after)


def _nearest_insert_index(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> int:
    from tenant_pin_sql import _is_word

    base = depths[index]
    start = max(0, index - _INSERT_SCAN_LIMIT)
    for cursor in range(index - 1, start - 1, -1):
        if depths[cursor] != base:
            continue
        if tokens[cursor] == ("punct", ";"):
            return -1
        if _is_word(tokens, cursor, "insert"):
            return cursor
    return -1


def _insert_query_context(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> bool:
    from tenant_pin_sql import _is_word

    insert_index = _nearest_insert_index(tokens, depths, index)
    if insert_index == -1:
        return False
    if not _is_word(tokens, insert_index + 1, "into"):
        return False
    return _insert_target_end(tokens, insert_index + 2) == index


def _table_command_context(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    direct_allowed: bool,
) -> bool:
    if not _sql_statement_context(tokens, depths, index):
        return False
    if direct_allowed:
        return True
    if _insert_query_context(tokens, depths, index):
        return True
    return _explain_table_context(tokens, index)
