#!/usr/bin/env python3
"""SQL clause/remainder validation for tenant-pin GUC-tail parsing."""

from __future__ import annotations

from tenant_pin_tail_expr import (  # noqa: F401
    _CASE_CONT_WORDS,
    _CLAUSE_TAIL_WORDS,
    _EXPRESSION_HEAD_WORDS,
    _PUNCT_TAIL_STARTS,
    _RESERVED_WORDS,
    _is_ident_token,
    _is_punct,
    _is_word,
    _is_word_token,
    _matching_paren_index,
    _parse_expr_list,
    _parse_paren_group,
    _parse_tail_expression,
    _parse_with_lead,
    _skip_alias_columns,
    _skip_qualified_words,
)

from tenant_pin_later_helpers import _alias_ident_ok, _returning_end
from tenant_pin_later_statement import _later_non_select_ok

from tenant_pin_tail_window import (
    _parse_order_items,
    _parse_window_body,
)
from tenant_pin_setop import (
    _fetch_clause_end,
    _limit_expression_end,
    _offset_clause_end,
    setop_tail_expression_ok,
)

_MAX_TAIL_DEPTH = 32
_JOIN_MODIFIERS = frozenset(
    {"join", "inner", "left", "right", "full", "cross", "natural", "outer"}
)

def _tail_expression_start(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> bool:
    kind, text = tokens[index]
    if kind == "punct":
        return text in _PUNCT_TAIL_STARTS
    if kind != "word":
        return False
    if text in _EXPRESSION_HEAD_WORDS:
        return True
    return open_case > 0 and text in _CASE_CONT_WORDS

_ALIAS_AS = 1
_ALIAS_BARE = 2
_ALLOW_EXPR = 4

def _continue_parsed(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    parsed: int,
    depth: int,
    mode: int,
) -> bool:
    if parsed == -1:
        return False
    return _tail_remainder_after(run, parsed, depth, mode)

def _parse_expression_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    parsed = _parse_tail_expression(tokens, index, open_case)
    return _continue_parsed(run, parsed, depth, _ALIAS_AS)

def _parse_comma_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    parsed = _parse_expr_list(tokens, index + 1, open_case)
    return _continue_parsed(run, parsed, depth, _ALIAS_AS | _ALIAS_BARE)

def _parse_alias_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, _open_case, select_head, _bounded = run
    cursor = index
    if _is_word(tokens, cursor, "as"):
        cursor += 1
    elif not select_head:
        return False
    if not _is_ident_token(tokens, cursor):
        return False
    if tokens[cursor][0] == "word" and tokens[cursor][1] in _RESERVED_WORDS:
        return False
    return _tail_remainder_after(run, cursor + 1, depth, 0)

def _is_alias_start(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    mode: int,
) -> bool:
    tokens, _open_case, select_head, _bounded = run
    if not _is_word_token(tokens, index):
        return False
    word = tokens[index][1]
    if word == "as":
        return bool(mode & _ALIAS_AS)
    return bool(mode & _ALIAS_BARE) and select_head and word not in _RESERVED_WORDS

def _skip_closing_parens(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index
    while _is_punct(tokens, cursor, ")"):
        cursor += 1
    return cursor

def _is_clause_start(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word_token(tokens, index):
        return False
    return tokens[index][1] in _CLAUSE_TAIL_WORDS

def _after_closing_parens(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    cursor = _skip_closing_parens(run[0], index)
    return _after_closing_token(run, cursor, depth + cursor - index, mode)

def _after_closing_token(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    cursor: int,
    depth: int,
    mode: int,
) -> bool:
    tokens = run[0]
    if cursor >= len(tokens):
        return True
    if _is_word(tokens, cursor, "select"):
        return _parse_select_tail(run, cursor + 1, depth)
    if _is_punct(tokens, cursor, ";"):
        return _after_semicolon(run, cursor + 1)
    if _is_clause_start(tokens, cursor):
        return _parse_clause_tail(run, cursor, depth, 0)
    return _after_closing_expression(run, cursor, depth, mode)

def _after_closing_expression(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    cursor: int,
    depth: int,
    mode: int,
) -> bool:
    tokens = run[0]
    if _is_alias_start(run, cursor, mode):
        return _parse_alias_tail(run, cursor, depth)
    if _is_punct(tokens, cursor, ","):
        return _parse_comma_tail(run, cursor, depth)
    return _expression_tail_allowed(run, cursor, depth, mode)

def _parse_select_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    cursor = _skip_select_modifiers(tokens, index, open_case)
    if cursor == -1:
        return False
    cursor = _parse_select_list(tokens, cursor, open_case)
    if cursor == -1:
        return False
    return _tail_remainder_after(
        run, cursor, depth, _ALIAS_AS | _ALIAS_BARE
    )

def _skip_select_modifiers(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_word(tokens, index, "all"):
        return index + 1
    if not _is_word(tokens, index, "distinct"):
        return index
    cursor = index + 1
    if not _is_word(tokens, cursor, "on"):
        return cursor
    cursor += 1
    if not _is_punct(tokens, cursor, "("):
        return -1
    return _parse_paren_group(tokens, cursor + 1, open_case)

def _parse_select_list(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_punct(tokens, index, "*"):
        return index + 1
    return _parse_expr_list(tokens, index, open_case)

def _is_bare_table_alias(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return False
    return _alias_ident_ok(tokens[index])

def _parse_table_factor(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _skip_only_keyword(tokens, index)
    cursor = _parse_table_source(tokens, cursor, open_case)
    if cursor == -1:
        return -1
    return _parse_table_alias(tokens, cursor)

def _skip_only_keyword(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_word(tokens, index, "only"):
        return index + 1
    return index

def _parse_table_group_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return -1
    cursor = _parse_table_factor(tokens, index + 1, open_case)
    if cursor == -1:
        return -1
    while _is_join_modifier(tokens, cursor):
        cursor = _parse_join_tail(tokens, cursor, open_case)
        if cursor == -1:
            return -1
    if not _is_punct(tokens, cursor, ")"):
        return -1
    return cursor + 1


def _parse_table_source(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_punct(tokens, index, "("):
        group_end = _parse_table_group_end(tokens, index, open_case)
        if group_end != -1:
            return group_end
        return _parse_paren_group(tokens, index + 1, open_case)
    if not _is_ident_token(tokens, index):
        return -1
    cursor = _skip_qualified_words(tokens, index + 1)
    if cursor == -1:
        return -1
    if _is_punct(tokens, cursor, "("):
        return _parse_paren_group(tokens, cursor + 1, open_case)
    return cursor

def _parse_table_alias(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_word(tokens, index, "as"):
        if index + 1 >= len(tokens):
            return -1
        if not _alias_ident_ok(tokens[index + 1]):
            return -1
        return _skip_alias_columns(tokens, index + 2)
    if _is_bare_table_alias(tokens, index):
        return _skip_alias_columns(tokens, index + 1)
    return index

def _is_join_modifier(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word_token(tokens, index):
        return False
    return tokens[index][1] in _JOIN_MODIFIERS

def _after_from_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    cursor = index
    while cursor < len(tokens):
        if _is_punct(tokens, cursor, ","):
            cursor = _parse_table_factor(tokens, cursor + 1, open_case)
        elif _is_join_modifier(tokens, cursor):
            cursor = _parse_join_tail(tokens, cursor, open_case)
        else:
            return _tail_remainder_after(run, cursor, depth, 0)
        if cursor == -1:
            return False
    return True

def _parse_join_tail(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = index
    while _is_join_modifier(tokens, cursor):
        cursor += 1
    cursor = _parse_table_factor(tokens, cursor, open_case)
    if cursor == -1:
        return -1
    return _parse_join_condition(tokens, cursor, open_case)

def _parse_join_condition(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_word(tokens, index, "on"):
        return _parse_expr_list(tokens, index + 1, open_case)
    if _is_word(tokens, index, "using"):
        if not _is_punct(tokens, index + 1, "("):
            return -1
        return _parse_paren_group(tokens, index + 2, open_case)
    return index

def _parse_for_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, _open_case, _select_head, _bounded = run
    cursor = index + 1
    if not _is_for_mode(tokens, cursor):
        return False
    cursor = _parse_for_modifiers(tokens, cursor + 1)
    if cursor == -1:
        return False
    return _tail_remainder_after(run, cursor, depth, 0)

def _is_for_mode(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "update"):
        return True
    return _is_word(tokens, index, "share")

def _parse_for_modifiers(tokens: list[tuple[str, str]], index: int) -> int:
    cursor = index
    while cursor < len(tokens):
        parsed = _parse_for_modifier(tokens, cursor)
        if parsed is None:
            return cursor
        if parsed == -1:
            return -1
        cursor = parsed
    return cursor

def _parse_for_modifier(
    tokens: list[tuple[str, str]], index: int
) -> int | None:
    if _is_word(tokens, index, "of"):
        return _parse_ident_list(tokens, index + 1)
    if _is_word(tokens, index, "nowait"):
        return index + 1
    if _is_word(tokens, index, "skip"):
        return _parse_skip_locked(tokens, index + 1)
    return None

def _parse_skip_locked(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "locked"):
        return -1
    return index + 1

def _parse_ident_list(tokens: list[tuple[str, str]], index: int) -> int:
    cursor = index
    while True:
        if not _is_ident_token(tokens, cursor):
            return -1
        cursor += 1
        if not _is_punct(tokens, cursor, ","):
            return cursor
        cursor += 1

def _parse_window_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    cursor = index + 1
    while cursor < len(tokens):
        if not _is_ident_token(tokens, cursor):
            return False
        cursor += 1
        if not _is_word(tokens, cursor, "as"):
            return False
        if not _is_punct(tokens, cursor + 1, "("):
            return False
        cursor = _parse_window_body(tokens, cursor + 2, open_case)
        if cursor == -1:
            return False
        if not _is_punct(tokens, cursor, ","):
            return _tail_remainder_after(run, cursor, depth, 0)
        cursor += 1

_SIMPLE_CLAUSES = {
    "from": (_parse_table_factor, 1),
    "where": (_parse_expr_list, 1),
    "having": (_parse_expr_list, 1),
    "returning": (_returning_end, 1),
    "order": (_parse_order_items, 2),
    "limit": (_limit_expression_end, 1),
}

def _parse_simple_clause(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    word = tokens[index][1]
    parser, offset = _SIMPLE_CLAUSES[word]
    if offset == 2 and not _is_word(tokens, index + 1, "by"):
        return False
    parsed = parser(tokens, index + offset, open_case)
    if parsed == -1:
        return False
    if word == "from":
        return _after_from_tail(run, parsed, depth)
    return _tail_remainder_after(run, parsed, depth, 0)

def _clause_group(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    if not _is_word(tokens, index + 1, "by"):
        return False
    if _is_grouping_sets(tokens, index + 2):
        parsed = _parse_grouping_sets(tokens, index + 4, open_case)
    else:
        parsed = _parse_expr_list(tokens, index + 2, open_case)
    return _continue_parsed(run, parsed, depth, 0)

def _is_grouping_sets(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word(tokens, index, "grouping"):
        return False
    return _is_word(tokens, index + 1, "sets")

def _parse_grouping_sets(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return -1
    close = _matching_paren_index(tokens, index + 1)
    if close == -1:
        return -1
    inner = tokens[index + 1:close]
    parsed = _parse_expr_list(inner, 0, open_case)
    return close + 1 if parsed == len(inner) else -1

def _is_setop_modifier(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "all"):
        return True
    return _is_word(tokens, index, "distinct")


def _clause_setop(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    _mode: int,
) -> bool | None:
    tokens, open_case, _select_head, bounded = run
    if bounded:
        return setop_tail_expression_ok(tokens, index, open_case, depth)
    cursor = index + 1
    if _is_setop_modifier(tokens, cursor):
        cursor += 1
    if not _is_word(tokens, cursor, "select"):
        return False
    return _parse_select_tail(run, cursor + 1, depth)

_SPECIAL_CLAUSES = frozenset({"union", "except", "intersect", "for", "window"})

def _later_select_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    return _parse_select_tail((tokens, open_case, True, False), 1, 0)


_LATER_SOURCE_WORDS = frozenset(
    {"insert", "update", "delete", "merge", "values", "table"}
)


def _later_source_statement_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    if not tokens:
        return False
    if not _is_word_token(tokens, 0):
        return False
    word = tokens[0][1]
    if word == "select":
        return _later_select_ok(tokens, open_case)
    if word == "with":
        return _later_with_ok(tokens, open_case)
    if word not in _LATER_SOURCE_WORDS:
        return False
    return _later_non_select_ok(
        tokens, open_case, _later_source_statement_ok, _later_tail_ok
    )


def _later_with_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    cursor = _parse_with_lead(tokens, open_case)
    if cursor == -1:
        return False
    return _later_source_statement_ok(tokens[cursor:], open_case)


def _later_tail_ok(
    tokens: list[tuple[str, str]], open_case: int, index: int
) -> bool | None:
    run = (tokens, open_case, False, False)
    if _is_word(tokens, index, "using"):
        parsed = _parse_table_factor(tokens, index + 1, open_case)
        if parsed == -1:
            return False
        return _after_from_tail(run, parsed, 0)
    return _tail_remainder_after(run, index, 0, 0)


def _later_statement_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    if not tokens:
        return False
    if not _is_word_token(tokens, 0):
        return False
    word = tokens[0][1]
    if word == "select":
        return _later_select_ok(tokens, open_case)
    if word == "with":
        return _later_with_ok(tokens, open_case)
    return _later_non_select_ok(
        tokens, open_case, _later_source_statement_ok, _later_tail_ok
    )


def _after_semicolon(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
) -> bool | None:
    tokens, open_case, _select_head, _bounded = run
    while index < len(tokens):
        while _is_punct(tokens, index, ";"):
            index += 1
        if index >= len(tokens):
            return True
        end = index
        while end < len(tokens) and not _is_punct(tokens, end, ";"):
            end += 1
        status = _later_statement_ok(tokens[index:end], open_case)
        if status is None:
            return None
        if not status:
            return False
        index = end
    return True

def _parse_clause_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    word = run[0][index][1]
    if word in _SIMPLE_CLAUSES:
        return _parse_simple_clause(run, index, depth)
    if word == "group":
        return _clause_group(run, index, depth)
    if word in ("union", "except", "intersect"):
        return _clause_setop(run, index, depth, mode)
    if word == "for":
        return _parse_for_tail(run, index, depth)
    if word == "window":
        return _parse_window_tail(run, index, depth)
    if word == "fetch":
        return _parse_fetch_tail(run, index, depth)
    if word == "offset":
        return _parse_offset_tail(run, index, depth)
    return False


def _parse_fetch_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    parsed = _fetch_clause_end(tokens, index, open_case)
    if parsed == -1:
        return False
    return _tail_remainder_after(run, parsed, depth, 0)


def _parse_offset_tail(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
) -> bool:
    tokens, open_case, _select_head, _bounded = run
    parsed = _offset_clause_end(tokens, index, open_case)
    if parsed == -1:
        return False
    return _tail_remainder_after(run, parsed, depth, 0)

def _punct_tail_remainder(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    text = run[0][index][1]
    if text == ";":
        return _after_semicolon(run, index + 1)
    if text == ")":
        return _after_closing_parens(run, index, depth, mode)
    if text == ",":
        return _parse_comma_tail(run, index, depth)
    return _expression_tail_allowed(run, index, depth, mode)

def _word_tail_remainder(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    text = run[0][index][1]
    if text in _CLAUSE_TAIL_WORDS:
        return _parse_clause_tail(run, index, depth, mode)
    if _is_alias_start(run, index, mode):
        return _parse_alias_tail(run, index, depth)
    return _expression_tail_allowed(run, index, depth, mode)

def _expression_tail_allowed(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    if not (mode & _ALLOW_EXPR):
        return False
    tokens, open_case, _select_head, _bounded = run
    if not _tail_expression_start(tokens, index, open_case):
        return False
    return _parse_expression_tail(run, index, depth)

def _tail_remainder_after(
    run: tuple[list[tuple[str, str]], int, bool, bool],
    index: int,
    depth: int,
    mode: int,
) -> bool:
    tokens, _open_case, _select_head, _bounded = run
    if index >= len(tokens):
        return True
    if depth > _MAX_TAIL_DEPTH:
        return False
    kind = tokens[index][0]
    if kind == "punct":
        return _punct_tail_remainder(run, index, depth, mode)
    return _word_tail_remainder(run, index, depth, mode)
