#!/usr/bin/env python3
"""SQL table-reference detection for ``check-tenant-pin.py``.

The tokenizer treats quoted SQL strings and comments as opaque and decodes
PostgreSQL ``U&`` identifiers before a bounded parser collects qualified tenant
table references from ``FROM``/``JOIN``/``USING``, DML, ``COPY``, ``LOCK TABLE``,
standalone and query-source ``TABLE``, and ``TRUNCATE`` forms.
"""

from __future__ import annotations

import re

from tenant_pin_literals import _unicode_quoted_value
from tenant_pin_table_context import _table_command_context, build_scan_context

_TENANT_SCHEMAS = frozenset({"ibex_core", "ibex_billing"})
_SQL_TOKEN_PATTERNS = (
    ("space", re.compile(r"\s+")),
    ("estring", re.compile(r"[eE]'(?:[^'\\]|\\.|'')*'")),
    ("string", re.compile(r"'(?:[^']|'')*'")),
    ("quoted", re.compile(r'(?:[uU]&\s*)?\\?"(?:[^"\\]|""|\\(?!"))*\\?"')),
    ("word", re.compile(r"[^\W\d][\w$]*")),
)
_DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_SQL_PUNCT = frozenset("(),.*;")
_SQL_QUERY_STARTS = frozenset({"select", "with", "values"})
_FROM_TERMINATORS = frozenset(
    {
        "where", "group", "order", "having", "limit", "offset",
        "union", "except", "intersect", "returning", "window", "for",
    }
)
_TABLE_START_KEYWORDS = frozenset(
    {
        "union", "all", "distinct", "except", "intersect", "with",
        "from", "explain", "as", "for",
    }
)


def _single_quoted_value(quoted: str) -> str | None:
    """The contents of a single-quoted SQL literal, or None when malformed."""
    if len(quoted) < 3:
        return None
    if quoted[0] != "'" or quoted[-1] != "'":
        return None
    return quoted[1:-1].replace("''", "'")


def _is_uescape_token(raw: list[tuple[str, str]], index: int) -> bool:
    if index >= len(raw):
        return False
    kind, word = raw[index]
    if kind != "word":
        return False
    return word.lower() == "uescape"


def _unicode_escape_clause(
    raw: list[tuple[str, str]], index: int
) -> tuple[str, int]:
    """Return (escape char, tokens consumed) for a following UESCAPE clause."""
    if not _is_uescape_token(raw, index):
        return "\\", 0
    if index + 1 >= len(raw):
        return "\\", 0
    next_kind, quoted = raw[index + 1]
    if next_kind != "string":
        return "\\", 0
    value = _single_quoted_value(quoted)
    if value is None:
        return "\\", 0
    if len(value) != 1:
        return "\\", 0
    return value, 2


def _block_comment_end(sql: str, index: int) -> int:
    """Offset just past the matching ``*/``; PostgreSQL block comments nest."""
    depth = 1
    cursor = index + 2
    while cursor < len(sql) and depth:
        if sql.startswith("/*", cursor):
            depth += 1
            cursor += 2
        elif sql.startswith("*/", cursor):
            depth -= 1
            cursor += 2
        else:
            cursor += 1
    return cursor


def _dollar_quote_end(sql: str, index: int) -> int | None:
    """Offset just past a ``$tag$...$tag$`` string, or None when not one."""
    opener = _DOLLAR_TAG.match(sql, index)
    if opener is None:
        return None
    tag = opener.group()
    close = sql.find(tag, opener.end())
    return len(sql) if close == -1 else close + len(tag)


def _comment_end(sql: str, index: int) -> int | None:
    """End offset of the SQL comment at ``index``, or None when not one."""
    if sql.startswith("--", index):
        end = sql.find("\n", index)
        return len(sql) if end == -1 else end
    if sql.startswith("/*", index):
        return _block_comment_end(sql, index)
    return None


