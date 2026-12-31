#!/usr/bin/env python3
"""Bounded statement-starter and tail helpers for GUC-write detection.

The prefix gate in ``tenant_pin_prefix.py`` asks where a nested query starter
begins for ``CREATE ... AS SELECT``, ``COPY (query)`` (SELECT/WITH/VALUES/
TABLE/MERGE/INSERT INTO, including grouped extra parens), ``PREPARE ... AS
SELECT``, and ``DECLARE ... CURSOR FOR SELECT``; ``_statement_prefix_ok`` then
validates that nested prefix. This module owns those starter parsers and the
matching COPY-query tail check (closing query paren plus destination), keeping
the rule predicates in ``tenant_pin_rules.py`` small.

Stdlib only. Imported by ``tenant_pin_rules.py`` and ``tenant_pin_prefix.py``.
"""

from __future__ import annotations

import re

from tenant_pin_later_helpers import (
    _boolean_option_value_end,
    _enum_option_value_end,
    _is_boolean_option_token,
    _option_group_end,
    _prepare_types_end,
    _qualified_name_end,
    _word_in,
)
from tenant_pin_sqlscan import (
    _closing_paren,
    _matching_paren_end,
    _opaque_sql_end,
    _statement_opener,
    _strip_leading_statement_separators,
)
from tenant_pin_tail import _open_case_depth, _tail_fragment_status
from tenant_pin_tail_expr import (
    _is_punct,
    _is_word,
    _is_word_token,
    _matching_paren_index,
    _tail_tokens,
)

_QUERY_STARTER_WORDS = frozenset({"select", "with", "table"})
_COPY_QUERY_BODY_STARTERS = _QUERY_STARTER_WORDS | frozenset({"values"})
_MERGE_STARTER = frozenset({"merge"})
_COPY_QUERY_STARTERS = frozenset({"merge", "insert"})
_CREATE_MODIFIER_WORDS = frozenset({"global", "local"})
_CREATE_TABLE_MODIFIERS = frozenset({"temp", "temporary", "unlogged"})
_DECLARE_SENSITIVITY_WORDS = frozenset({"asensitive", "insensitive"})
_DECLARE_HOLD_WORDS = frozenset({"with", "without"})
_FIRST_WORD = re.compile(r"[A-Za-z_]\w*")
_COPY_FORMAT_VALUES = frozenset({"text", "csv", "binary"})
_COPY_BOOLEAN_OPTIONS = frozenset({"header", "freeze"})
_COPY_VALUE_OPTIONS = frozenset(
    {
        "delimiter", "null", "quote", "escape", "encoding", "default",
        "on_error", "log_verbosity", "force_quote", "force_not_null",
        "force_null",
    }
)
_COPY_OPTION_NAMES = (
    _COPY_BOOLEAN_OPTIONS | _COPY_VALUE_OPTIONS | frozenset({"format"})
)
_COPY_LEGACY_FLAGS = _COPY_BOOLEAN_OPTIONS | frozenset({"csv", "binary", "text"})
_COPY_LEGACY_WORDS = _COPY_LEGACY_FLAGS | _COPY_VALUE_OPTIONS | frozenset({"format"})


_MAX_CREATE_COLUMN_DEPTH = 64


def _query_starter_at(
    tokens: list[tuple[str, str]],
    index: int,
    extra_starters: frozenset[str] = frozenset(),
) -> bool:
    """True when a bounded query starter opens at ``index``."""
    if not _is_word_token(tokens, index):
        return False
    word = tokens[index][1]
    if word in _QUERY_STARTER_WORDS:
        return True
    if word == "values":
        return _is_punct(tokens, index + 1, "(")
    if word not in extra_starters:
        return False
    if word == "insert":
        return _is_word(tokens, index + 1, "into")
    return True


def _open_column_depth(depth: int) -> int:
    if depth >= _MAX_CREATE_COLUMN_DEPTH:
        return -1
    return depth + 1


def _column_depth_step(token: tuple[str, str], depth: int) -> int:
    if token == ("punct", "("):
        return _open_column_depth(depth)
    if token == ("punct", ")"):
        return depth - 1
    return depth


def _skip_paren_group(tokens: list[tuple[str, str]], index: int) -> int:
    """Skip a balanced group with bounded nesting depth (iterative)."""
    if not _is_punct(tokens, index, "("):
        return -1
    depth = 0
    for cursor in range(index, len(tokens)):
        depth = _column_depth_step(tokens[cursor], depth)
        if depth == -1:
            return -1
        if depth == 0:
            return cursor + 1
    return -1


