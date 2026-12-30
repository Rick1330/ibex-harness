#!/usr/bin/env python3
"""Bounded set-operator sequence validation for the GUC prefix gate.

Rejects malformed chains such as ``UNION UNION``, ``UNION EXCEPT``, duplicate
or trailing modifiers, clause keywords before an operator, and DML/MERGE
operands, while allowing query starters and parenthesized query operands.
Stdlib only.
"""

from __future__ import annotations

from tenant_pin_tail_expr import _is_punct, _is_word

_SETOP_OPERATORS = frozenset({"union", "intersect", "except"})
_SETOP_NEXT_STARTERS = frozenset({"select", "with", "values", "table"})
_SETOP_FORBIDDEN_PREV = frozenset(
    {
        "select", "from", "where", "group", "order", "having", "by",
        "limit", "offset", "fetch", "union", "intersect", "except", "and",
        "or", "not", "on", "join", "using", "set", "with", "as", "into",
        "when", "then", "else", "case", "distinct", "all", "values",
        "table", "window", "for", "update", "insert", "delete", "merge",
        "returning", "do", "constraint", "default", "percent",
    }
)


def _is_setop_operator_token(token: tuple[str, str]) -> bool:
    return token[0] == "word" and token[1] in _SETOP_OPERATORS


def _is_setop_modifier(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word(tokens, index, "all"):
        return _is_word(tokens, index, "distinct")
    return True


def _setop_previous_ok(tokens: list[tuple[str, str]], index: int) -> bool:
    if index == 0:
        return False
    kind, text = tokens[index - 1]
    if kind == "punct":
        return text in {")", "*", "]"}
    if kind == "word":
        return text not in _SETOP_FORBIDDEN_PREV
    return True


def _setop_next_word(tokens: list[tuple[str, str]], cursor: int) -> str:
    while _is_punct(tokens, cursor, "("):
        cursor += 1
    if cursor >= len(tokens):
        return ""
    if tokens[cursor][0] != "word":
        return ""
    return tokens[cursor][1]


def _setop_next_ok(tokens: list[tuple[str, str]], index: int) -> bool:
    cursor = index + 1
    if cursor >= len(tokens):
        return False
    if _is_setop_modifier(tokens, cursor):
        cursor += 1
    word = _setop_next_word(tokens, cursor)
    return word in _SETOP_NEXT_STARTERS


def setop_sequences_ok(tokens: list[tuple[str, str]]) -> bool:
    for index, token in enumerate(tokens):
        if not _is_setop_operator_token(token):
            continue
        if not _setop_previous_ok(tokens, index):
            return False
        if not _setop_next_ok(tokens, index):
            return False
    return True


def is_setop_pair_index(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_setop_operator_token(tokens[index]):
        return True
    if not _is_setop_modifier(tokens, index):
        return False
    if index == 0:
        return False
    return _is_setop_operator_token(tokens[index - 1])
