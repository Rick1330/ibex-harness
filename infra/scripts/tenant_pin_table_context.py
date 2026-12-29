#!/usr/bin/env python3
"""Bounded TABLE-shorthand query contexts for tenant-pin SQL scanning.

Called by ``tenant_pin_sql.py`` while collecting tenant table references. The
helpers lazily import the shared SQL token primitives from that module so the
tokenizer/parser remains single-sourced and there is no import cycle at load.

``build_scan_context`` precomputes per-token statement-starter and nearest
INSERT context in one pass, so per-TABLE checks are O(1) and arbitrarily wide
column lists are not bounded by a fixed token window.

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


class _ScanContext(list):
    """Depths list augmented with per-token statement context."""

    def __init__(self, depths: list[int]) -> None:
        super().__init__(depths)
        self.first_words: list[str | None] = [None] * len(depths)
        self.nearest_insert: list[int] = [-1] * len(depths)


def _is_insert_word(token: tuple[str, str]) -> bool:
    kind, text = token
    if kind != "word":
        return False
    return text.lower() == "insert"


def _is_semicolon_token(token: tuple[str, str]) -> bool:
    return token == ("punct", ";")


def _next_first_word(
    first: str | None, token: tuple[str, str]
) -> str | None:
    if first is not None:
        return first
    kind, text = token
    if kind != "word":
        return None
    return text.lower()


def _reset_first_on_semicolon(
    first: str | None,
    depth: int,
    token: tuple[str, str],
) -> str | None:
    if not _is_semicolon_token(token):
        return first
    if depth != 0:
        return first
    return None


def _update_insert_state(
    token: tuple[str, str],
    depth: int,
    index: int,
    last_insert: dict[int, int],
) -> None:
    if _is_insert_word(token):
        last_insert[depth] = index
        return
    if _is_semicolon_token(token):
        last_insert[depth] = -1


def build_scan_context(
    tokens: list[tuple[str, str]],
    depths: list[int],
) -> _ScanContext:
    """Single-pass statement-starter and nearest-INSERT context per token."""
    context = _ScanContext(depths)
    first: str | None = None
    last_insert: dict[int, int] = {}
    for index, token in enumerate(tokens):
        depth = depths[index]
        context.nearest_insert[index] = last_insert.get(depth, -1)
        first = _next_first_word(first, token)
        context.first_words[index] = first
        _update_insert_state(token, depth, index, last_insert)
        first = _reset_first_on_semicolon(first, depth, token)
    return context


def _scan_context(
    tokens: list[tuple[str, str]], depths: list[int]
) -> _ScanContext:
    if isinstance(depths, _ScanContext):
        return depths
    return build_scan_context(tokens, depths)


def _sql_statement_context(context: _ScanContext, index: int) -> bool:
    first = context.first_words[index]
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


def _nearest_insert_index(context: _ScanContext, index: int) -> int:
    return context.nearest_insert[index]


def _insert_query_context(
    tokens: list[tuple[str, str]],
    context: _ScanContext,
    index: int,
) -> bool:
    from tenant_pin_sql import _is_word

    insert_index = _nearest_insert_index(context, index)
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
    context = _scan_context(tokens, depths)
    if not _sql_statement_context(context, index):
        return False
    if direct_allowed:
        return True
    if _insert_query_context(tokens, context, index):
        return True
    return _explain_table_context(tokens, index)
