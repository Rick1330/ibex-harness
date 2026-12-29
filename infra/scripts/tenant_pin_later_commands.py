#!/usr/bin/env python3
"""Validators for command-style statements after a semicolon."""

from __future__ import annotations

from tenant_pin_tail_expr import (
    _is_ident_token,
    _is_punct,
    _is_word,
    _parse_paren_group,
)
from tenant_pin_later_helpers import (
    _alias_ident_ok,
    _comma_list_end,
    _is_name_token,
    _matches_word_sequence,
    _qualified_name_end,
    _relation_target_end,
    _target_list_end,
    _word_in,
)

_KNOWN_SET_PARAMETERS = frozenset(
    {
        "search_path", "statement_timeout", "lock_timeout",
        "idle_in_transaction_session_timeout", "work_mem",
        "maintenance_work_mem", "effective_cache_size", "client_encoding",
        "application_name", "datestyle", "intervalstyle",
        "extra_float_digits", "default_transaction_isolation",
        "default_transaction_read_only", "default_transaction_deferrable",
        "session_replication_role", "synchronous_commit", "log_statement",
        "log_min_duration_statement", "timezone", "client_min_messages",
        "row_security", "default_tablespace", "temp_tablespaces",
        "bytea_output", "standard_conforming_strings",
        "escape_string_warning", "backslash_quote", "xmloption",
    }
)
_ISOLATION_SEQUENCES = (
    ("serializable",),
    ("read", "committed"),
    ("read", "uncommitted"),
    ("repeatable", "read"),
)
_TRUNCATE_DIRECT = frozenset({"cascade", "restrict"})
_TRUNCATE_IDENTITY = frozenset({"restart", "continue"})
_LOCK_MODE_SEQUENCES = (
    ("share", "row", "exclusive"),
    ("access", "exclusive"),
    ("access", "share"),
    ("row", "exclusive"),
    ("share", "update", "exclusive"),
    ("row", "share"),
    ("share",),
    ("exclusive",),
)
_DEFERRABLE_WORDS = frozenset({"deferrable", "not"})
_RESET_SCOPES = frozenset({"local", "session"})
_INTERVAL_FIELDS = frozenset(
    {
        "year", "years", "month", "months", "day", "days", "hour", "hours",
        "minute", "minutes", "second", "seconds",
    }
)
# Bare words that read as failure prose or statement keywords in an
# unqualified SET parameter name ("SET failed TO bar", "SET failed = bar") are
# not accepted; quoted names, known parameters, and qualified names remain
# valid. Values stay bounded single tokens, so "SET ... TO error" works.
_SET_PROSE_WORDS = frozenset(
    {
        "failed", "fail", "execute", "error", "invalid", "denied", "rejected",
        "unexpected", "select", "insert", "update", "delete", "from", "where",
        "and", "or",
    }
)


def _table_ok(tokens: list[tuple[str, str]]) -> bool:
    return (
        _relation_target_end(tokens, 1, allow_alias=False) == len(tokens)
    )


def _lock_mode_match_end(
    tokens: list[tuple[str, str]], index: int, sequence: tuple[str, ...]
) -> int:
    if not _matches_word_sequence(tokens, index, sequence):
        return -1
    cursor = index + len(sequence)
    if not _is_word(tokens, cursor, "mode"):
        return -1
    return cursor + 1


def _lock_mode_end(tokens: list[tuple[str, str]], index: int) -> int:
    for sequence in _LOCK_MODE_SEQUENCES:
        cursor = _lock_mode_match_end(tokens, index, sequence)
        if cursor != -1:
            return cursor
    return -1


def _lock_ok(tokens: list[tuple[str, str]]) -> bool:
    cursor = 2 if _is_word(tokens, 1, "table") else 1
    cursor = _target_list_end(tokens, cursor, allow_alias=False)
    if cursor == -1:
        return False
    if not _is_word(tokens, cursor, "in"):
        return cursor == len(tokens)
    cursor = _lock_mode_end(tokens, cursor + 1)
    if cursor == -1:
        return False
    if _is_word(tokens, cursor, "nowait"):
        cursor += 1
    return cursor == len(tokens)


