#!/usr/bin/env python3
"""Bounded SQL-context recognition for GUC-write calls."""

from __future__ import annotations

import re

from tenant_pin_prefix_setop import (
    is_setop_pair_index,
    setop_sequences_ok,
)
from tenant_pin_guc_statements import (
    _copy_query_start,
    _create_query_start,
    _declare_query_start,
    _prepare_query_start,
)
from tenant_pin_later_helpers import _explain_options_end
from tenant_pin_sqlscan import _strip_leading_statement_separators
from tenant_pin_tail import _tail_tokens
from tenant_pin_tail_expr import (
    _is_punct,
    _is_word,
    _is_word_token,
    _parse_expr_from_operand,
    _parse_with_lead,
)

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
        ("do", "update"), ("do", "nothing"), ("merge", "into"),
    }
)
_PREFIX_WORD_LEADS = frozenset(
    {
        "select", "from", "join", "where", "having", "on", "and", "or",
        "not", "when", "then", "else", "by", "as", "case", "distinct",
        "using", "values", "set", "local", "session", "returning", "limit",
        "offset", "update", "into", "delete", "left", "right", "inner",
        "full", "cross", "natural", "outer", "with", "recursive",
        "table", "constraint", "default",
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
        "do", "default",
    }
)
_PREFIX_ATOM_WORDS = frozenset({"null", "true", "false", "unknown"})
_PREFIX_ALIAS_FOLLOW_PUNCT = frozenset({",", ")"})
_PREFIX_ALIAS_FOLLOW_WORDS = frozenset(
    {
        "from", "where", "group", "order", "having", "limit", "offset",
        "union", "except", "intersect", "returning", "join", "inner",
        "left", "right", "full", "cross", "natural", "outer", "on",
        "using", "set", "window",
    }
)
_PREFIX_NOT_POSTFIX_WORDS = frozenset(
    {"in", "like", "ilike", "between", "similar"}
)
_PREFIX_ALIAS_RESERVED = (
    _PREFIX_ATOM_WORDS
    | _PREFIX_FINAL_WORDS
    | _PREFIX_WORD_LEADS
    | _PREFIX_WORD_FOLLOWS
)


def _word_pair(
    tokens: list[tuple[str, str]], index: int
) -> tuple[str, str] | None:
    left, right = tokens[index], tokens[index + 1]
    if left[0] != "word":
        return None
    if right[0] != "word":
        return None
    return left[1], right[1]


def _alias_follow_ok(token: tuple[str, str]) -> bool:
    kind, text = token
    if kind == "punct":
        return text in _PREFIX_ALIAS_FOLLOW_PUNCT
    return kind == "word" and text in _PREFIX_ALIAS_FOLLOW_WORDS


def _in_alias_position(
    tokens: list[tuple[str, str]], index: int, depth: int
) -> bool:
    """True when a word pair is a bare SQL alias followed by a clause/separator."""
    if depth != 0:
        return False
    if index + 2 >= len(tokens):
        return False
    pair = _word_pair(tokens, index)
    if pair is None:
        return False
    if pair[1] in _PREFIX_ALIAS_RESERVED:
        return False
    return _alias_follow_ok(tokens[index + 2])


def _pair_allowed(left: tuple[str, str], right: tuple[str, str]) -> bool:
    if (left[1], right[1]) in _PREFIX_WORD_PAIRS:
        return True
    if left[1] in _PREFIX_WORD_LEADS:
        return True
    return right[1] in _PREFIX_WORD_FOLLOWS


def _pair_depth(
    left: tuple[str, str], right: tuple[str, str], depth: int
) -> int:
    if left == ("punct", "("):
        return depth + 1
    if right == ("punct", ")"):
        return max(0, depth - 1)
    return depth


def _negative_not_ok(
    tokens: list[tuple[str, str]], index: int, left: tuple[str, str]
) -> bool:
    if left[1] in _PREFIX_WORD_LEADS:
        return True
    if (left[1], "not") in _PREFIX_WORD_PAIRS:
        return True
    if index + 2 >= len(tokens):
        return False
    following = tokens[index + 2]
    return following[0] == "word" and following[1] in _PREFIX_NOT_POSTFIX_WORDS


def _prefix_pair_ok(
    tokens: list[tuple[str, str]], index: int, depth: int
) -> bool:
    left, right = tokens[index], tokens[index + 1]
    if left[0] != "word":
        return True
    if right[0] != "word":
        return True
    if right[1] == "not":
        return _negative_not_ok(tokens, index, left)
    if _pair_allowed(left, right):
        return True
    return _in_alias_position(tokens, index, depth)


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


