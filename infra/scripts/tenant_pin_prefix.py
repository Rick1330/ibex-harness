#!/usr/bin/env python3
"""Bounded SQL-context recognition for GUC-write calls."""

from __future__ import annotations

import re

from tenant_pin_tail import _tail_tokens

_PREFIX_FINAL_WORDS = frozenset(
    {
        "select", "distinct", "all", "case", "when", "then", "else", "and",
        "or", "not", "between", "in", "like", "ilike", "similar", "to",
        "where", "having", "returning", "values", "set", "local", "session",
        "by", "on", "limit", "offset", "union", "except", "intersect",
    }
)
_PREFIX_OPERATOR_PUNCT = frozenset(
    {"(", ",", "[", "=", "<", ">", "<=", ">=", "<>", "!=", "||", "+", "-",
     "*", "/", "%", "^", "&", "|", "<<", ">>", "::", "->", "->>", "?", "@",
     "!", "~"}
)
_PREFIX_WORD_PAIRS = frozenset(
    {
        ("select", "distinct"), ("select", "all"), ("distinct", "on"),
        ("case", "when"), ("order", "by"), ("group", "by"),
        ("partition", "by"), ("union", "all"), ("union", "distinct"),
        ("not", "materialized"), ("not", "in"), ("not", "like"),
        ("not", "ilike"), ("not", "between"), ("not", "similar"),
        ("is", "not"), ("is", "null"), ("is", "true"), ("is", "false"),
        ("is", "distinct"), ("similar", "to"), ("with", "recursive"),
        ("insert", "into"), ("delete", "from"), ("left", "join"),
        ("right", "join"), ("inner", "join"), ("full", "join"),
        ("cross", "join"), ("natural", "join"), ("outer", "join"),
        ("nulls", "first"), ("nulls", "last"), ("grouping", "sets"),
        ("within", "group"), ("tablesample", "system"),
        ("tablesample", "bernoulli"),
    }
)
_PREFIX_WORD_LEADS = frozenset(
    {
        "select", "from", "join", "where", "having", "on", "and", "or",
        "not", "when", "then", "else", "by", "as", "case", "distinct",
        "using", "values", "set", "local", "session", "returning", "limit",
        "offset", "update", "into", "delete", "left", "right", "inner",
        "full", "cross", "natural", "outer", "with", "recursive",
        "materialized", "exists", "any", "all", "some", "between", "in",
        "like", "ilike", "similar", "window", "tablesample", "collate",
        "over",
    }
)
_PREFIX_WORD_FOLLOWS = frozenset(
    {
        "from", "where", "group", "order", "having", "limit", "offset",
        "union", "except", "intersect", "returning", "join", "inner",
        "left", "right", "full", "cross", "natural", "outer", "on",
        "using", "as", "when", "then", "else", "and", "or", "not",
        "is", "like", "ilike", "between", "in", "similar", "nulls",
        "asc", "desc", "window", "tablesample", "collate",
    }
)
_PREFIX_ATOM_WORDS = frozenset({"null", "true", "false", "unknown"})
_PREFIX_ALIAS_FOLLOW_PUNCT = frozenset({",", ")"})


def _in_alias_position(
    tokens: list[tuple[str, str]], index: int, depth: int
) -> bool:
    """True when a word pair is a bare SQL alias followed by a clause/separator."""
    if depth != 0:
        return False
    left, right = tokens[index], tokens[index + 1]
    if left[0] != "word" or right[0] != "word":
        return False
    alias = right[1]
    if (
        alias in _PREFIX_ATOM_WORDS
        or alias in _PREFIX_FINAL_WORDS
        or alias in _PREFIX_WORD_LEADS
        or alias in _PREFIX_WORD_FOLLOWS
    ):
        return False
    if index + 2 >= len(tokens):
        return False
    kind, text = tokens[index + 2]
    if kind == "punct":
        return text in _PREFIX_ALIAS_FOLLOW_PUNCT
    return kind == "word" and text in _PREFIX_WORD_FOLLOWS