def _truncate_identity_ok(
    tokens: list[tuple[str, str]], cursor: int
) -> bool:
    if not _word_in(tokens, cursor, _TRUNCATE_IDENTITY):
        return False
    return _is_word(tokens, cursor + 1, "identity")


def _truncate_trailer_end(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if _word_in(tokens, cursor, _TRUNCATE_DIRECT):
        return cursor + 1
    if _truncate_identity_ok(tokens, cursor):
        return cursor + 2
    return -1


def _truncate_trailers_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    while cursor < len(tokens):
        cursor = _truncate_trailer_end(tokens, cursor)
        if cursor == -1:
            return False
    return True


def _truncate_ok(tokens: list[tuple[str, str]]) -> bool:
    cursor = 2 if _is_word(tokens, 1, "table") else 1
    cursor = _target_list_end(tokens, cursor, allow_alias=False)
    if cursor == -1:
        return False
    return _truncate_trailers_ok(tokens, cursor)


def _call_ok(tokens: list[tuple[str, str]], open_case: int) -> bool:
    cursor = _qualified_name_end(tokens, 1)
    if cursor == -1:
        return False
    if not _is_punct(tokens, cursor, "("):
        return False
    return _parse_paren_group(tokens, cursor + 1, open_case) == len(tokens)


def _execute_ok(tokens: list[tuple[str, str]], open_case: int) -> bool:
    cursor = _qualified_name_end(tokens, 1)
    if cursor == -1:
        return False
    if _is_punct(tokens, cursor, "("):
        cursor = _parse_paren_group(tokens, cursor + 1, open_case)
    return cursor == len(tokens)


def _deallocate_ok(tokens: list[tuple[str, str]]) -> bool:
    cursor = 2 if _is_word(tokens, 1, "prepare") else 1
    return _qualified_name_end(tokens, cursor) == len(tokens)


def _analyze_target_end(
    tokens: list[tuple[str, str]], index: int, open_case: int
) -> int:
    cursor = _relation_target_end(tokens, index, allow_alias=False)
    if cursor == -1:
        return -1
    if not _is_punct(tokens, cursor, "("):
        return cursor
    return _parse_paren_group(tokens, cursor + 1, open_case)


def _analyze_ok(tokens: list[tuple[str, str]], open_case: int) -> bool:
    cursor = 2 if _is_word(tokens, 1, "verbose") else 1
    if cursor == len(tokens):
        return True

    def item_end(ts: list[tuple[str, str]], ix: int) -> int:
        return _analyze_target_end(ts, ix, open_case)

    return _comma_list_end(tokens, cursor, item_end) == len(tokens)


def _do_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) == 2:
        return tokens[1][0] == "string"
    if len(tokens) != 4:
        return False
    if _is_word(tokens, 1, "language"):
        return _is_name_token(tokens, 2) and tokens[3][0] == "string"
    if not _is_word(tokens, 2, "language"):
        return False
    return tokens[1][0] == "string" and _is_name_token(tokens, 3)


def _isolation_level_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if not _is_word(tokens, index, "isolation"):
        return -1
    if not _is_word(tokens, index + 1, "level"):
        return -1
    start = index + 2
    for sequence in _ISOLATION_SEQUENCES:
        if _matches_word_sequence(tokens, start, sequence):
            return start + len(sequence)
    return -1


def _read_mode_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "read"):
        return -1
    if _is_word(tokens, index + 1, "write"):
        return index + 2
    if _is_word(tokens, index + 1, "only"):
        return index + 2
    return -1


def _deferrable_mode_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if _is_word(tokens, index, "not"):
        if _is_word(tokens, index + 1, "deferrable"):
            return index + 2
        return -1
    if _is_word(tokens, index, "deferrable"):
        return index + 1
    return -1


