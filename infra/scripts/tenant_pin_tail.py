#!/usr/bin/env python3
"""SQL tail validation for ``check-tenant-pin.py`` GUC-write predicates.

A GUC write literal is credited only when the text after the matched call is a
supported SQL expression or clause continuation, not prose. The validation is a
small bounded parser over SQL tokens: operators, casts, postfix predicates
(``IS [NOT] NULL``, ``[NOT] IN/LIKE/BETWEEN/SIMILAR``), CASE continuations, and
aliases. Prose such as ``+ 1 trailing prose`` or two adjacent ordinary
identifiers is rejected instead of being treated as SQL.
"""

from __future__ import annotations

import re


_CLAUSE_TAIL_WORDS = frozenset(
    {
        "from", "where", "group", "order", "having", "limit", "offset",
        "union", "except", "intersect", "returning", "window", "for",
    }
)
_CLAUSE_TAIL_RE = re.compile(
    r"(?is)^(?:from|where|group|order|having|limit|offset|union|except|"
    r"intersect|returning|window|for)\b"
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
    r"""(?s)'(?:[^']|'')*'|"(?:[^"]|"")*"|\$\$[^$]*\$\$|[^\W\d]\w*|"""
    r"""\d+(?:\.\d+)?|!~\*|!~|~\*|::|\|\||->>|->|\#>>|\#>|<<|>>|"""
    r"""<=|>=|<>|!=|@>|<@|\?\||\?&|#-|[^\s]"""
)
_TAIL_WORD = re.compile(r"[^\W\d]\w*")


def _tail_tokens(tail: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    for raw in _TAIL_TOKEN.findall(tail):
        if raw.isspace():
            continue
        tokens.append(_classify_tail_token(raw))
    return tokens


def _classify_tail_token(raw: str) -> tuple[str, str]:
    if raw[0] == "'" or raw.startswith("$$"):
        return "string", raw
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
    if text in _ATOM_WORDS:
        return index + 1
    if text in _RESERVED_WORDS:
        return -1
    return _parse_identifier_suffix(tokens, index + 1, open_case)


def _parse_punct_operand(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    _kind, text = tokens[index]
    if text == "(":
        return _parse_paren_group(tokens, index + 1, open_case)
    if text in ("-", "+", "~"):
        return _parse_operand(tokens, index + 1, open_case)
    return -1


def _parse_identifier_suffix(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    while _is_punct(tokens, index, "."):
        if not _is_ident_token(tokens, index + 1):
            return -1
        index += 2
    if _is_punct(tokens, index, "("):
        return _parse_paren_group(tokens, index + 1, open_case)
    return index


def _parse_paren_group(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    if _is_punct(tokens, index, ")"):
        return index + 1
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


def _parse_type_name(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_ident_token(tokens, index):
        return -1
    index = _skip_qualified_words(tokens, index + 1)
    if index == -1:
        return -1
    index = _skip_type_arrays(tokens, index)
    if _is_punct(tokens, index, "("):
        return _parse_type_modifier(tokens, index + 1)
    return index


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


def _alias_tokens_tail_ok(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens) or tokens[index][0] not in ("word", "quoted"):
        return False
    if index + 1 == len(tokens):
        return True
    rest = tokens[index + 1]
    if rest in _TAIL_TERMINATORS:
        return True
    return rest[0] == "word" and rest[1] in _CLAUSE_TAIL_WORDS


def _alias_tail_ok(tail: str) -> bool:
    tokens = _tail_tokens(tail)
    if not tokens or tokens[0] != ("word", "as"):
        return False
    return _alias_tokens_tail_ok(tokens, 1)


def _tail_remainder_ok(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if index >= len(tokens):
        return True
    if _is_word(tokens, index, "as"):
        return _alias_tokens_tail_ok(tokens, index + 1)
    if tokens[index] in _TAIL_TERMINATORS:
        return True
    if not _is_word_token(tokens, index):
        return False
    return tokens[index][1] in _CLAUSE_TAIL_WORDS and index + 1 < len(tokens)


def _expression_tail_start(
    tokens: list[tuple[str, str]], open_case: int
) -> bool:
    kind, text = tokens[0]
    if kind == "punct":
        return text in _PUNCT_TAIL_STARTS
    if kind != "word":
        return False
    if text in _EXPRESSION_HEAD_WORDS:
        return True
    return open_case > 0 and text in _CASE_CONT_WORDS


def _operator_tail_status(tail: str, open_case: int = 0) -> bool | None:
    """True valid, False prose, None when parser exhaustion is indeterminate."""
    tokens = _tail_tokens(tail)
    if not tokens or not _expression_tail_start(tokens, open_case):
        return False
    try:
        index = _parse_tail_expression(tokens, 0, open_case)
    except RecursionError:
        # Indeterminate: keep as possible write evidence but never pin proof.
        return None
    return index != -1 and _tail_remainder_ok(tokens, index)


def _operator_tail_ok(tail: str, open_case: int = 0) -> bool:
    """True when a tail is write evidence (indeterminate fails closed)."""
    return _operator_tail_status(tail, open_case) is not False


def _case_delta(token: str) -> int:
    lowered = token.lower()
    if lowered == "case":
        return 1
    if lowered == "end":
        return -1
    return 0


def _open_case_depth(text: str, end: int) -> int:
    depth = 0
    for token in _TAIL_TOKEN.findall(text[:end]):
        depth = max(0, depth + _case_delta(token))
    return depth


def _single_word_alias(
    tokens: list[tuple[str, str]], select_head: bool
) -> bool:
    return (
        select_head
        and len(tokens) == 1
        and tokens[0][0] == "word"
        and tokens[0][1] not in _RESERVED_WORDS
    )


def _tail_fragment_status(
    stripped: str, select_head: bool, open_case: int
) -> bool | None:
    """Validate the text after a matched GUC call."""
    lowered = stripped.lower()
    if lowered.startswith((";", ",", ")")):
        return True
    if _CLAUSE_TAIL_RE.match(lowered):
        return True
    tokens = _tail_tokens(stripped)
    if tokens and tokens[0] == ("word", "as"):
        return _alias_tokens_tail_ok(tokens, 1)
    if _single_word_alias(tokens, select_head):
        return True
    return _operator_tail_status(stripped, open_case)


def _tail_fragment_ok(
    stripped: str, select_head: bool, open_case: int
) -> bool:
    """True when the tail is write evidence (indeterminate fails closed)."""
    return _tail_fragment_status(stripped, select_head, open_case) is not False