_DISTINCT_ON_PREFIX = (
    ("word", "distinct"),
    ("word", "on"),
    ("punct", "("),
)


def _is_distinct_on_start(tokens: list[tuple[str, str]], index: int) -> bool:
    return tuple(tokens[index:index + 3]) == _DISTINCT_ON_PREFIX


def _group_depth(token: tuple[str, str], depth: int) -> int:
    if token == ("punct", "("):
        return depth + 1
    if token == ("punct", ")"):
        return depth - 1
    return depth


def _group_ends_at_last(tokens: list[tuple[str, str]], start: int) -> bool:
    depth = 0
    for cursor in range(start, len(tokens)):
        depth = _group_depth(tokens[cursor], depth)
        if depth == 0:
            return cursor == len(tokens) - 1
    return False


def _distinct_on_end(tokens: list[tuple[str, str]]) -> bool:
    starts = (
        index for index in range(len(tokens) - 2)
        if _is_distinct_on_start(tokens, index)
    )
    start = next(starts, None)
    if start is None:
        return False
    return _group_ends_at_last(tokens, start + 2)


def _prefix_pairs_sql(tokens: list[tuple[str, str]]) -> bool:
    depth = 0
    for index in range(len(tokens) - 1):
        left, right = tokens[index], tokens[index + 1]
        if left == ("punct", "("):
            depth += 1
        elif right == ("punct", ")"):
            depth = max(0, depth - 1)
        if left[0] != "word" or right[0] != "word":
            continue
        pair = (left[1], right[1])
        if pair in _PREFIX_WORD_PAIRS:
            continue
        if left[1] in _PREFIX_WORD_LEADS or right[1] in _PREFIX_WORD_FOLLOWS:
            continue
        if _in_alias_position(tokens, index, depth):
            continue
        return False
    return True


def _final_by_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 2:
        return False
    return tokens[-2] in {("word", "order"), ("word", "group"), ("word", "partition")}


def _final_on_ok(tokens: list[tuple[str, str]]) -> bool:
    return any(token == ("word", "join") for token in tokens[:-1])


def _final_boolean_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 2:
        return False
    previous = tokens[-2]
    if previous[0] in ("string", "number"):
        return True
    if previous == ("punct", ")"):
        return True
    if previous[0] != "word":
        return False
    if previous[1] in _PREFIX_ATOM_WORDS:
        return True
    if previous == ("word", "where"):
        return True
    return any(token in _BOOLEAN_CONTEXT for token in tokens[:-1])


_BOOLEAN_CONTEXT = frozenset(
    {
        ("word", "where"), ("word", "on"), ("word", "having"),
        ("word", "when"), ("word", "then"), ("word", "else"),
        ("word", "case"),
    }
)
_PREFIX_FINAL_HANDLERS = {
    "by": _final_by_ok,
    "on": _final_on_ok,
    "and": _final_boolean_ok,
    "or": _final_boolean_ok,
    "not": _final_boolean_ok,
}


def _prefix_final_word_ok(tokens: list[tuple[str, str]]) -> bool:
    word = tokens[-1][1]
    if word not in _PREFIX_FINAL_WORDS:
        return False
    handler = _PREFIX_FINAL_HANDLERS.get(word)
    return True if handler is None else handler(tokens)


def _prefix_last_token_ok(tokens: list[tuple[str, str]]) -> bool:
    kind, text = tokens[-1]
    if kind == "punct":
        if text in _PREFIX_OPERATOR_PUNCT:
            return True
        if text == ")":
            return _distinct_on_end(tokens)
        return False
    if kind == "word":
        return _prefix_final_word_ok(tokens)
    return False


def _guc_call_has_sql_prefix(text: str, call: re.Match[str]) -> bool:
    """Accept only a bounded, recognizable SQL prefix before the call."""
    prefix = text[:call.start()].strip()
    if not prefix:
        return True
    tokens = _tail_tokens(prefix)
    if not tokens:
        return True
    return _prefix_last_token_ok(tokens) and _prefix_pairs_sql(tokens)