def _snapshot_mode_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not _is_word(tokens, index, "snapshot"):
        return -1
    if index + 1 >= len(tokens):
        return -1
    if tokens[index + 1][0] != "string":
        return -1
    return index + 2


def _transaction_mode_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    if _is_word(tokens, index, "isolation"):
        return _isolation_level_end(tokens, index)
    if _is_word(tokens, index, "read"):
        return _read_mode_end(tokens, index)
    if _is_word(tokens, index, "snapshot"):
        return _snapshot_mode_end(tokens, index)
    if _word_in(tokens, index, _DEFERRABLE_WORDS):
        return _deferrable_mode_end(tokens, index)
    return -1


def _transaction_modes_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = _transaction_mode_end(tokens, index)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _transaction_mode_end(tokens, cursor + 1)
        if cursor == -1:
            return -1
    return cursor


def _transaction_modes_ok(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    return _transaction_modes_end(tokens, index) == len(tokens)


def _signed_number_end(tokens: list[tuple[str, str]], index: int) -> int:
    if not (_is_punct(tokens, index, "-") or _is_punct(tokens, index, "+")):
        return -1
    if index + 1 >= len(tokens):
        return -1
    if tokens[index + 1][0] != "number":
        return -1
    return index + 2


def _set_value_end(tokens: list[tuple[str, str]], index: int) -> int:
    if index >= len(tokens):
        return -1
    kind, _text = tokens[index]
    if kind in ("string", "number", "word", "quoted"):
        return index + 1
    return _signed_number_end(tokens, index)


def _single_value_after(tokens: list[tuple[str, str]], index: int) -> bool:
    return _set_value_end(tokens, index) == len(tokens)


def _set_values_end(tokens: list[tuple[str, str]], index: int) -> int:
    cursor = _set_value_end(tokens, index)
    if cursor == -1:
        return -1
    while _is_punct(tokens, cursor, ","):
        cursor = _set_value_end(tokens, cursor + 1)
        if cursor == -1:
            return -1
    return cursor


def _constraint_names_end(
    tokens: list[tuple[str, str]], cursor: int
) -> int:
    if cursor >= len(tokens):
        return -1
    if _is_word(tokens, cursor, "all"):
        return cursor + 1
    if not _alias_ident_ok(tokens[cursor]):
        return -1
    cursor += 1
    while _is_punct(tokens, cursor, ","):
        if not _alias_ident_ok(tokens[cursor + 1]):
            return -1
        cursor += 2
    return cursor


def _set_constraints_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    if not _is_word(tokens, cursor, "constraints"):
        return False
    end = _constraint_names_end(tokens, cursor + 1)
    if end == -1:
        return False
    if end != len(tokens) - 1:
        return False
    return _is_word(tokens, end, "deferred") or _is_word(tokens, end, "immediate")


def _set_names_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    if not _is_word(tokens, cursor, "names"):
        return False
    if cursor + 2 != len(tokens):
        return False
    return tokens[cursor + 1][0] == "string"


def _single_ident_after(tokens: list[tuple[str, str]], index: int) -> bool:
    return (
        index + 1 == len(tokens)
        and tokens[index][0] in ("word", "quoted", "string")
    )


def _set_role_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    if not _is_word(tokens, cursor, "role"):
        return False
    return _single_ident_after(tokens, cursor + 1)


def _is_sign_token(tokens: list[tuple[str, str]], index: int) -> bool:
    if _is_punct(tokens, index, "-"):
        return True
    return _is_punct(tokens, index, "+")


def _interval_value_end(
    tokens: list[tuple[str, str]], index: int
) -> int:
    cursor = index + 1
    if _is_sign_token(tokens, cursor):
        cursor += 1
    if cursor >= len(tokens):
        return -1
    if tokens[cursor][0] not in ("string", "number"):
        return -1
    return cursor + 1


def _interval_field_pair_ok(
    tokens: list[tuple[str, str]], index: int
) -> bool:
    if not _word_in(tokens, index, _INTERVAL_FIELDS):
        return False
    if index + 1 == len(tokens):
        return True
    if not _is_word(tokens, index + 1, "to"):
        return False
    if index + 3 != len(tokens):
        return False
    return _word_in(tokens, index + 2, _INTERVAL_FIELDS)


def _time_zone_value_ok(tokens: list[tuple[str, str]], index: int) -> bool:
    if not _is_word(tokens, index, "interval"):
        return _single_value_after(tokens, index)
    value_end = _interval_value_end(tokens, index)
    if value_end == -1:
        return False
    if value_end == len(tokens):
        return True
    return _interval_field_pair_ok(tokens, value_end)


def _set_time_zone_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    if not _is_word(tokens, cursor, "time"):
        return False
    if not _is_word(tokens, cursor + 1, "zone"):
        return False
    return _time_zone_value_ok(tokens, cursor + 2)


def _set_transaction_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    if not _is_word(tokens, cursor, "transaction"):
        return False
    return _transaction_modes_ok(tokens, cursor + 1)


def _set_parameter_to_ok(
    tokens: list[tuple[str, str]], start: int, end: int
) -> bool:
    if start >= end:
        return False
    token = tokens[start]
    if token[0] == "quoted":
        return True
    if token[0] != "word":
        return False
    if end > start + 1:
        return True
    return token[1] not in _SET_PROSE_WORDS


def _set_generic_ok(tokens: list[tuple[str, str]], cursor: int) -> bool:
    start = cursor
    cursor = _qualified_name_end(tokens, cursor)
    if cursor == -1:
        return False
    if not _set_parameter_to_ok(tokens, start, cursor):
        return False
    if _is_punct(tokens, cursor, "="):
        return _set_values_end(tokens, cursor + 1) == len(tokens)
    if not _is_word(tokens, cursor, "to"):
        return False
    return _set_values_end(tokens, cursor + 1) == len(tokens)


def _set_session_special_ok(
    tokens: list[tuple[str, str]], cursor: int
) -> bool:
    if _is_word(tokens, cursor + 1, "authorization"):
        return _single_ident_after(tokens, cursor + 2)
    if not _is_word(tokens, cursor + 2, "as"):
        return False
    if not _is_word(tokens, cursor + 3, "transaction"):
        return False
    return _transaction_modes_ok(tokens, cursor + 4)


def _set_session_special_start(tokens: list[tuple[str, str]]) -> bool:
    if not _is_word(tokens, 1, "session"):
        return False
    if _is_word(tokens, 2, "authorization"):
        return True
    return _is_word(tokens, 2, "characteristics")


def _set_ok(tokens: list[tuple[str, str]]) -> bool:
    if _set_session_special_start(tokens):
        return _set_session_special_ok(tokens, 1)
    cursor = 2 if _is_word(tokens, 1, "local") or _is_word(tokens, 1, "session") else 1
    return any(handler(tokens, cursor) for handler in _SET_FORM_HANDLERS)


def _reset_special_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) != 3:
        return False
    if _is_word(tokens, 1, "time"):
        return _is_word(tokens, 2, "zone")
    if _is_word(tokens, 1, "session"):
        return _is_word(tokens, 2, "authorization")
    return False