def _prefix_pairs_sql(
    tokens: list[tuple[str, str]], skip_index: int = -1
) -> bool:
    if not setop_sequences_ok(tokens):
        return False
    depth = 0
    for index in range(len(tokens) - 1):
        left, right = tokens[index], tokens[index + 1]
        depth = _pair_depth(left, right, depth)
        if index == skip_index:
            continue
        if is_setop_pair_index(tokens, index):
            continue
        if not _prefix_pair_ok(tokens, index, depth):
            return False
    return True


def _final_by_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 2:
        return False
    return tokens[-2] in {("word", "order"), ("word", "group"), ("word", "partition")}


def _final_on_ok(tokens: list[tuple[str, str]]) -> bool:
    return any(token == ("word", "join") for token in tokens[:-1])


def _final_not_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 2:
        return False
    previous = tokens[-2]
    return previous[0] == "word" and previous[1] in _PREFIX_WORD_LEADS


def _boolean_left_operand_ok(previous: tuple[str, str]) -> bool:
    if previous[0] in ("string", "number"):
        return True
    if previous == ("punct", ")"):
        return True
    if previous[0] != "word":
        return False
    if previous[1] in _PREFIX_ATOM_WORDS:
        return True
    if previous[1] in _PREFIX_FINAL_WORDS:
        return False
    if previous[1] in _PREFIX_WORD_LEADS:
        return False
    return previous[1] not in _PREFIX_WORD_FOLLOWS


def _final_boolean_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 2:
        return False
    if tokens[-1] == ("word", "not"):
        return _final_not_ok(tokens)
    return _boolean_left_operand_ok(tokens[-2])
_CASE_TOKEN = ("word", "case")
_END_TOKEN = ("word", "end")
_WHEN_TOKEN = ("word", "when")


def _case_depth_step(token: tuple[str, str], depth: int) -> int:
    if token == _END_TOKEN:
        return depth + 1
    if token == _CASE_TOKEN:
        return depth - 1
    return depth


def _open_case_index(tokens: list[tuple[str, str]]) -> int:
    depth = 0
    for index in range(len(tokens) - 1, -1, -1):
        depth = _case_depth_step(tokens[index], depth)
        if depth < 0:
            return index
    return -1


def _expression_consumes_all(tokens: list[tuple[str, str]]) -> bool:
    if not tokens:
        return False
    try:
        cursor = _parse_expr_from_operand(tokens, 0, 0)
    except RecursionError:
        return False
    return cursor == len(tokens)


def _final_in_ok(tokens: list[tuple[str, str]]) -> bool:
    """A terminal ``IN`` is invalid until its parenthesized operand opens."""
    return False


def _final_case_when_ok(prefix: list[tuple[str, str]], case_index: int) -> bool:
    between = prefix[case_index + 1:]
    if not between:
        return True
    if _WHEN_TOKEN in between and ("word", "then") in between:
        return True
    return _expression_consumes_all(between)


def _final_case_context_ok(tokens: list[tuple[str, str]]) -> bool:
    prefix = tokens[:-1]
    case_index = _open_case_index(prefix)
    if case_index == -1:
        return False
    if tokens[-1] == _WHEN_TOKEN:
        return _final_case_when_ok(prefix, case_index)
    between = prefix[case_index + 1:]
    if _WHEN_TOKEN not in between:
        return False
    if tokens[-1][1] == "then":
        return True
    return ("word", "then") in between


