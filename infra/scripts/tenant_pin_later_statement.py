#!/usr/bin/env python3
"""Validators for data-modifying statements after a semicolon."""

from __future__ import annotations

from typing import Callable

from tenant_pin_tail_expr import (
    _is_ident_token,
    _is_punct,
    _is_word,
    _is_word_token,
    _matching_paren_index,
    _parse_expr_from_operand,
    _parse_paren_group,
)
from tenant_pin_later_commands import (
    COMMAND_CONTEXT_HANDLERS,
    COMMAND_PLAIN_HANDLERS,
)
from tenant_pin_later_helpers import (
    _assignments_end,
    _explain_options_end,
    _prepare_types_end,
    _qualified_name_end,
    _relation_target_end,
    _returning_end,
    _word_in,
)
from tenant_pin_later_merge import _merge_statement_ok
from tenant_pin_setop import (
    QUERY_TERM_STARTERS,
    _contains_setop,
    query_expression_ok,
)

StatementParser = Callable[[list[tuple[str, str]], int], bool | None]
TailParser = Callable[[list[tuple[str, str]], int, int], bool]

_EXPLAIN_OPTIONS = frozenset({"analyze", "analyse", "verbose"})
_PAREN_QUERY_STARTS = QUERY_TERM_STARTERS
_EXPLAIN_NESTED_STARTERS = _PAREN_QUERY_STARTS | {
    "insert", "update", "delete", "merge",
}


def _values_row_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return -1
    return _parse_paren_group(tokens, index + 1, open_case)


def _values_end(tokens: list[tuple[str, str]], open_case: int) -> int:
    cursor = _values_row_end(tokens, 1, open_case)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _values_row_end(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
    return cursor


def _values_ok(tokens: list[tuple[str, str]], open_case: int) -> bool:
    return _values_end(tokens, open_case) == len(tokens)


def _copy_destination_ok(
    tokens: list[tuple[str, str]], cursor: int, is_from: bool
) -> bool:
    if cursor >= len(tokens):
        return False
    stream = "stdin" if is_from else "stdout"
    if _is_word(tokens, cursor, stream):
        return cursor + 1 == len(tokens)
    if _is_word(tokens, cursor, "program"):
        return (
            cursor + 2 == len(tokens) and tokens[cursor + 1][0] == "string"
        )
    return tokens[cursor][0] == "string" and cursor + 1 == len(tokens)


def _copy_target_end(
    tokens: list[tuple[str, str]], open_case: int
) -> int:
    if _is_punct(tokens, 1, "("):
        return _parse_paren_group(tokens, 2, open_case)
    cursor = _relation_target_end(tokens, 1, allow_alias=False)
    if cursor == -1:
        return -1
    if _is_punct(tokens, cursor, "("):
        return _parse_paren_group(tokens, cursor + 1, open_case)
    return cursor


def _copy_ok(tokens: list[tuple[str, str]], open_case: int) -> bool:
    cursor = _copy_target_end(tokens, open_case)
    if cursor == -1:
        return False
    if _is_word(tokens, cursor, "from"):
        return _copy_destination_ok(tokens, cursor + 1, True)
    if _is_word(tokens, cursor, "to"):
        return _copy_destination_ok(tokens, cursor + 1, False)
    return False


def _conflict_target_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    if _is_punct(tokens, cursor, "("):
        return _parse_paren_group(tokens, cursor + 1, open_case)
    if not _is_word(tokens, cursor, "on"):
        return cursor
    if not _is_word(tokens, cursor + 1, "constraint"):
        return cursor
    if not _is_ident_token(tokens, cursor + 2):
        return -1
    return cursor + 3


def _conflict_target_where_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    if not _is_word(tokens, cursor, "where"):
        return cursor
    return _parse_expr_from_operand(tokens, cursor + 1, open_case)


def _conflict_update_where_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "where"):
        return cursor
    return _parse_expr_from_operand(tokens, cursor + 1, open_case)