def _comment_or_dollar_string(
    sql: str, index: int
) -> tuple[str, str, int] | None:
    comment_end = _comment_end(sql, index)
    if comment_end is not None:
        return "comment", sql[index:comment_end], comment_end
    if sql[index] != "$":
        return None
    dollar_end = _dollar_quote_end(sql, index)
    if dollar_end is None:
        return None
    return "string", sql[index:dollar_end], dollar_end


def _next_raw_sql_token(
    sql: str, index: int
) -> tuple[str, str, int]:
    special = _comment_or_dollar_string(sql, index)
    if special is not None:
        return special
    for kind, pattern in _SQL_TOKEN_PATTERNS:
        match = pattern.match(sql, index)
        if match is not None:
            return kind, match.group(), match.end()
    if sql[index] in _SQL_PUNCT:
        return "punct", sql[index], index + 1
    return "other", sql[index], index + 1


def _raw_sql_tokens(sql: str) -> list[tuple[str, str]]:
    raw: list[tuple[str, str]] = []
    index = 0
    while index < len(sql):
        kind, text, index = _next_raw_sql_token(sql, index)
        if kind not in ("space", "comment"):
            raw.append((kind, text))
    return raw


def _sql_tokens(sql: str) -> list[tuple[str, str]]:
    """Tokenise one SQL literal, dropping whitespace and SQL comments."""
    raw = _raw_sql_tokens(sql)
    tokens: list[tuple[str, str]] = []
    index = 0
    while index < len(raw):
        kind, text = raw[index]
        if kind != "quoted" or text[:2].lower() != "u&":
            tokens.append((kind, text))
            index += 1
            continue
        escape_char, consumed = _unicode_escape_clause(raw, index + 1)
        decoded = _unicode_quoted_value(text, escape_char)
        tokens.append(("quoted", '"' + decoded.replace('"', '""') + '"'))
        index += 1 + consumed
    return tokens


def _token_depths(tokens: list[tuple[str, str]]) -> list[int]:
    """Parenthesis depth of each token, recorded before any closing ``)``."""
    depths: list[int] = []
    depth = 0
    for kind, text in tokens:
        depths.append(depth)
        if kind == "punct" and text == "(":
            depth += 1
        elif kind == "punct" and text == ")":
            depth = max(0, depth - 1)
    return depths


def _is_word(tokens: list[tuple[str, str]], index: int, word: str) -> bool:
    return (
        0 <= index < len(tokens)
        and tokens[index][0] == "word"
        and tokens[index][1].lower() == word
    )


def _is_punct(tokens: list[tuple[str, str]], index: int, value: str) -> bool:
    return (
        0 <= index < len(tokens)
        and tokens[index][0] == "punct"
        and tokens[index][1] == value
    )


def _is_identifier_token(tokens: list[tuple[str, str]], index: int) -> bool:
    if not 0 <= index < len(tokens):
        return False
    return tokens[index][0] in ("word", "quoted")


def _ident_value(kind: str, text: str) -> str:
    """Unquote a SQL identifier token, preserving quoted spelling/case."""
    if kind != "quoted":
        return text
    value = text
    if value.startswith('\\"'):
        value = value[2:]
    elif value.startswith('"'):
        value = value[1:]
    if value.endswith('\\"'):
        value = value[:-2]
    elif value.endswith('"'):
        value = value[:-1]
    return value.replace('""', '"').replace('\\"', '"')