def _skip_if_not_exists(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "if"):
        return index
    if not _is_word(tokens, index + 1, "not"):
        return -1
    if not _is_word(tokens, index + 2, "exists"):
        return -1
    return index + 3


def _skip_leading_groups(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index
    while _is_punct(tokens, cursor, "("):
        cursor += 1
    return cursor


def _query_start_after_keyword(
    tokens: list[tuple[str, str]],
    cursor: int,
    keyword: str,
    extra_starters: frozenset[str] = frozenset(),
) -> int:
    if not _is_word(tokens, cursor, keyword):
        return -1
    query_start = cursor + 1
    starter = _skip_leading_groups(tokens, query_start)
    if not _query_starter_at(tokens, starter, extra_starters):
        return -1
    return query_start


def _create_table_header_end(tokens: list[tuple[str, str]]) -> int:
    if not _is_word(tokens, 0, "create"):
        return -1
    cursor = 1
    if _word_in(tokens, cursor, _CREATE_MODIFIER_WORDS):
        cursor += 1
    if _word_in(tokens, cursor, _CREATE_TABLE_MODIFIERS):
        cursor += 1
    if not _is_word(tokens, cursor, "table"):
        return -1
    return _skip_if_not_exists(tokens, cursor + 1)


def _create_target_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    cursor = _qualified_name_end(tokens, cursor)
    if cursor == -1:
        return -1
    if not _is_punct(tokens, cursor, "("):
        return cursor
    return _skip_paren_group(tokens, cursor)


def _create_query_start(tokens: list[tuple[str, str]]) -> int:
    """Index of the query starter in ``CREATE [mods] TABLE ... AS query``."""
    cursor = _create_table_header_end(tokens)
    if cursor == -1:
        return -1
    cursor = _create_target_end(tokens, cursor)
    if cursor == -1:
        return -1
    return _query_start_after_keyword(tokens, cursor, "as")


def _copy_query_start(tokens: list[tuple[str, str]]) -> int:
    """Index of the query prefix in ``COPY (query)`` (optional grouping parens)."""
    if not _is_word(tokens, 0, "copy"):
        return -1
    if not _is_punct(tokens, 1, "("):
        return -1
    query_start = 2
    starter = _skip_leading_groups(tokens, query_start)
    if not _query_starter_at(tokens, starter, _COPY_QUERY_STARTERS):
        return -1
    return query_start


def _prepare_query_start(tokens: list[tuple[str, str]]) -> int:
    """Index of the query starter in ``PREPARE name (types?) AS query``."""
    if not _is_word(tokens, 0, "prepare"):
        return -1
    cursor = _qualified_name_end(tokens, 1)
    if cursor == -1:
        return -1
    cursor = _prepare_types_end(tokens, cursor)
    if cursor == -1:
        return -1
    return _query_start_after_keyword(
        tokens, cursor, "as", _MERGE_STARTER
    )


def _declare_no_scroll_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if not _is_word(tokens, cursor + 1, "scroll"):
        return -1
    return cursor + 2


def _declare_modifiers_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if _is_word(tokens, cursor, "binary"):
        cursor += 1
    if _word_in(tokens, cursor, _DECLARE_SENSITIVITY_WORDS):
        cursor += 1
    if _is_word(tokens, cursor, "no"):
        return _declare_no_scroll_end(tokens, cursor)
    if _is_word(tokens, cursor, "scroll"):
        return cursor + 1
    return cursor


def _declare_hold_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if not _word_in(tokens, cursor, _DECLARE_HOLD_WORDS):
        return cursor
    if not _is_word(tokens, cursor + 1, "hold"):
        return -1
    return cursor + 2


def _declare_cursor_end(tokens: list[tuple[str, str]], cursor: int) -> int:
    if not _is_word(tokens, cursor, "cursor"):
        return -1
    return _declare_hold_end(tokens, cursor + 1)


def _declare_query_start(tokens: list[tuple[str, str]]) -> int:
    """Index of the query starter in ``DECLARE name ... CURSOR ... FOR query``."""
    if not _is_word(tokens, 0, "declare"):
        return -1
    cursor = _qualified_name_end(tokens, 1)
    if cursor == -1:
        return -1
    cursor = _declare_modifiers_end(tokens, cursor)
    if cursor == -1:
        return -1
    cursor = _declare_cursor_end(tokens, cursor)
    if cursor == -1:
        return -1
    return _query_start_after_keyword(tokens, cursor, "for")


def _call_tail(text: str, call: re.Match[str]) -> str:
    """The statement text after the GUC-write call."""
    if call.group(0).lower().startswith("set "):
        return text[call.end():]
    opening = text.find("(", call.start())
    if opening == -1:
        return ""
    return text[_closing_paren(text, opening):]


def _call_tail_end(text: str, call: re.Match[str]) -> int:
    if call.group(0).lower().startswith("set "):
        return call.end()
    opening = text.find("(", call.start())
    if opening == -1:
        return len(text)
    return _closing_paren(text, opening)


def _statement_first_word(text: str) -> str:
    opener = _strip_leading_statement_separators(text)
    match = _FIRST_WORD.match(opener)
    if match is None:
        return ""
    return match.group(0).lower()


def _is_copy_statement(text: str) -> bool:
    return _statement_first_word(text) == "copy"


def _tokens_contain_select(text: str) -> bool:
    return any(token == ("word", "select") for token in _tail_tokens(text))


def _statement_select_head(text: str, call: re.Match[str]) -> bool:
    """True when the call sits in a SELECT list (including nested starters)."""
    if _statement_opener(text).lower().startswith("select"):
        return True
    first = _statement_first_word(text)
    if first not in ("create", "prepare", "declare"):
        return False
    return _tokens_contain_select(text[:call.start()])


def _copy_program_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    if tokens[index][0] != "string":
        return -1
    return index + 1


def _copy_destination_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token == ("word", "stdout"):
        return index + 1
    if token[0] == "string":
        return index + 1
    if token != ("word", "program"):
        return -1
    return _copy_program_end(tokens, index + 1)


def _copy_option_value_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token[0] in ("word", "number", "string", "quoted"):
        return index + 1
    if token == ("punct", "*"):
        return index + 1
    if token != ("punct", "("):
        return -1
    close = _matching_paren_index(tokens, index + 1)
    if close == -1:
        return -1
    return close + 1


def _copy_option_item_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token[0] != "word":
        return -1
    name = token[1]
    cursor = index + 1
    if name == "format":
        return _enum_option_value_end(tokens, cursor, _COPY_FORMAT_VALUES)
    if name in _COPY_BOOLEAN_OPTIONS:
        return _boolean_option_value_end(tokens, cursor)
    if name in _COPY_VALUE_OPTIONS:
        return _copy_option_value_end(tokens, cursor)
    return -1


def _copy_legacy_flag_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index + 1
    if cursor >= len(tokens):
        return cursor
    if not _is_boolean_option_token(tokens[cursor]):
        return cursor
    return cursor + 1


def _copy_legacy_item_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    token = tokens[index]
    if token[0] != "word":
        return -1
    name = token[1]
    if name in _COPY_LEGACY_FLAGS:
        return _copy_legacy_flag_end(tokens, index)
    if name == "format":
        return _enum_option_value_end(tokens, index + 1, _COPY_FORMAT_VALUES)
    if name not in _COPY_VALUE_OPTIONS:
        return -1
    return _copy_option_value_end(tokens, index + 1)


def _copy_legacy_options_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index
    while cursor < len(tokens):
        cursor = _copy_legacy_item_end(tokens, cursor)
        if cursor == -1:
            return -1
    return cursor


def _copy_with_options_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return -1
    if _is_punct(tokens, index, "("):
        return _option_group_end(tokens, index, _copy_option_item_end)
    return _copy_legacy_options_end(tokens, index)


def _copy_legacy_starts_at(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return False
    token = tokens[index]
    if token[0] != "word":
        return False
    return token[1] in _COPY_LEGACY_WORDS


def _copy_options_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if index >= len(tokens):
        return index
    if _is_word(tokens, index, "with"):
        return _copy_with_options_end(tokens, index + 1)
    if _is_punct(tokens, index, "("):
        return _option_group_end(tokens, index, _copy_option_item_end)
    if _copy_legacy_starts_at(tokens, index):
        return _copy_legacy_options_end(tokens, index)
    return index


def _copy_destination_tokens_ok(tokens: list[tuple[str, str]]) -> bool:
    """COPY query destination with optional bounded options."""
    if not tokens:
        return False
    if tokens[0] != ("word", "to"):
        return False
    cursor = _copy_destination_end(tokens, 1)
    if cursor == -1:
        return False
    cursor = _copy_options_end(tokens, cursor)
    return cursor == len(tokens)


def _copy_query_opening(text: str, call: re.Match[str]) -> int:
    statement_start = len(text) - len(_strip_leading_statement_separators(text))
    return text.find("(", statement_start, call.start())


def _copy_inside_tail_status(
    text: str,
    call: re.Match[str],
    close_end: int,
    call_end: int,
) -> bool | None:
    inside = text[call_end:close_end - 1].strip()
    if not inside:
        return True
    opening = _copy_query_opening(text, call)
    select_head = _tokens_contain_select(text[opening + 1:call.start()])
    return _tail_fragment_status(
        inside, select_head, _open_case_depth(text, call.start())
    )


def _depth_after_char(char: str, depth: int) -> int:
    if char == "(":
        return depth + 1
    if char != ")":
        return depth
    return max(0, depth - 1)


def _is_top_level_semicolon(char: str, depth: int) -> bool:
    if char != ";":
        return False
    return depth == 0


def _top_level_semicolon(text: str) -> int:
    index = 0
    depth = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end != index:
            index = opaque_end
            continue
        char = text[index]
        if _is_top_level_semicolon(char, depth):
            return index
        depth = _depth_after_char(char, depth)
        index += 1
    return -1


def _copy_post_tail_status(
    text: str, close_end: int, call: re.Match[str]
) -> bool | None:
    after = text[close_end:]
    semi = _top_level_semicolon(after)
    if semi == -1:
        destination_text = after
        later_text = ""
    else:
        destination_text = after[:semi]
        later_text = after[semi:]
    if not _copy_destination_tokens_ok(_tail_tokens(destination_text)):
        return False
    if not later_text:
        return True
    return _tail_fragment_status(
        later_text, False, _open_case_depth(text, call.start())
    )


_MAX_COPY_BODY_GROUPS = 16


def _unwrap_copy_body(
    tokens: list[tuple[str, str]]
) -> list[tuple[str, str]] | None:
    groups = 0
    while _is_punct(tokens, 0, "("):
        if groups >= _MAX_COPY_BODY_GROUPS:
            return None
        close = _matching_paren_index(tokens, 1)
        if close != len(tokens) - 1:
            return tokens
        tokens = tokens[1:close]
        groups += 1
    return tokens


def _copy_insert_body_status(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    if not _is_word(tokens, 0, "insert"):
        return None
    if not _is_word(tokens, 1, "into"):
        return False
    from tenant_pin_tail_clause import _later_source_statement_ok

    return _later_source_statement_ok(tokens, open_case)


def _copy_body_status(
    inner_text: str, call_offset: int
) -> bool | None:
    tokens = _unwrap_copy_body(_tail_tokens(inner_text))
    if tokens is None:
        return None
    if not tokens:
        return None
    open_case = _open_case_depth(inner_text, call_offset)
    if _is_word(tokens, 0, "merge"):
        from tenant_pin_later_merge import _merge_statement_ok

        return _merge_statement_ok(tokens, open_case)
    return _copy_insert_body_status(tokens, open_case)


def _copy_query_geometry(
    text: str, call: re.Match[str]
) -> tuple[int, int, int] | None:
    opening = _copy_query_opening(text, call)
    if opening == -1:
        return None
    close_end = _matching_paren_end(text, opening)
    if close_end == -1:
        return None
    call_end = _call_tail_end(text, call)
    if call_end == -1:
        return None
    if call_end > close_end:
        return None
    return opening, close_end, call_end


def _copy_body_lead_token(inner_text: str) -> tuple[str, str] | None:
    groups = 0
    for token in _tail_tokens(inner_text):
        if token != ("punct", "("):
            return token
        if groups >= _MAX_COPY_BODY_GROUPS:
            return None
        groups += 1
    return None


def _copy_fallthrough_allowed(inner_text: str) -> bool:
    lead = _copy_body_lead_token(inner_text)
    if lead is None:
        return False
    if lead[0] != "word":
        return False
    return lead[1] in _COPY_QUERY_BODY_STARTERS


def _copy_inside_fallback(
    text: str, call: re.Match[str], close_end: int, call_end: int
) -> bool | None:
    status = _copy_inside_tail_status(text, call, close_end, call_end)
    if status is not True:
        return status
    return _copy_post_tail_status(text, close_end, call)


def _copy_body_tail_status(
    text: str, call: re.Match[str], geometry: tuple[int, int, int]
) -> bool | None:
    opening, close_end, call_end = geometry
    inner_text = text[opening + 1:close_end - 1]
    try:
        body_status = _copy_body_status(
            inner_text, call.start() - opening - 1
        )
    except RecursionError:
        return None
    if body_status is False:
        return False
    if body_status is True:
        return _copy_post_tail_status(text, close_end, call)
    if not _copy_fallthrough_allowed(inner_text):
        return None
    return _copy_inside_fallback(text, call, close_end, call_end)


def _copy_statement_tail_status(
    text: str, call: re.Match[str]
) -> bool | None:
    """Validate a ``COPY (query) TO ...`` tail after the GUC-write call."""
    geometry = _copy_query_geometry(text, call)
    if geometry is None:
        return False
    return _copy_body_tail_status(text, call, geometry)