def _conflict_action_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    if not _is_word(tokens, cursor, "do"):
        return -1
    cursor += 1
    if _is_word(tokens, cursor, "nothing"):
        return cursor + 1
    if not _is_word(tokens, cursor, "update"):
        return -1
    cursor += 1
    if not _is_word(tokens, cursor, "set"):
        return -1
    cursor = _assignments_end(tokens, cursor + 1, open_case)
    return _conflict_update_where_end(tokens, cursor, open_case)


def _on_conflict_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    if not _is_word(tokens, cursor + 1, "conflict"):
        return -1
    cursor = _conflict_target_end(tokens, cursor + 2, open_case)
    if cursor == -1:
        return -1
    cursor = _conflict_target_where_end(tokens, cursor, open_case)
    if cursor == -1:
        return -1
    return _conflict_action_end(tokens, cursor, open_case)


def _insert_conflict_chain_end(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> int:
    while _is_word(tokens, cursor, "on"):
        cursor = _on_conflict_end(tokens, cursor, open_case)
        if cursor == -1:
            return -1
    return cursor


def _insert_tail_ok(
    tokens: list[tuple[str, str]], cursor: int, open_case: int
) -> bool:
    cursor = _insert_conflict_chain_end(tokens, cursor, open_case)
    if cursor == -1:
        return False
    if not _is_word(tokens, cursor, "returning"):
        return cursor == len(tokens)
    return _returning_end(tokens, cursor + 1, open_case) == len(tokens)


def _insert_default_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool:
    if not _is_word(tokens, 1, "values"):
        return False
    return _insert_tail_ok(tokens, 2, open_case)


def _insert_values_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool:
    cursor = _values_end(tokens, open_case)
    if cursor == -1:
        return False
    return _insert_tail_ok(tokens, cursor, open_case)


def _source_split_at(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "returning"):
        return True
    return _is_word(tokens, index, "on") and _is_word(tokens, index + 1, "conflict")


def _paren_delta_token(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_punct(tokens, index, "("):
        return 1
    if _is_punct(tokens, index, ")"):
        return -1
    return 0


def _top_level_source_split(tokens: list[tuple[str, str]]) -> int:
    depth = 0
    for index in range(len(tokens)):
        if depth == 0 and _source_split_at(tokens, index):
            return index
        depth = max(0, depth + _paren_delta_token(tokens, index))
    return -1


def _paren_query_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool:
    if not _is_punct(tokens, 0, "("):
        return False
    close = _matching_paren_index(tokens, 1)
    if close != len(tokens) - 1:
        return False
    from tenant_pin_tail_clause import _later_source_statement_ok

    return _later_source_statement_ok(tokens[1:close], open_case)


def _insert_query_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    split = _top_level_source_split(tokens)
    source = tokens if split == -1 else tokens[:split]
    if _paren_query_ok(source, open_case):
        source_ok = True
    else:
        source_ok = parse_statement(source, open_case)
    if not source_ok:
        return False
    if split == -1:
        return True
    return _insert_tail_ok(tokens[split:], 0, open_case)


def _insert_source_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    if not tokens:
        return False
    if _is_word(tokens, 0, "default"):
        return _insert_default_ok(tokens, open_case)
    if _is_word(tokens, 0, "values"):
        return _insert_values_ok(tokens, open_case)
    return _insert_query_ok(tokens, open_case, parse_statement)


def _insert_target_and_columns_end(
    tokens: list[tuple[str, str]], open_case: int
) -> int:
    cursor = _relation_target_end(tokens, 2, allow_alias=True)
    if cursor == -1:
        return -1
    if not _is_punct(tokens, cursor, "("):
        return cursor
    if _word_in(tokens, cursor + 1, _PAREN_QUERY_STARTS):
        return cursor
    return _parse_paren_group(tokens, cursor + 1, open_case)


def _insert_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    if not _is_word(tokens, 1, "into"):
        return False
    cursor = _insert_target_and_columns_end(tokens, open_case)
    if cursor == -1:
        return False
    return _insert_source_ok(tokens[cursor:], open_case, parse_statement)


def _update_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_tail: TailParser,
) -> bool:
    cursor = _relation_target_end(tokens, 1, allow_alias=True)
    if cursor == -1:
        return False
    if not _is_word(tokens, cursor, "set"):
        return False
    cursor = _assignments_end(tokens, cursor + 1, open_case)
    if cursor == -1:
        return False
    return parse_tail(tokens, open_case, cursor)


def _delete_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_tail: TailParser,
) -> bool:
    if not _is_word(tokens, 1, "from"):
        return False
    cursor = _relation_target_end(tokens, 2, allow_alias=True)
    if cursor == -1:
        return False
    return parse_tail(tokens, open_case, cursor)