def _reset_scoped_parameter_ok(
    tokens: list[tuple[str, str]], cursor: int
) -> bool:
    if cursor >= len(tokens):
        return False
    end = _qualified_name_end(tokens, cursor)
    if end != len(tokens):
        return False
    if end > cursor + 1:
        return True
    token = tokens[cursor]
    if token[0] == "quoted":
        return True
    return _word_in(tokens, cursor, _KNOWN_SET_PARAMETERS)


def _reset_ok(tokens: list[tuple[str, str]]) -> bool:
    if _reset_special_ok(tokens):
        return True
    if _word_in(tokens, 1, _RESET_SCOPES):
        return _reset_scoped_parameter_ok(tokens, 2)
    return _qualified_name_end(tokens, 1) == len(tokens)


def _begin_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) == 1:
        return True
    cursor = 1
    if _is_word(tokens, 1, "work") or _is_word(tokens, 1, "transaction"):
        if len(tokens) == 2:
            return True
        cursor = 2
    return _transaction_modes_ok(tokens, cursor)


def _tx_tail_start(tokens: list[tuple[str, str]]) -> int:
    if _is_word(tokens, 1, "work") or _is_word(tokens, 1, "transaction"):
        return 2
    return 1


def _tx_prepared_ok(tokens: list[tuple[str, str]], start: int) -> bool:
    if start + 1 >= len(tokens):
        return False
    if not _is_word(tokens, start, "prepared"):
        return False
    return start + 2 == len(tokens) and tokens[start + 1][0] == "string"