_PREFIX_FINAL_HANDLERS = {
    "by": _final_by_ok,
    "on": _final_on_ok,
    "and": _final_boolean_ok,
    "or": _final_boolean_ok,
    "not": _final_boolean_ok,
    "in": _final_in_ok,
    "when": _final_case_context_ok,
    "then": _final_case_context_ok,
    "else": _final_case_context_ok,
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


_QUERY_PAREN_STARTS = frozenset({"select", "with", "values", "table"})
_PAREN_PREFIX_STARTS = _QUERY_PAREN_STARTS | {"insert", "merge"}
_EXPLAIN_PREFIX_OPTIONS = frozenset({"analyze", "analyse", "verbose"})
_EXPLAIN_NESTED_STARTERS = _QUERY_PAREN_STARTS | {
    "insert", "update", "delete", "merge",
}
_INSERT_SOURCES = frozenset({"values", "select", "with", "table"})
_TARGET_RESERVED_WORDS = _PREFIX_WORD_LEADS - {"as", "local", "session"}


def _matches_top_level_word(
    token: tuple[str, str], depth: int, words: frozenset[str]
) -> bool:
    return all((
        depth == 0,
        token[0] == "word",
        token[1] in words,
    ))


def _top_level_word_index(
    tokens: list[tuple[str, str]], words: frozenset[str], start: int
) -> int:
    depth = 0
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token == ("punct", "("):
            depth += 1
        elif token == ("punct", ")"):
            depth = max(0, depth - 1)
        elif _matches_top_level_word(token, depth, words):
            return index
    return -1


def _target_words_ok(
    tokens: list[tuple[str, str]], start: int, end: int
) -> bool:
    if start >= end:
        return False
    for kind, text in tokens[start:end]:
        if kind == "word" and text in _TARGET_RESERVED_WORDS:
            return False
    return True


def _last_and_pairs_ok(tokens: list[tuple[str, str]], skip_index: int) -> bool:
    return _prefix_last_token_ok(tokens) and _prefix_pairs_sql(tokens, skip_index)


def _assignment_follows(tokens: list[tuple[str, str]], set_index: int) -> bool:
    return any(
        token == ("punct", "=") for token in tokens[set_index + 2:]
    )


def _update_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    set_index = _top_level_word_index(tokens, frozenset({"set"}), 1)
    if set_index <= 1:
        return False
    if not _target_words_ok(tokens, 1, set_index):
        return False
    if not _assignment_follows(tokens, set_index):
        return False
    return _last_and_pairs_ok(tokens, set_index - 1)


def _insert_target_end(tokens: list[tuple[str, str]], source_index: int) -> int:
    for index in range(2, source_index):
        if tokens[index] == ("punct", "("):
            return index
    return source_index


def _insert_header_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 4:
        return False
    return tokens[1] == ("word", "into")


def _values_operand_open(
    tokens: list[tuple[str, str]], source_index: int
) -> bool:
    if source_index + 1 >= len(tokens):
        return False
    return tokens[source_index + 1] == ("punct", "(")


def _is_paren_insert_source(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if not _is_punct(tokens, index, "("):
        return False
    if index + 1 >= len(tokens):
        return False
    if tokens[index + 1][0] != "word":
        return False
    return tokens[index + 1][1] in _QUERY_PAREN_STARTS


def _open_paren_source(
    tokens: list[tuple[str, str]], index: int, depth: int
) -> int:
    if depth != 0:
        return -1
    if not _is_paren_insert_source(tokens, index):
        return -1
    return index


def _insert_depth_step(token: tuple[str, str], depth: int) -> int:
    if token == ("punct", "("):
        return depth + 1
    if token == ("punct", ")"):
        return max(0, depth - 1)
    return depth


def _is_insert_source_word(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if not _is_word_token(tokens, index):
        return False
    if tokens[index][1] in _INSERT_SOURCES:
        return True
    if not _is_word(tokens, index, "default"):
        return False
    return _is_word(tokens, index + 1, "values")


def _insert_source_step(
    tokens: list[tuple[str, str]], index: int, depth: int
) -> tuple[int, int]:
    source = _open_paren_source(tokens, index, depth)
    if source != -1:
        return depth, source
    next_depth = _insert_depth_step(tokens[index], depth)
    if next_depth != depth:
        return next_depth, -1
    if depth != 0:
        return depth, -1
    if _is_insert_source_word(tokens, index):
        return depth, index
    return depth, -1


def _insert_source_index(tokens: list[tuple[str, str]]) -> int:
    depth = 0
    for index in range(2, len(tokens)):
        depth, source = _insert_source_step(tokens, index, depth)
        if source != -1:
            return source
    return -1


def _default_insert_source_ok(
    tokens: list[tuple[str, str]], source_index: int
) -> bool:
    if not _is_word(tokens, source_index + 1, "values"):
        return False
    if source_index + 2 >= len(tokens):
        return False
    if _is_word(tokens, source_index + 2, "returning"):
        return True
    return _is_word(tokens, source_index + 2, "on")


def _insert_source_ok(
    tokens: list[tuple[str, str]], source_index: int
) -> bool:
    if _is_punct(tokens, source_index, "("):
        return _is_paren_insert_source(tokens, source_index)
    if not _is_word_token(tokens, source_index):
        return False
    word = tokens[source_index][1]
    if word == "default":
        return _default_insert_source_ok(tokens, source_index)
    if word != "values":
        return True
    return _values_operand_open(tokens, source_index)


def _insert_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    if not _insert_header_ok(tokens):
        return False
    source_index = _insert_source_index(tokens)
    if source_index <= 2:
        return False
    target_end = _insert_target_end(tokens, source_index)
    if not _target_words_ok(tokens, 2, target_end):
        return False
    if not _insert_source_ok(tokens, source_index):
        return False
    return _last_and_pairs_ok(tokens, source_index - 1)


def _delete_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 3 or tokens[1] != ("word", "from"):
        return False
    return _prefix_last_token_ok(tokens) and _prefix_pairs_sql(tokens)


def _explain_option_token(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return False
    token = tokens[index]
    if token[0] != "word":
        return False
    return token[1] in _EXPLAIN_PREFIX_OPTIONS


def _explain_option_group_start(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return False
    if tokens[index] != ("punct", "("):
        return False
    next_index = index + 1
    if next_index >= len(tokens):
        return False
    return tokens[next_index][1] not in _EXPLAIN_NESTED_STARTERS


def _explain_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    index = 1
    while _explain_option_token(tokens, index):
        index += 1
    if _explain_option_group_start(tokens, index):
        index = _explain_options_end(tokens, index)
        if index == -1:
            return False
    if index >= len(tokens):
        return False
    return _statement_prefix_ok(tokens[index:])


def _plain_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    return _last_and_pairs_ok(tokens, -1)


def _paren_query_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    index = 0
    while index < len(tokens) and tokens[index] == ("punct", "("):
        index += 1
    if index >= len(tokens):
        return False
    if tokens[index][0] != "word":
        return False
    if tokens[index][1] not in _PAREN_PREFIX_STARTS:
        return False
    return _plain_prefix_ok(tokens)


def _nested_query_prefix_ok(
    tokens: list[tuple[str, str]], start: int
) -> bool:
    if start == -1:
        return False
    return _statement_prefix_ok(tokens[start:])


def _create_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    return _nested_query_prefix_ok(tokens, _create_query_start(tokens))


def _copy_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    return _nested_query_prefix_ok(tokens, _copy_query_start(tokens))


def _prepare_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    return _nested_query_prefix_ok(tokens, _prepare_query_start(tokens))


def _declare_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    return _nested_query_prefix_ok(tokens, _declare_query_start(tokens))


def _with_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    try:
        cursor = _parse_with_lead(tokens, 0)
    except RecursionError:
        return True
    if cursor == -1:
        return True
    if cursor >= len(tokens):
        return True
    return _statement_prefix_ok(tokens[cursor:])


def _merge_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) < 3:
        return False
    if tokens[0] != ("word", "merge"):
        return False
    return tokens[1] == ("word", "into")


def _nonword_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    if tokens[0] == ("punct", "("):
        return _paren_query_prefix_ok(tokens)
    return _plain_prefix_ok(tokens)


_STARTER_PREFIX_HANDLERS = {
    "update": _update_prefix_ok,
    "insert": _insert_prefix_ok,
    "delete": _delete_prefix_ok,
    "explain": _explain_prefix_ok,
    "create": _create_prefix_ok,
    "copy": _copy_prefix_ok,
    "prepare": _prepare_prefix_ok,
    "declare": _declare_prefix_ok,
    "merge": _merge_prefix_ok,
    "with": _with_prefix_ok,
}


def _statement_prefix_ok(tokens: list[tuple[str, str]]) -> bool:
    if tokens[0][0] != "word":
        return _nonword_prefix_ok(tokens)
    handler = _STARTER_PREFIX_HANDLERS.get(tokens[0][1])
    if handler is None:
        return _plain_prefix_ok(tokens)
    return handler(tokens)


def _guc_call_has_sql_prefix(text: str, call: re.Match[str]) -> bool:
    """Accept only a bounded, recognizable SQL prefix before the call."""
    prefix = _strip_leading_statement_separators(text[:call.start()])
    if not prefix:
        return True
    tokens = _tail_tokens(prefix)
    if not tokens:
        return True
    if tokens[0] == ("punct", "("):
        return _paren_query_prefix_ok(tokens)
    return _statement_prefix_ok(tokens)
