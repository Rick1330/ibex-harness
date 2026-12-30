#!/usr/bin/env python3
"""SQL expression/token helpers for tenant-pin guard GUC-tail parsing."""

from __future__ import annotations

import re


_CLAUSE_TAIL_WORDS = frozenset(
    {
        "from", "where", "group", "order", "having", "limit", "offset",
        "union", "except", "intersect", "returning", "window", "for",
        "fetch",
    }
)
_CLAUSE_TAIL_RE = re.compile(
    r"(?is)^(?:from|where|group|order|having|limit|offset|union|except|"
    r"intersect|returning|window|for|fetch)\b"
)
_CASE_CONT_WORDS = frozenset({"when", "then", "else", "end"})
_ATOM_WORDS = frozenset(
    {
        "null", "true", "false", "unknown", "current_date", "current_time",
        "current_timestamp", "localtime", "localtimestamp",
    }
)
_RESERVED_WORDS = (
    _CLAUSE_TAIL_WORDS
    | _CASE_CONT_WORDS
    | _ATOM_WORDS
    | frozenset(
        {
            "as", "is", "and", "or", "in", "like", "ilike", "between", "not",
            "similar", "case", "escape", "to", "distinct",
        }
    )
)
_TAIL_BINARY_OPS = frozenset(
    {
        "||", "+", "-", "*", "/", "%", "^", "&", "|", "<<", ">>", "=", "<>",
        "!=", "<", ">", "<=", ">=", "~", "~*", "!~", "!~*", "->", "->>",
        "#>", "#>>", "@>", "<@", "?", "?|", "?&", "#-",
    }
)
_PUNCT_TAIL_STARTS = _TAIL_BINARY_OPS | frozenset({"::"})
_TAIL_TERMINATORS = frozenset(
    {("punct", ")"), ("punct", ","), ("punct", ";")}
)
_EXPRESSION_HEAD_WORDS = frozenset(
    {
        "is", "and", "or", "in", "like", "ilike", "between", "not", "similar",
        "case",
    }
)
_IS_POSTFIX_WORDS = frozenset({"null", "true", "false", "unknown"})
_TAIL_TOKEN = re.compile(
    r"""(?s)[eE]'(?:[^'\\]|\\.|'')*'|'(?:[^']|'')*'|"""
    r""""(?:[^"]|"")*"|\$\$[^$]*\$\$|\$\d+|[^\W\d][\w$]*|"""
    r"""\d+(?:\.\d+)?|!~\*|!~|~\*|::|\|\||->>|->|\#>>|\#>|<<|>>|"""
    r"""<=|>=|<>|!=|@>|<@|\?\||\?&|#-|[^\s]"""
)
_TAIL_WORD = re.compile(r"[^\W\d][\w$]*")


def _tail_tokens(tail: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    for raw in _TAIL_TOKEN.findall(tail):
        if raw.isspace():
            continue
        tokens.append(_classify_tail_token(raw))
    return tokens


def _is_tail_string_token(raw: str) -> bool:
    if raw.startswith("$$"):
        return True
    if raw[0] == "'":
        return True
    if len(raw) < 2:
        return False
    if raw[0] not in ("e", "E"):
        return False
    return raw[1] == "'"


def _classify_tail_token(raw: str) -> tuple[str, str]:
    if _is_tail_string_token(raw):
        return "string", raw
    if raw.startswith("$") and raw[1:].isdigit():
        return "number", raw
    if raw[0] == '"':
        return "quoted", raw
    if _TAIL_WORD.fullmatch(raw):
        return "word", raw.lower()
    if raw[0].isdigit():
        return "number", raw
    return "punct", raw.lower()


def _is_punct(tokens: list[tuple[str, str]], index: int, value: str) -> bool:
    return 0 <= index < len(tokens) and tokens[index] == ("punct", value)


def _is_word(tokens: list[tuple[str, str]], index: int, word: str) -> bool:
    return 0 <= index < len(tokens) and tokens[index] == ("word", word)


def _is_word_token(tokens: list[tuple[str, str]], index: int) -> bool:
    return 0 <= index < len(tokens) and tokens[index][0] == "word"


def _is_ident_token(tokens: list[tuple[str, str]], index: int) -> bool:
    return 0 <= index < len(tokens) and tokens[index][0] in ("word", "quoted")


def _parse_operand(tokens: list[tuple[str, str]], index: int, open_case: int) -> int:
    if index >= len(tokens):
        return -1
    kind, _text = tokens[index]
    if kind in ("string", "number"):
        return index + 1
    if kind == "quoted":
        return _parse_identifier_suffix(tokens, index + 1, open_case)
    if kind == "punct":
        return _parse_punct_operand(tokens, index, open_case)
    if kind == "word":
        return _parse_word_operand(tokens, index, open_case)
    return -1


def _parse_word_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    text = tokens[index][1]
    if text == "case":
        return _parse_case_value(tokens, index, open_case)
    if text == "not":
        return _parse_operand(tokens, index + 1, open_case)
    if text == "cast" and _is_punct(tokens, index + 1, "("):
        return _parse_cast_operand(tokens, index + 2, open_case)
    if text in _ATOM_WORDS:
        return index + 1
    if text in _RESERVED_WORDS:
        return -1
    return _parse_identifier_suffix(tokens, index + 1, open_case)


def _parse_cast_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_expr_from_operand(tokens, index, open_case)
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "as"):
        return -1
    cursor = _parse_type_name(tokens, cursor + 1)
    if cursor == -1:
        return -1
    if not _is_punct(tokens, cursor, ")"):
        return -1
    return cursor + 1