def _tx_chain_ok(tokens: list[tuple[str, str]], start: int) -> bool:
    if not _is_word(tokens, start, "and"):
        return False
    remaining = len(tokens) - start
    if remaining == 2:
        return _is_word(tokens, start + 1, "chain")
    if remaining != 3:
        return False
    if not _is_word(tokens, start + 1, "no"):
        return False
    return _is_word(tokens, start + 2, "chain")


def _start_ok(tokens: list[tuple[str, str]]) -> bool:
    if not _is_word(tokens, 1, "transaction"):
        return False
    return _begin_ok(tokens)


def _tx_rollback_to_ok(tokens: list[tuple[str, str]], start: int) -> bool:
    if tokens[0][1] not in ("rollback", "abort"):
        return False
    if not _is_word(tokens, start, "to"):
        return False
    remaining = len(tokens) - start
    if remaining == 2:
        return _is_ident_token(tokens, start + 1)
    if remaining != 3:
        return False
    if not _is_word(tokens, start + 1, "savepoint"):
        return False
    return _is_ident_token(tokens, start + 2)


def _tx_end_ok(tokens: list[tuple[str, str]]) -> bool:
    if len(tokens) == 1:
        return True
    start = _tx_tail_start(tokens)
    if start == len(tokens):
        return True
    return any(handler(tokens, start) for handler in _TX_END_HANDLERS)


def _savepoint_release_ok(tokens: list[tuple[str, str]]) -> bool:
    if _is_word(tokens, 0, "savepoint"):
        return len(tokens) == 2 and _is_ident_token(tokens, 1)
    if len(tokens) == 2:
        return _is_ident_token(tokens, 1)
    if len(tokens) != 3:
        return False
    if not _is_word(tokens, 1, "savepoint"):
        return False
    return _is_ident_token(tokens, 2)


_SET_FORM_HANDLERS = (
    _set_role_ok,
    _set_time_zone_ok,
    _set_transaction_ok,
    _set_constraints_ok,
    _set_names_ok,
    _set_generic_ok,
)
_TX_END_HANDLERS = (
    _tx_prepared_ok,
    _tx_chain_ok,
    _tx_rollback_to_ok,
)

COMMAND_PLAIN_HANDLERS = {
    "table": _table_ok,
    "lock": _lock_ok,
    "truncate": _truncate_ok,
    "deallocate": _deallocate_ok,
    "do": _do_ok,
    "set": _set_ok,
    "reset": _reset_ok,
    "begin": _begin_ok,
    "start": _start_ok,
    "commit": _tx_end_ok,
    "end": _tx_end_ok,
    "rollback": _tx_end_ok,
    "abort": _tx_end_ok,
    "savepoint": _savepoint_release_ok,
    "release": _savepoint_release_ok,
}
COMMAND_CONTEXT_HANDLERS = {
    "analyze": _analyze_ok,
    "call": _call_ok,
    "execute": _execute_ok,
}