def _explain_nested_statement_at(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return False
    if tokens[index][0] != "word":
        return False
    return tokens[index][1] in _EXPLAIN_NESTED_STARTERS


def _skip_explain_option_group(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if not _is_punct(tokens, cursor, "("):
        return cursor
    if _explain_nested_statement_at(tokens, cursor + 1):
        return cursor
    return _explain_options_end(tokens, cursor)


def _explain_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    cursor = 1
    while _word_in(tokens, cursor, _EXPLAIN_OPTIONS):
        cursor += 1
    cursor = _skip_explain_option_group(tokens, cursor)
    if cursor == -1:
        return False
    if cursor >= len(tokens):
        return False
    return _grouped_query_ok(tokens[cursor:], open_case, parse_statement)


def _prepare_query_status(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool | None:
    status = _grouped_query_ok(
        tokens, open_case, parse_statement, _PAREN_QUERY_STARTS
    )
    if status is not False:
        return status
    if _contains_setop(tokens):
        return False
    return _grouped_query_ok(tokens, open_case, parse_statement)


def _prepare_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    if _is_word(tokens, 1, "transaction"):
        return len(tokens) == 3 and tokens[2][0] == "string"
    cursor = _qualified_name_end(tokens, 1)
    if cursor == -1:
        return False
    cursor = _prepare_types_end(tokens, cursor)
    if cursor == -1:
        return False
    if not _is_word(tokens, cursor, "as"):
        return False
    return _prepare_query_status(tokens[cursor + 1:], open_case, parse_statement)


def _grouped_query_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
    allowed_starters: frozenset[str] | None = None,
) -> bool | None:
    return query_expression_ok(
        tokens, open_case, parse_statement, allowed_starters
    )


def _create_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    from tenant_pin_guc_statements import _create_query_start

    start = _create_query_start(tokens)
    if start == -1:
        return False
    return _grouped_query_ok(
        tokens[start:], open_case, parse_statement, _PAREN_QUERY_STARTS
    )


def _declare_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
) -> bool:
    from tenant_pin_guc_statements import _declare_query_start

    start = _declare_query_start(tokens)
    if start == -1:
        return False
    return _grouped_query_ok(
        tokens[start:], open_case, parse_statement, _PAREN_QUERY_STARTS
    )


def _later_non_select_ok(
    tokens: list[tuple[str, str]],
    open_case: int,
    parse_statement: StatementParser,
    parse_tail: TailParser,
) -> bool:
    if not tokens:
        return False
    if not _is_word_token(tokens, 0):
        return False
    word = tokens[0][1]
    handler = _PLAIN_LATER_HANDLERS.get(word)
    if handler is not None:
        return handler(tokens)
    handler = _CONTEXT_LATER_HANDLERS.get(word)
    if handler is not None:
        return handler(tokens, open_case)
    handler = _STATEMENT_LATER_HANDLERS.get(word)
    if handler is not None:
        return handler(tokens, open_case, parse_statement)
    handler = _TAIL_LATER_HANDLERS.get(word)
    if handler is None:
        return False
    return handler(tokens, open_case, parse_tail)


_PLAIN_LATER_HANDLERS = dict(COMMAND_PLAIN_HANDLERS)
_CONTEXT_LATER_HANDLERS = {
    **COMMAND_CONTEXT_HANDLERS,
    "values": _values_ok,
    "copy": _copy_ok,
    "merge": _merge_statement_ok,
}
_STATEMENT_LATER_HANDLERS = {
    "insert": _insert_ok,
    "prepare": _prepare_ok,
    "explain": _explain_ok,
    "create": _create_ok,
    "declare": _declare_ok,
}
_TAIL_LATER_HANDLERS = {
    "update": _update_ok,
    "delete": _delete_ok,
}
