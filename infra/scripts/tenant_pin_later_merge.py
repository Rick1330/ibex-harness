#!/usr/bin/env python3
"""Bounded PostgreSQL ``MERGE`` statement grammar for tenant-pin detection.

Recognises a target relation (with optional ``ONLY``/``*``/alias), a
``USING`` source (relation or parenthesized query), an ``ON`` condition, and
one or more ``WHEN [NOT] MATCHED [BY TARGET|SOURCE] [AND condition] THEN``
clauses whose action is ``UPDATE SET``, ``INSERT``, ``DELETE``, or
``DO NOTHING``. Expressions reuse the bounded tail expression parser.

Stdlib only. Imported by ``tenant_pin_later_statement.py`` and
``tenant_pin_rules.py`` (with a lazy ``tenant_pin_tail_clause`` import for
trailing statements).
"""

from __future__ import annotations

from tenant_pin_tail_expr import (
    _is_punct,
    _is_word,
    _is_word_token,
    _parse_expr_from_operand,
    _parse_paren_group,
    _parse_with_lead,
    _skip_alias_columns,
    _tail_tokens,
)
from tenant_pin_later_helpers import (
    _alias_end,
    _assignments_end,
    _explain_options_end,
    _prepare_types_end,
    _qualified_name_end,
    _relation_target_end,
    _returning_end,
    _word_in,
)

_MERGE_BY_WORDS = frozenset({"target", "source"})
_EXPLAIN_LEGACY_OPTIONS = frozenset({"analyze", "analyse", "verbose"})


def _query_source_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_paren_group(tokens, index + 1, open_case)
    if cursor == -1:
        return -1
    return _alias_end(tokens, cursor)


def _source_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_punct(tokens, index, "("):
        cursor = _query_source_end(tokens, index, open_case)
    else:
        cursor = _relation_target_end(tokens, index, allow_alias=True)
    if cursor == -1:
        return -1
    return _skip_alias_columns(tokens, cursor)


def _using_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "using"):
        return -1
    return _source_end(tokens, index + 1, open_case)


def _on_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "on"):
        return -1
    cursor = _parse_expr_from_operand(tokens, index + 1, open_case)
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "when"):
        return -1
    return cursor


def _do_nothing_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "do"):
        return -1
    if not _is_word(tokens, index + 1, "nothing"):
        return -1
    return index + 2


def _update_action_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "set"):
        return -1
    return _assignments_end(tokens, index + 1, open_case)


def _insert_columns_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return index
    return _parse_paren_group(tokens, index + 1, open_case)


def _row_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return -1
    return _parse_paren_group(tokens, index + 1, open_case)


def _insert_rows_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _row_end(tokens, index, open_case)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _row_end(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
    return cursor


def _insert_default_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "default"):
        return -1
    if not _is_word(tokens, index + 1, "values"):
        return -1
    return index + 2


def _insert_values_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "values"):
        return -1
    return _insert_rows_end(tokens, index + 1, open_case)


def _insert_action_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _insert_columns_end(tokens, index, open_case)
    if cursor == -1:
        return -1
    default_end = _insert_default_end(tokens, cursor)
    if default_end != -1:
        return default_end
    return _insert_values_end(tokens, cursor, open_case)


def _action_where_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "where"):
        return index
    return _parse_expr_from_operand(tokens, index + 1, open_case)


def _update_merge_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "update"):
        return -1
    cursor = _update_action_end(tokens, index + 1, open_case)
    if cursor == -1:
        return -1
    return _action_where_end(tokens, cursor, open_case)


def _merge_insert_action_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "insert"):
        return -1
    return _insert_action_end(tokens, index + 1, open_case)


def _delete_action_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "delete"):
        return -1
    return _action_where_end(tokens, index + 1, open_case)


def _when_action_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word_token(tokens, index):
        return -1
    word = tokens[index][1]
    if word == "do":
        return _do_nothing_end(tokens, index)
    if word == "delete":
        return _delete_action_end(tokens, index, open_case)
    if word == "update":
        return _update_merge_end(tokens, index, open_case)
    if word == "insert":
        return _merge_insert_action_end(tokens, index, open_case)
    return -1


def _when_by_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "by"):
        return index
    if not _word_in(tokens, index + 1, _MERGE_BY_WORDS):
        return -1
    return index + 2


def _when_match_end(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_word(tokens, index, "matched"):
        return _when_by_end(tokens, index + 1)
    if not _is_word(tokens, index, "not"):
        return -1
    if not _is_word(tokens, index + 1, "matched"):
        return -1
    return _when_by_end(tokens, index + 2)


def _when_condition_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "and"):
        return index
    return _parse_expr_from_operand(tokens, index + 1, open_case)


def _when_clause_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "when"):
        return -1
    cursor = _when_match_end(tokens, index + 1)
    if cursor == -1:
        return -1
    cursor = _when_condition_end(tokens, cursor, open_case)
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "then"):
        return -1
    return _when_action_end(tokens, cursor + 1, open_case)


def _when_clauses_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "when"):
        return -1
    cursor = index
    while _is_word(tokens, cursor, "when"):
        cursor = _when_clause_end(tokens, cursor, open_case)
        if cursor == -1:
            return -1
    return cursor