def _has_qualified_continuation(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if not _is_punct(tokens, index, "."):
        return False
    return _is_identifier_token(tokens, index + 1)


def _qualified_parts(
    tokens: list[tuple[str, str]], index: int
) -> tuple[list[tuple[str, bool]] | None, int]:
    """Parse ``identifier(.identifier)*`` as ``(spelling, is_quoted)`` parts."""
    parts: list[tuple[str, bool]] = []
    while True:
        if not _is_identifier_token(tokens, index):
            return None, index
        kind, text = tokens[index]
        parts.append((_ident_value(kind, text), kind == "quoted"))
        index += 1
        if not _has_qualified_continuation(tokens, index):
            return parts, index
        index += 1


def _tenant_table(parts: list[tuple[str, bool]]) -> str | None:
    """The canonical tenant table named by a qualified identifier, if any."""
    if len(parts) < 2:
        return None
    schema_value, schema_quoted = parts[-2]
    schema = schema_value if schema_quoted else schema_value.lower()
    if schema not in _TENANT_SCHEMAS:
        return None
    table_value, table_quoted = parts[-1]
    table = table_value if table_quoted else table_value.lower()
    return f"{schema}.{table}"


def _is_query_start(tokens: list[tuple[str, str]], index: int) -> bool:
    return (
        index < len(tokens)
        and tokens[index][0] == "word"
        and tokens[index][1].lower() in _SQL_QUERY_STARTS
    )


def _is_table_name_token(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_identifier_token(tokens, index):
        return False
    return not _is_query_start(tokens, index)


def _parse_table_ref(
    tokens: list[tuple[str, str]], index: int
) -> tuple[str | None, int]:
    """Parse an optional ``ONLY ((name))`` table reference and return its tenant name."""
    start = index
    while True:
        if _is_word(tokens, index, "only"):
            index += 1
            continue
        if _is_punct(tokens, index, "("):
            index += 1
            continue
        break
    if not _is_table_name_token(tokens, index):
        return None, start
    parts, after = _qualified_parts(tokens, index)
    if parts is None:
        return None, start
    return _tenant_table(parts), after


def _append_table_ref(
    tokens: list[tuple[str, str]], index: int, names: list[str]
) -> None:
    name, after = _parse_table_ref(tokens, index)
    if name is None:
        return
    if _is_punct(tokens, after, "("):
        return
    names.append(name)


def _ends_from_clause(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    base: int,
) -> bool:
    if depths[index] != base:
        return False
    kind, text = tokens[index]
    if (kind, text) == ("punct", ";"):
        return True
    return kind == "word" and text.lower() in _FROM_TERMINATORS


def _is_base_comma(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    base: int,
) -> bool:
    if depths[index] != base:
        return False
    if tokens[index][0] != "punct":
        return False
    return tokens[index][1] == ","


def _collect_from_clause(
    tokens: list[tuple[str, str]],
    depths: list[int],
    keyword_index: int,
    names: list[str],
) -> None:
    """Collect the first table and comma-separated tables in one FROM/USING clause."""
    base = depths[keyword_index]
    _append_table_ref(tokens, keyword_index + 1, names)
    index = keyword_index + 1
    while index < len(tokens):
        if depths[index] < base:
            break
        if _ends_from_clause(tokens, depths, index, base):
            break
        if _is_base_comma(tokens, depths, index, base):
            _append_table_ref(tokens, index + 1, names)
        index += 1


def _skip_target_suffix(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if _is_punct(tokens, index, ")"):
        index += 1
    if _is_punct(tokens, index, "*"):
        index += 1
    return index


def _collect_target_list(
    tokens: list[tuple[str, str]],
    start: int,
    names: list[str],
    *,
    table_keyword: bool,
) -> None:
    """Collect tenant tables from a comma-separated target list."""
    index = start
    if table_keyword and _is_word(tokens, index, "table"):
        index += 1
    while index < len(tokens):
        name, after = _parse_table_ref(tokens, index)
        if (after, name) == (index, None):
            break
        if name is not None:
            names.append(name)
        index = _skip_target_suffix(tokens, after)
        if not _is_punct(tokens, index, ","):
            break
        index += 1


def _collect_truncate(
    tokens: list[tuple[str, str]], truncate_index: int, names: list[str]
) -> None:
    """Collect tenant tables from a TRUNCATE [TABLE] [ONLY] target list."""
    _collect_target_list(tokens, truncate_index + 1, names, table_keyword=True)


def _collect_statement_table(
    tokens: list[tuple[str, str]], index: int, names: list[str]
) -> None:
    name, _ = _parse_table_ref(tokens, index)
    if name is not None:
        names.append(name)


_COMMAND_PUNCT = frozenset({";", "(", ")"})


def _previous_allows(
    tokens: list[tuple[str, str]],
    index: int,
    punct: frozenset[str],
    words: frozenset[str],
) -> bool:
    if index == 0:
        return True
    kind, text = tokens[index - 1]
    if kind == "punct":
        return text in punct
    if kind != "word":
        return False
    return text.lower() in words


def _table_command_at_start(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> bool:
    direct_allowed = _previous_allows(
        tokens, index, _COMMAND_PUNCT, _TABLE_START_KEYWORDS
    )
    return _table_command_context(tokens, depths, index, direct_allowed)


def _statement_command_at_start(
    tokens: list[tuple[str, str]],
    _depths: list[int],
    index: int,
) -> bool:
    if index == 0:
        return True
    return tokens[index - 1] == ("punct", ";")


_FROM_CONTEXT_KEYWORDS = frozenset(
    {"select", "delete", "update", "values", "union", "except", "intersect", "with"}
)
_USING_CONTEXT_KEYWORDS = frozenset({"delete", "merge", "join"})


def _segment_tokens_before(
    tokens: list[tuple[str, str]], depths: list[int], index: int
) -> list[tuple[str, str]]:
    base = depths[index]
    start = index - 1
    while start >= 0 and depths[start] >= base:
        start -= 1
    return [
        tokens[pos]
        for pos in range(index - 1, start, -1)
        if depths[pos] == base
    ]


def _is_keyword_token(
    token: tuple[str, str], keywords: frozenset[str]
) -> bool:
    kind, text = token
    if kind != "word":
        return False
    return text.lower() in keywords


def _has_keyword_before(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    keywords: frozenset[str],
) -> bool:
    before = _segment_tokens_before(tokens, depths, index)
    stop = next(
        (pos for pos, token in enumerate(before) if token == ("punct", ";")),
        len(before),
    )
    return any(_is_keyword_token(token, keywords) for token in before[:stop])


def _handle_from(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    names: list[str],
) -> None:
    if _has_keyword_before(tokens, depths, index, _FROM_CONTEXT_KEYWORDS):
        _collect_from_clause(tokens, depths, index, names)


def _handle_using(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    names: list[str],
) -> None:
    if _has_keyword_before(tokens, depths, index, _USING_CONTEXT_KEYWORDS):
        _collect_from_clause(tokens, depths, index, names)


_JOIN_CLAUSE_WORDS = frozenset(
    {
        "from", "select", "where", "union", "except", "intersect",
        "returning", "values", "update", "insert", "delete", "merge",
    }
)


def _step_enclosing_paren(kind: str, text: str, skipped: int) -> int:
    """Update the skipped-parenthesis counter on a reversed token."""
    if kind != "punct":
        return skipped
    if text == ")":
        return skipped + 1
    if text == "(" and skipped:
        return skipped - 1
    return skipped


def _is_qualified_part(tokens: list[tuple[str, str]], index: int) -> bool:
    """True when the token at ``index`` is a qualified-name component."""
    before = tokens[index - 1] if index > 0 else None
    after = tokens[index + 1] if index + 1 < len(tokens) else None
    return ("punct", ".") in (before, after)


def _enclosing_clause_word(
    tokens: list[tuple[str, str]], cursor: int, skipped: int
) -> str | None:
    """Lower-case clause keyword when the token is one seen outside parens."""
    kind, text = tokens[cursor]
    if skipped or kind != "word":
        return None
    lowered = text.lower()
    if lowered not in _JOIN_CLAUSE_WORDS or _is_qualified_part(tokens, cursor):
        return None
    return lowered


def _enclosing_stop(kind: str, text: str, skipped: int) -> bool:
    """True at a statement boundary that is not inside a skipped group."""
    return kind == "punct" and text == ";" and not skipped


def _scan_enclosing_keyword(
    tokens: list[tuple[str, str]], index: int
) -> str | None:
    """Nearest governing clause keyword before ``index``, skipping subqueries."""
    skipped = 0
    for cursor in range(index - 1, -1, -1):
        kind, text = tokens[cursor]
        if _enclosing_stop(kind, text, skipped):
            return ""
        word = _enclosing_clause_word(tokens, cursor, skipped)
        if word is not None:
            return word
        skipped = _step_enclosing_paren(kind, text, skipped)
    return None


def _has_enclosing_from(tokens: list[tuple[str, str]], index: int) -> bool:
    """True when the nearest governing clause keyword before ``index`` is FROM.

    Parentheses that opened before ``index`` (a joined-table group such as
    ``FROM (a JOIN b)``) are crossed, while a closed parenthesized group before
    the join (a subquery ``FROM (SELECT 1) s JOIN b``) is skipped so its inner
    clause keywords cannot decide the outer join's context.
    """
    return _scan_enclosing_keyword(tokens, index) == "from"


def _handle_join(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    names: list[str],
) -> None:
    if _has_enclosing_from(tokens, index):
        _append_table_ref(tokens, index + 1, names)


_UPDATE_PREFIX_KEYWORDS = frozenset(
    {"explain", "analyze", "verbose", "as", "for", "with", "update"}
)


def _update_context(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
) -> bool:
    if _previous_allows(tokens, index, _COMMAND_PUNCT, _UPDATE_PREFIX_KEYWORDS):
        return True
    return _has_keyword_before(tokens, depths, index, frozenset({"with"}))


def _guarded_table_handler(
    spec: tuple[str | None, int, bool, object],
):
    keyword, offset, paren_guard, context = spec

    def handler(
        tokens: list[tuple[str, str]],
        depths: list[int],
        index: int,
        names: list[str],
    ) -> None:
        if keyword is not None and not _is_word(tokens, index + 1, keyword):
            return
        if paren_guard and _is_punct(tokens, index + 1, "("):
            return
        if context is not None and not context(tokens, depths, index):
            return
        _collect_statement_table(tokens, index + offset, names)

    return handler


def _handle_truncate(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    names: list[str],
) -> None:
    if _statement_command_at_start(tokens, depths, index):
        _collect_truncate(tokens, index, names)


def _handle_lock(
    tokens: list[tuple[str, str]],
    depths: list[int],
    index: int,
    names: list[str],
) -> None:
    if _statement_command_at_start(tokens, depths, index):
        _collect_target_list(tokens, index + 1, names, table_keyword=True)


_SQL_TABLE_HANDLERS = {
    "from": _handle_from,
    "join": _handle_join,
    "insert": _guarded_table_handler(("into", 2, False, None)),
    "merge": _guarded_table_handler(("into", 2, False, None)),
    "using": _handle_using,
    "copy": _guarded_table_handler((None, 1, False, _statement_command_at_start)),
    "update": _guarded_table_handler((None, 1, True, _update_context)),
    "truncate": _handle_truncate,
    "lock": _handle_lock,
    "table": _guarded_table_handler((None, 1, False, _table_command_at_start)),
}


def _collect_literal_tables(
    tokens: list[tuple[str, str]], depths: list[int], names: list[str]
) -> None:
    context = build_scan_context(tokens, depths)
    for index, (kind, text) in enumerate(tokens):
        if kind != "word":
            continue
        handler = _SQL_TABLE_HANDLERS.get(text.lower())
        if handler is not None:
            handler(tokens, context, index, names)


def _tenant_table_refs(read_text: str) -> list[str]:
    """Canonical ``schema.table`` names reached by a unit's SQL literals."""
    names: list[str] = []
    for literal in read_text.split("\x00"):
        tokens = _sql_tokens(literal)
        _collect_literal_tables(tokens, _token_depths(tokens), names)
    return list(dict.fromkeys(names))