def _parse_punct_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    _kind, text = tokens[index]
    if text == "(":
        return _parse_paren_group(tokens, index + 1, open_case)
    if text == "*":
        return index + 1
    if text in ("-", "+", "~"):
        return _parse_operand(tokens, index + 1, open_case)
    return -1


def _parse_identifier_suffix(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    while _is_punct(tokens, index, "."):
        if _is_punct(tokens, index + 1, "*"):
            return index + 2
        if not _is_ident_token(tokens, index + 1):
            return -1
        index += 2
    if _is_punct(tokens, index, "("):
        return _parse_paren_group(tokens, index + 1, open_case)
    return index


def _paren_delta(token: tuple[str, str]) -> int:
    if token == ("punct", "("):
        return 1
    if token == ("punct", ")"):
        return -1
    return 0


def _matching_paren_index(
    tokens: list[tuple[str, str]], index: int
) -> int:
    depth = 0
    for cursor in range(index, len(tokens)):
        depth += _paren_delta(tokens[cursor])
        if depth < 0:
            return cursor
    return -1


def _parse_with_lead(
    tokens: list[tuple[str, str]], open_case: int
) -> int:
    cursor = 1
    if _is_word(tokens, cursor, "recursive"):
        cursor += 1
    return _parse_cte_list(tokens, cursor, open_case)


def _parse_with_prefix(
    tokens: list[tuple[str, str]], open_case: int
) -> int:
    cursor = _parse_with_lead(tokens, open_case)
    if cursor == -1:
        return -1
    if not _is_word(tokens, cursor, "select"):
        return -1
    return cursor


def _parse_cte_list(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_cte_definition(tokens, index, open_case)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _parse_cte_definition(tokens, cursor + 1, open_case)
        if cursor == -1:
            return -1
    return cursor


_DML_CTE_HEADS = frozenset({"insert", "update", "delete", "merge"})


def _is_dml_cte_head(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word_token(tokens, index):
        return False
    return tokens[index][1] in _DML_CTE_HEADS


def _parse_cte_dml(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    close = _matching_paren_index(tokens, index)
    if close == -1:
        return -1
    from tenant_pin_tail_clause import _later_source_statement_ok

    if not _later_source_statement_ok(tokens[index:close], open_case):
        return -1
    return close + 1


def _parse_cte_definition(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _parse_cte_name(tokens, index)
    if cursor == -1:
        return -1
    cursor = _parse_cte_as(tokens, cursor)
    if cursor == -1:
        return -1
    start = cursor + 1
    if _is_dml_cte_head(tokens, start):
        return _parse_cte_dml(tokens, start, open_case)
    return _parse_paren_group(tokens, start, open_case)


def _parse_cte_name(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_ident_token(tokens, index):
        return -1
    cursor = index + 1
    if _is_punct(tokens, cursor, "("):
        return _skip_alias_columns(tokens, cursor)
    return cursor


def _parse_cte_as(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "as"):
        return -1
    cursor = _skip_materialized(tokens, index + 1)
    if not _is_punct(tokens, cursor, "("):
        return -1
    return cursor


def _skip_materialized(tokens: list[tuple[str, str]], index: int) -> int:
    if _is_word(tokens, index, "not"):
        if _is_word(tokens, index + 1, "materialized"):
            return index + 2
        return index
    if _is_word(tokens, index, "materialized"):
        return index + 1
    return index


def _skip_alias_columns(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return index
    cursor = index + 1
    if _is_punct(tokens, cursor, ")"):
        return cursor + 1
    while True:
        if not _is_ident_token(tokens, cursor):
            return -1
        cursor += 1
        if _is_punct(tokens, cursor, ")"):
            return cursor + 1
        if not _is_punct(tokens, cursor, ","):
            return -1
        cursor += 1

def _parse_subquery_paren(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    close = _matching_paren_index(tokens, index)
    if close == -1:
        return -1
    from tenant_pin_tail_clause import _parse_select_tail

    inner = tokens[index:close]
    run = (inner, open_case, True, False)
    if _is_word(inner, 0, "with"):
        start = _parse_with_prefix(inner, open_case)
        parsed = start != -1 and _parse_select_tail(run, start + 1, 0)
    else:
        parsed = _is_word(inner, 0, "select") and _parse_select_tail(run, 1, 0)
    return close + 1 if parsed else -1


def _parse_paren_group(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_punct(tokens, index, ")"):
        return index + 1
    if _is_word(tokens, index, "select") or _is_word(tokens, index, "with"):
        return _parse_subquery_paren(tokens, index, open_case)
    index = _parse_expr_list(tokens, index, open_case)
    if index == -1 or not _is_punct(tokens, index, ")"):
        return -1
    return index + 1


def _parse_expr_list(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index = _parse_expr_from_operand(tokens, index, open_case)
    if index == -1:
        return -1
    while _is_punct(tokens, index, ","):
        index = _parse_expr_from_operand(tokens, index + 1, open_case)
        if index == -1:
            return -1
    return index


def _parse_expr_from_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index = _parse_operand(tokens, index, open_case)
    if index == -1:
        return -1
    return _parse_expr_tail(tokens, index, open_case)


def _parse_expr_tail(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    while index < len(tokens):
        nxt = _consume_expr_token(tokens, index, open_case)
        if nxt is None:
            return index
        if nxt == -1:
            return -1
        index = nxt
    return index


def _consume_expr_token(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int | None:
    kind, _text = tokens[index]
    if kind == "punct":
        return _consume_punct_operator(tokens, index, open_case)
    if kind == "word":
        return _consume_word_postfix(tokens, index, open_case)
    return None


def _consume_punct_operator(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int | None:
    kind, text = tokens[index]
    if kind != "punct":
        return None
    if text == "::":
        nxt = _parse_type_name(tokens, index + 1)
        return -1 if nxt == -1 else nxt
    if text not in _TAIL_BINARY_OPS:
        return None
    return _parse_operand(tokens, index + 1, open_case)


def _skip_double_precision(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "double"):
        return -1
    if not _is_word(tokens, index + 1, "precision"):
        return -1
    return index + 2


def _skip_character_type(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "character"):
        return -1
    if _is_word(tokens, index + 1, "varying"):
        return index + 2
    if _is_word(tokens, index + 1, "large") and _is_word(tokens, index + 2, "object"):
        return index + 3
    return -1


def _skip_type_name_words(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = _skip_double_precision(tokens, index)
    if cursor != -1:
        return cursor
    cursor = _skip_character_type(tokens, index)
    if cursor != -1:
        return cursor
    return index + 1


def _parse_type_name(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_ident_token(tokens, index):
        return -1
    cursor = _skip_type_name_words(tokens, index)
    cursor = _skip_qualified_words(tokens, cursor)
    if cursor == -1:
        return -1
    return _parse_type_suffix(tokens, cursor)


def _parse_type_suffix(tokens: list[tuple[str, str]], index: int) -> int:
    cursor = _skip_type_arrays(tokens, index)
    cursor = _parse_type_modifier_optional(tokens, cursor)
    if cursor == -1:
        return -1
    return _parse_timezone_suffix(tokens, cursor)


def _parse_type_modifier_optional(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_punct(tokens, index, "("):
        return index
    cursor = _parse_type_modifier(tokens, index + 1)
    if cursor == -1:
        return -1
    return _skip_type_arrays(tokens, cursor)


def _parse_timezone_suffix(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_timezone_prefix(tokens, index):
        return index
    if not _is_word(tokens, index + 1, "time"):
        return index
    if not _is_word(tokens, index + 2, "zone"):
        return index
    return index + 3


def _is_timezone_prefix(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_word(tokens, index, "with"):
        return True
    return _is_word(tokens, index, "without")


def _skip_qualified_words(tokens: list[tuple[str, str]], index: int) -> int:
    while _is_punct(tokens, index, "."):
        if not _is_ident_token(tokens, index + 1):
            return -1
        index += 2
    return index


def _skip_type_arrays(tokens: list[tuple[str, str]], index: int) -> int:
    while _is_punct(tokens, index, "[") and _is_punct(tokens, index + 1, "]"):
        index += 2
    return index


def _parse_type_modifier(tokens: list[tuple[str, str]], index: int) -> int:
    while index < len(tokens):
        kind, text = tokens[index]
        if text == ")":
            return index + 1
        if kind in ("number", "word") or text == ",":
            index += 1
            continue
        return -1
    return -1


def _consume_word_postfix(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int | None:
    kind, text = tokens[index]
    if kind != "word":
        return None
    if text == "not":
        return _postfix_negation(tokens, index + 1, open_case)
    handler = _WORD_POSTFIX.get(text)
    if handler is None:
        return None
    return handler(tokens, index + 1, open_case)


def _postfix_negation(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int | None:
    if index >= len(tokens) or tokens[index][0] != "word":
        return None
    handler = _PATTERN_POSTFIX.get(tokens[index][1])
    if handler is None:
        return None
    return handler(tokens, index + 1, open_case)


def _postfix_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    return _parse_operand(tokens, index, open_case)


def _postfix_is(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_word(tokens, index, "not"):
        index += 1
    if not _is_word_token(tokens, index):
        return -1
    text = tokens[index][1]
    if text in _IS_POSTFIX_WORDS:
        return index + 1
    if text != "distinct" or not _is_word(tokens, index + 1, "from"):
        return -1
    return _parse_operand(tokens, index + 2, open_case)


def _postfix_in(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if index >= len(tokens) or tokens[index] != ("punct", "("):
        return -1
    return _parse_paren_group(tokens, index + 1, open_case)


def _postfix_like(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index = _parse_operand(tokens, index, open_case)
    if index == -1:
        return -1
    if index < len(tokens) and tokens[index] == ("word", "escape"):
        return _parse_operand(tokens, index + 1, open_case)
    return index


def _postfix_between(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index = _parse_operand(tokens, index, open_case)
    if index == -1 or index >= len(tokens):
        return -1
    if tokens[index] != ("word", "and"):
        return -1
    return _parse_operand(tokens, index + 1, open_case)


def _postfix_similar(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if index >= len(tokens) or tokens[index] != ("word", "to"):
        return -1
    return _postfix_like(tokens, index + 1, open_case)


_WORD_POSTFIX = {
    "and": _postfix_operand,
    "or": _postfix_operand,
    "is": _postfix_is,
    "in": _postfix_in,
    "like": _postfix_like,
    "ilike": _postfix_like,
    "between": _postfix_between,
    "similar": _postfix_similar,
}
_PATTERN_POSTFIX = {
    name: _WORD_POSTFIX[name] for name in ("in", "like", "ilike", "between", "similar")
}


def _is_case_continuation_word(
    token: tuple[str, str], open_case: int
) -> bool:
    return open_case > 0 and token[0] == "word" and token[1] in _CASE_CONT_WORDS


def _case_continuation_at(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> bool:
    if index >= len(tokens):
        return False
    return _is_case_continuation_word(tokens[index], open_case)


def _consume_case_continuation(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if tokens[index][1] == "end":
        return index + 1
    return _parse_operand(tokens, index + 1, open_case)


def _parse_case_value(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index += 1
    if not _is_word(tokens, index, "when"):
        index = _parse_expr_from_operand(tokens, index, open_case)
        if index == -1:
            return -1
    return _parse_case_body(tokens, index, open_case)


def _parse_case_body(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if not _is_word_token(tokens, index):
        return -1
    return _parse_case_token(tokens, index, open_case)


def _parse_case_token(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    text = tokens[index][1]
    if text == "end":
        return index + 1
    if text not in ("when", "then", "else"):
        return -1
    index = _parse_expr_from_operand(tokens, index + 1, open_case)
    if index == -1:
        return -1
    return _parse_case_body(tokens, index, open_case)


def _parse_expression_head(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    token = tokens[index]
    if _is_case_continuation_word(token, open_case):
        return _consume_case_continuation(tokens, index, open_case)
    kind, text = token
    if kind == "punct":
        nxt = _consume_punct_operator(tokens, index, open_case)
        return -1 if nxt is None else nxt
    if kind == "word":
        return _parse_word_head(tokens, index, text, open_case)
    return -1


def _parse_word_head(
    tokens: list[tuple[str, str]], index: int, text: str, open_case: int
) -> int:
    if text == "case":
        return _parse_case_value(tokens, index, open_case)
    nxt = _consume_word_postfix(tokens, index, open_case)
    return -1 if nxt is None else nxt


def _parse_tail_expression(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    index = _parse_expression_head(tokens, index, open_case)
    if index == -1:
        return -1
    while True:
        index = _parse_expr_tail(tokens, index, open_case)
        if index == -1:
            return -1
        if not _case_continuation_at(tokens, index, open_case):
            return index
        index = _consume_case_continuation(tokens, index, open_case)
        if index == -1:
            return -1