def _merge_returning_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word(tokens, index, "returning"):
        return index
    return _returning_end(tokens, index + 1, open_case)


def _merge_statement_ok(
    tokens: list[tuple[str, str]], open_case: int
) -> bool:
    if not _is_word(tokens, 0, "merge"):
        return False
    if not _is_word(tokens, 1, "into"):
        return False
    cursor = _relation_target_end(tokens, 2, allow_alias=True)
    if cursor == -1:
        return False
    cursor = _using_end(tokens, cursor, open_case)
    if cursor == -1:
        return False
    cursor = _on_end(tokens, cursor, open_case)
    if cursor == -1:
        return False
    cursor = _when_clauses_end(tokens, cursor, open_case)
    if cursor == -1:
        return False
    cursor = _merge_returning_end(tokens, cursor, open_case)
    if cursor == -1:
        return False
    return cursor == len(tokens)


def _explain_merge_prefix_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index + 1
    while _word_in(tokens, cursor, _EXPLAIN_LEGACY_OPTIONS):
        cursor += 1
    if not _is_punct(tokens, cursor, "("):
        return cursor
    return _explain_options_end(tokens, cursor)


def _prepare_merge_prefix_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = _qualified_name_end(tokens, index + 1)
    if cursor == -1:
        return -1
    cursor = _prepare_types_end(tokens, cursor)
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "as"):
        return -1
    return cursor + 1


def _statement_head_index(
    tokens: list[tuple[str, str]], open_case: int
) -> int:
    if not tokens:
        return -1
    if not _is_word_token(tokens, 0):
        return -1
    word = tokens[0][1]
    if word == "with":
        return _parse_with_lead(tokens, open_case)
    if word == "explain":
        return _explain_merge_prefix_end(tokens, 0)
    if word == "prepare":
        return _prepare_merge_prefix_end(tokens, 0)
    return 0


def _with_parse_failure_status(tokens: list[tuple[str, str]]) -> bool | None:
    if _is_word(tokens, 0, "with"):
        return False
    return None


def _first_segment_status(
    tokens: list[tuple[str, str]], open_case: int
) -> bool | None:
    head = _statement_head_index(tokens, open_case)
    if head == -1:
        return _with_parse_failure_status(tokens)
    if head >= len(tokens):
        return None
    if _is_word(tokens, head, "merge"):
        return _merge_statement_ok(tokens[head:], open_case)
    if _is_word(tokens, 0, "with"):
        from tenant_pin_tail_clause import _later_source_statement_ok

        return _later_source_statement_ok(tokens[head:], open_case)
    return None


def _top_level_semicolon(token: tuple[str, str], depth: int) -> bool:
    if token != ("punct", ";"):
        return False
    return depth == 0


def _depth_step(token: tuple[str, str], depth: int) -> int:
    if token == ("punct", "("):
        return depth + 1
    if token == ("punct", ")"):
        return max(0, depth - 1)
    return depth


def _flush_segment(
    segments: list[list[tuple[str, str]]],
    current: list[tuple[str, str]],
) -> None:
    if current:
        segments.append(current)


def _split_statements(
    tokens: list[tuple[str, str]],
) -> list[list[tuple[str, str]]]:
    segments: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    depth = 0
    for token in tokens:
        if _top_level_semicolon(token, depth):
            _flush_segment(segments, current)
            current = []
            continue
        current.append(token)
        depth = _depth_step(token, depth)
    _flush_segment(segments, current)
    return segments


def _later_segments_ok(
    segments: list[list[tuple[str, str]]], open_case: int
) -> bool | None:
    from tenant_pin_tail_clause import _later_statement_ok

    for segment in segments:
        status = _later_statement_ok(segment, open_case)
        if status is None:
            return None
        if not status:
            return False
    return True


_WRAPPER_STATEMENT_WORDS = frozenset({"merge", "with", "explain", "prepare"})


def _tokens_contain_merge(tokens: list[tuple[str, str]]) -> bool:
    return any(token == ("word", "merge") for token in tokens)


def _wrapper_result(
    status: bool | None, merge_shaped: bool
) -> tuple[bool | None, bool]:
    if status is None:
        return (None, merge_shaped)
    if status is False:
        return (False, merge_shaped)
    return (True, merge_shaped)


def _wrapper_first_status(
    first: list[tuple[str, str]], open_case: int
) -> bool | None:
    status = _first_segment_status(first, open_case)
    if status is not None:
        return status
    from tenant_pin_tail_clause import _later_statement_ok

    return _later_statement_ok(first, open_case)


def _wrapper_literal_status(
    text: str, open_case: int
) -> tuple[bool | None, bool] | None:
    """Validate a wrapper-led literal as ``(valid, merge_shaped)``.

    ``None`` when the literal is not wrapper-led.
    """
    segments = _split_statements(_tail_tokens(text))
    if not segments:
        return None
    first = segments[0]
    if not _is_word_token(first, 0):
        return None
    if first[0][1] not in _WRAPPER_STATEMENT_WORDS:
        return None
    merge_shaped = _tokens_contain_merge(first)
    status = _wrapper_first_status(first, open_case)
    if status is not True:
        return _wrapper_result(status, merge_shaped)
    later_status = _later_segments_ok(segments[1:], open_case)
    return _wrapper_result(later_status, merge_shaped)
