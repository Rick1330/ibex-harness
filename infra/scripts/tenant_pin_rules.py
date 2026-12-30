#!/usr/bin/env python3
"""Go rule predicates for ``check-tenant-pin.py``.

The guard is split by responsibility. ``check-tenant-pin.py`` holds the CLI, the
hand-asserted allowlist, the file selection, and the Go parser that turns a file
into units; this module holds the detection rules those units are judged by:

* what counts as a pin (``pgtenant.PinOrg``, the package wrapper, or both
  ``SET LOCAL ROLE ibex_app`` and the org GUC);
* what counts as a tenant read or write, and the package consts resolved into
  the SQL argument of an ``Exec*``/``Query*`` call;
* which shapes are exempt because the caller is assumed to have pinned, and the
  in-file caller-graph builders that assumption is checked against.

Nothing here performs I/O or reporting, and the allowlist arrives as a
parameter, so this module does not import the guard and cannot cycle with it.

Stdlib only. Imported by ``check-tenant-pin.py`` from the same directory.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tenant_pin_lexer import _blank
from tenant_pin_literals import _string_literal_value
from tenant_pin_consts import _resolved_consts
from tenant_pin_callgraph import _called_names
from tenant_pin_helper_scope import HelperScope
from tenant_pin_locals import _local_binding_in_scope
from tenant_pin_scope import UnitScope, _call_site_scope, _unit_scope
from tenant_pin_txexempt import (  # noqa: F401 - re-exported for callers
    _own_tx_field_used,
    _struct_tx_exempt,
    _tx_conduit,
)
from tenant_pin_txscope import _OwnTexts
from tenant_pin_sql import _tenant_table_refs
from tenant_pin_sqlscan import (
    _opaque_sql_end,
    _search_inside_sql_quotes,
    _search_outside_sql_quotes,
    _statement_groups_balanced,
    _statement_text,
    _strip_comments,
)
from tenant_pin_prefix import _guc_call_has_sql_prefix  # noqa: E402
from tenant_pin_guc_statements import (  # noqa: E402
    _call_tail,
    _copy_statement_tail_status,
    _is_copy_statement,
    _statement_first_word,
    _statement_select_head,
)
from tenant_pin_later_merge import _wrapper_literal_status  # noqa: E402
from tenant_pin_tail import _open_case_depth, _tail_fragment_status  # noqa: E402


# A GUC-name string argument: plain, E-string, U& string, or dollar-quoted.
# The GUC name content stays case-insensitive, as it was before.
_GUC_NAME_BODY = r"(?i:app\.current_org_id)"
_GUC_NAME_ARG = (
    rf"(?:[eE]?'{_GUC_NAME_BODY}'|[uU]&'{_GUC_NAME_BODY}'"
    rf"|\$\${_GUC_NAME_BODY}\$\$)"
)
# A ``set_config`` callable: optional ``pg_catalog`` schema prefix. Unquoted
# identifiers fold to lowercase in SQL, so they match case-insensitively; a
# quoted identifier preserves case, so only exact lowercase is recognised
# (``"SET_CONFIG"`` is a different function).
_PG_CATALOG_PART = r'(?:(?-i:"pg_catalog")|(?i:pg_catalog))'
_SET_CONFIG_PART = r'(?:(?-i:"set_config")|(?i:set_config))'
_SET_CONFIG_CALL = (
    rf"(?:{_PG_CATALOG_PART}\s*\.\s*)?{_SET_CONFIG_PART}\s*\(\s*"
)
# Bounded SET value: quoted string/identifier, bind parameter, signed/number,
# or a single bare word (including DEFAULT/error). Multi-word prose and extra
# expression tails are rejected by the SET-tail check.
_SET_LOCAL_VALUE = (
    r"(?:'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|\$\d+"
    r"|[-+]?\d+(?:\.\d+)?|[A-Za-z_]\w*)"
)
_SET_LOCAL_CLAUSE = (
    rf"(?i:SET)\s+(?:(?i:LOCAL)\s+|(?i:SESSION)\s+)?{_GUC_NAME_BODY}"
    rf"\s*=\s*{_SET_LOCAL_VALUE}"
)
_SET_CONFIG_GUC = re.compile(
    rf"(?<![\w.])(?:{_SET_CONFIG_CALL}{_GUC_NAME_ARG})"
)
_SET_LOCAL_GUC = re.compile(rf"(?<![\w.]){_SET_LOCAL_CLAUSE}")
GUC_WRITE = re.compile(
    rf"(?<![\w.])(?:{_SET_CONFIG_CALL}{_GUC_NAME_ARG}|{_SET_LOCAL_CLAUSE})"
)


# A literal is a GUC write only when it opens as SQL and the call is not
# followed by prose. The statement test is deliberately linear: the call itself
# is checked separately, and the tail is inspected with a small scanner.
_QUERY_STARTER_ALTERNATIVES = r"SELECT\b|WITH\b|VALUES\s*\(|TABLE\b"
_QUERY_STARTER_PATTERN = r"(?:" + _QUERY_STARTER_ALTERNATIVES + r")"
_GROUPED_QUERY_STARTER_PATTERN = r"(?:\(\s*)*" + _QUERY_STARTER_PATTERN
_CREATE_TABLE_PATTERN = (
    r"CREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?"
    r"(?:(?:TEMP(?:ORARY)?|UNLOGGED)\s+)?TABLE\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?:\"[^\"]+\"|[^\W\d]\w*)"
    r"(?:\s*\.\s*(?:\"[^\"]+\"|[^\W\d]\w*))?"
)
_PREPARE_AS_SELECT_PATTERN = (
    r"PREPARE\s+(?:\"[^\"]+\"|[^\W\d]\w*)"
    r"(?:\s*\((?:[^()]|\([^()]*\))*\))?\s+AS\s+"
    + _GROUPED_QUERY_STARTER_PATTERN
)
_PREPARE_AS_MERGE_PATTERN = (
    r"PREPARE\s+(?:\"[^\"]+\"|[^\W\d]\w*)"
    r"(?:\s*\((?:[^()]|\([^()]*\))*\))?\s+AS\s+(?:\(\s*)*MERGE\s+INTO\b"
)
_DECLARE_CURSOR_PATTERN = (
    r"DECLARE\s+(?:\"[^\"]+\"|[^\W\d]\w*)\s+"
    r"(?:(?:BINARY|ASENSITIVE|INSENSITIVE|SCROLL|NO)\s+)*"
    r"CURSOR\s+(?:(?:WITH|WITHOUT)\s+HOLD\s+)?FOR\s+"
    + _GROUPED_QUERY_STARTER_PATTERN
)
_COPY_QUERY_PATTERN = (
    r"COPY\s*\(\s*(?:\(\s*)*"
    r"(?:" + _QUERY_STARTER_ALTERNATIVES + r"|MERGE\s+INTO\b|"
    r"INSERT\s+INTO\b)"
)
GUC_WRITE_STATEMENT = re.compile(
    r"(?is)^\s*(?:;\s*)*(?:"
    r"SELECT\b|"
    r"WITH\s+(?:RECURSIVE\s+)?(?:\"[^\"]+\"|[^\W\d]\w*)"
    r"(?:\s*\([^)]*\))?\s+AS\s+(?:(?:NOT\s+)?MATERIALIZED\s+)?\(|"
    r"VALUES\s*\(|"
    r"SET\s+(?:LOCAL\s+|SESSION\s+)?(?:app\.current_org_id|\"app\.current_org_id\")\s*=|"
    r"(?:INSERT|UPDATE|DELETE|EXPLAIN)\b|"
    r"MERGE\s+INTO\b|"
    rf"{_SET_CONFIG_CALL}|"
    rf"{_CREATE_TABLE_PATTERN}|"
    rf"{_COPY_QUERY_PATTERN}|"
    rf"{_PREPARE_AS_SELECT_PATTERN}|"
    rf"{_PREPARE_AS_MERGE_PATTERN}|"
    rf"{_DECLARE_CURSOR_PATTERN}|"
    r"(?:\(\s*)+"
    + _QUERY_STARTER_PATTERN
    + r")"
)
# Only ibex_app enforces the RLS policies. ibex_service and the other capability
# roles can bypass them, so a SET LOCAL ROLE for any other role is not a pin.
ROLE_PIN = re.compile(r"SET\s+LOCAL\s+ROLE\s+ibex_app\b", re.IGNORECASE)
PIN_ROLE_STATEMENT = re.compile(
    r"(?is)(?:^|\x00)[;\s]*SET\s+LOCAL\s+ROLE\s+ibex_app\b"
)
# ``pgtenant.PinOrg`` pins only when it is *called*. A discarded function
# value (``_ = pgtenant.PinOrg``) or a bare reference is not a pin, so the call
# must open an argument list with at least one non-empty argument.
PIN_ORG = re.compile(
    r"(?<![\w.])pgtenant\.PinOrg\s*\(\s*[^)\s]"
)
# The package-local wrappers around pgtenant.PinOrg. A call to one pins the
# transaction exactly as the direct call does; listing them keeps the few
# packages that wrap the pin from needing a separate allowlist entry. A
# selector call such as ``other.setOrgRLS`` is not the package wrapper.
PIN_WRAPPER = re.compile(r"(?<![\w.])(?:setOrgRLS|setOrgScope)\s*\(")
# Helpers whose bodies were read and confirmed to issue a tenant pin before
# invoking the func literal. Only these exempt a literal:
#   withTenant     services/auth/internal/repository/tenant.go:25  (ROLE ibex_app + GUC)
#   withOrgReadTx  packages/modelpolicy/store.go:87                (setOrgRLS -> pgtenant.PinOrg)
#   withOrgTx      packages/budgetledger/ledger.go:279             (setOrgScope -> pgtenant.PinOrg)
#   withClaimTx    packages/idempotency/ledger.go:222              (pgtenant.PinOrg)
#   settle         packages/budgetledger/ledger.go:462             (withOrgTx -> setOrgScope -> pgtenant.PinOrg)
# withReaderTx and withTx do NOT pin (tenant.go:44-50); a literal passed to
# either is scanned. The match is by name, so a future helper that reuses one of
# these names is trusted on its name alone -- read its body before reusing it.
PINNING_HELPERS = frozenset(
    {"withTenant", "withOrgReadTx", "withOrgTx", "withClaimTx", "settle"}
)
# A string literal is evidence only when it is a *full pin statement*. A log or
# error line that merely names both symbols (``expected SET LOCAL ROLE ibex_app;
# set_config('app.current_org_id', $1, true) first``) is prose, not SQL, so it is
# not evidence. Each statement is anchored at both ends of the literal, and Go
# format verbs (``%s``, ``%v``) or ``{}`` placeholders mark a format string
# rather than an executed statement. ``$N`` is a real SQL bind parameter, so it
# is allowed only where the anchored grammar puts it -- the value slot of
# ``set_config`` -- and prose that carries it elsewhere does not match. A bind
# may carry a type cast (``$1::text``, ``$1::uuid``, ``$1::uuid[]``) or use an
# explicit ``CAST($1 AS text)``; that is still one SQL argument, not prose.
PIN_SET_VALUE = (
    r"(?:'[^']*'"
    r"|\$\d+(?:\s*::\s*[A-Za-z_]\w*(?:\s*\[\s*\])?)*"
    r"|CAST\(\s*\$\d+\s+AS\s+[A-Za-z_]\w*(?:\s*\[\s*\])?\s*\))"
)
PIN_SQL_STATEMENT = re.compile(
    rf"(?is)^\s*(?:;\s*)*(?:"
    r"SET\s+LOCAL\s+ROLE\s+ibex_app\s*;?"
    rf"(?:\s*(?:SELECT\s+)?{_SET_CONFIG_CALL}{_GUC_NAME_ARG}\s*,"
    rf"\s*{PIN_SET_VALUE}\s*,\s*(?:true|false)\s*\)\s*;?)?"
    rf"|(?:SELECT\s+)?{_SET_CONFIG_CALL}{_GUC_NAME_ARG}\s*,"
    rf"\s*{PIN_SET_VALUE}\s*,\s*(?:true|false)\s*\)\s*;?"
    r")\s*$"
)
PROSE_LITERAL = re.compile(
    r"%[-+ #0-9.*\[\]]*[a-zA-Z]|\{\}"
)
# Indexed (``%[1]d``) and dynamic-width (``%*d``) verbs are unmistakable Go
# format syntax even inside a SQL-quoted value, so they stay prose. Simple
# verbs and braces inside a SQL value are ordinary SQL text (A3).
PROSE_QUOTED_INDEXED = re.compile(
    r"%[-+ #0-9.*]*\[[0-9]+\][-+ #0-9.*\[\]]*[a-zA-Z]"
    r"|%[-+ #0-9.*]*\*[-+ #0-9.*\[\]]*[a-zA-Z]"
)


def _is_prose_literal(text: str) -> bool:
    """Prose check for GUC-write evidence (quoted simple values are SQL text)."""
    if _search_outside_sql_quotes(text, PROSE_LITERAL):
        return True
    return _search_inside_sql_quotes(text, PROSE_QUOTED_INDEXED)


def _has_strict_prose_literal(text: str) -> bool:
    """Pin/role prose check: any Go verb or ``{}`` anywhere, quotes included."""
    return PROSE_LITERAL.search(text) is not None
BIND_PLACEHOLDER = re.compile(r"\$\d+")
_GO_RUNE = (
    r"'(?:\\[abfnrtv\\'\"]|\\x[0-9A-Fa-f]{2}|\\u[0-9A-Fa-f]{4}"
    r"|\\U[0-9A-Fa-f]{8}|\\[0-7]{3}|[^'\\\n])'"
)
STRING_LITERAL = re.compile(
    r"""(?s)""" + _GO_RUNE + r'''|"(?:[^"\\]|\\.)*"|`[^`]*`'''
)
@dataclass
class Unit:
    """One function or func literal, with its own body span and children."""

    name: str | None
    kind: str
    params: str
    body: tuple[int, int]
    callee: str | None = None
    children: list["Unit"] = field(default_factory=list)
    callee_selector: bool = False
    enclosing_bodies: tuple[tuple[int, int], ...] = ()
    enclosing_params: tuple[str, ...] = ()
    result_names: frozenset[str] = frozenset()
    enclosing_result_names: frozenset[str] = frozenset()
    local_names: frozenset[str] = frozenset()
    local_spans: tuple[tuple[str, int, int], ...] = ()
    enclosing_local_names: frozenset[str] = frozenset()
    raw_newlines: frozenset[int] = frozenset()
    own_nocomment: str | None = None


@dataclass(frozen=True)
class _UnitTexts:
    """The three derived views of one unit used by the rule predicates."""

    pin: str
    guc: str
    read: str


def _own_text(nocomment: str, unit: Unit) -> str:
    """The unit's body with nested func-literal bodies removed.

    A pin or a read inside a nested literal belongs to the literal, not to the
    function that contains it; attributing it to the parent is how the old
    file-scope rule let a pinned sibling cover an unpinned one.
    """
    start, end = unit.body
    chars = list(nocomment[start:end + 1])
    for child in unit.children:
        child_start, child_end = child.body
        _blank(chars, child_start - start, child_end - start + 1)
    return "".join(chars)


def _own_masked(masked: str, unit: Unit) -> str:
    """The unit's masked body with nested func-literal bodies removed.

    Used to find calls for the in-file caller graph. Masking drops string and
    comment text, so a call written inside a SQL string is not mistaken for a
    call.
    """
    start, end = unit.body
    chars = list(masked[start:end + 1])
    for child in unit.children:
        child_start, child_end = child.body
        _blank(chars, child_start - start, child_end - start + 1)
    return "".join(chars)


def _combined_bind_prose(literal: str) -> bool:
    """True for one literal that joins both statements with a bind placeholder.

    ``LoadOrg`` issues the role and the GUC as two separate statements. A single
    literal that packs both together *and* carries a ``$N`` placeholder is what a
    log or error format string looks like, so it is not evidence. A combined
    statement that uses a literal value still counts.
    """
    both = ROLE_PIN.search(literal) and GUC_WRITE.search(literal)
    return bool(both) and BIND_PLACEHOLDER.search(literal) is not None


def _is_pin_statement(literal: str, *, executed_const: bool = False) -> bool:
    """True when a string literal is a full pin statement, not prose.

    The literal is read with its comments removed. A comment may precede the
    statement, and a statement behind one is still SQL, but nothing inside a
    comment counts as part of the statement. A resolved package const is known
    to be passed as the SQL argument of an ``Exec*``/``Query*`` call, so a
    combined role+GUC statement with a bind placeholder is executed SQL, not a
    log format line.
    """
    text = _statement_text(literal)
    if _has_strict_prose_literal(text):
        return False
    if PIN_SQL_STATEMENT.match(text) is None:
        return False
    return executed_const or not _combined_bind_prose(text)


def _body_literals(nocomment: str, unit: Unit) -> list[str]:
    """String literal contents in the unit's own body, nested literals removed.

    Rune literals are matched first only so a quote ``'\"'`` or ``'`'`` cannot
    desynchronise the string delimiters around a following SQL literal; rune
    values themselves are not read.
    """
    return [
        _string_literal_value(literal)
        for literal in STRING_LITERAL.findall(_own_text(nocomment, unit))
        if not literal.startswith("'")
    ]


def _pin_literal_candidate(
    literal: str, *, executed_const: bool = False
) -> bool:
    """Pin evidence keeps strict whole-literal prose rejection.

    GUC-write detection relaxes prose for simple Go format markers inside SQL
    values; pin/role evidence must not, or a quoted ``%s``/``{}`` in a log line
    could grant pin credit and hide an unpinned tenant read.
    """
    if _has_strict_prose_literal(_statement_text(literal)):
        return False
    if _is_pin_statement(literal, executed_const=executed_const):
        return True
    return _is_guc_write_literal(literal, certified=True)


def _pin_sql_literals(
    nocomment: str, unit: Unit, code: str, consts: dict[str, str]
) -> list[str]:
    """String literals and resolved consts that are full SQL pin statements.

    The pin is a SQL statement string even when the function builds it and hands
    it to a helper (``LoadOrg`` passes its SET LOCAL ROLE / set_config strings to
    ``loadOverrides``). A log line that merely names both symbols is prose and is
    not a SQL pin statement, so it is not evidence. Package consts get the same
    full-statement gate: a SQL value that merely contains the pin words is not a
    pin.
    """
    literals = [
        _strip_comments(literal)
        for literal in _body_literals(nocomment, unit)
        if _pin_literal_candidate(literal)
    ]
    text = _own_text(nocomment, unit)
    literals.extend(
        _strip_comments(value)
        for value in _resolved_consts(code, unit, consts, text)
        if _pin_literal_candidate(value, executed_const=True)
    )
    return literals


def _guc_write_at(text: str, index: int) -> tuple[re.Match[str] | None, int]:
    """Match a GUC write call at ``index``, or report the next scan offset."""
    if text[index] not in '"psPS':
        opaque_end = _opaque_sql_end(text, index)
        return None, opaque_end if opaque_end != index else index + 1
    if text[index] == '"':
        return GUC_WRITE.match(text, index), _opaque_sql_end(text, index)
    return GUC_WRITE.match(text, index), index + 1


def _guc_write_match(text: str) -> re.Match[str] | None:
    """Find a GUC write call outside quoted SQL strings/identifiers."""
    index = 0
    while index < len(text):
        match, next_index = _guc_write_at(text, index)
        if match is not None and _guc_call_has_sql_prefix(text, match):
            return match
        index = next_index
    return None


def _is_set_local_call(call: re.Match[str]) -> bool:
    return call.group(0).lower().startswith("set ")


def _set_local_tail_status(
    text: str, call: re.Match[str], stripped: str
) -> bool | None:
    """A standalone SET GUC write has no value expression after the value."""
    if not stripped:
        return True
    if not stripped.startswith(";"):
        return False
    return _tail_fragment_status(
        stripped, False, _open_case_depth(text, call.start())
    )


_MERGE_WRAPPER_WORDS = frozenset({"merge", "with", "explain", "prepare"})
_PRIMARY_SETOP_WORDS = frozenset({"create", "declare", "explain"})
_NOT_WRAPPER = object()


def _merge_tail_status(
    text: str, call: re.Match[str]
) -> bool | None | object:
    if _statement_first_word(text) not in _MERGE_WRAPPER_WORDS:
        return _NOT_WRAPPER
    try:
        open_case = _open_case_depth(text, call.start())
        result = _wrapper_literal_status(text, open_case)
    except RecursionError:
        return None
    if result is None:
        return _NOT_WRAPPER
    valid, merge_shaped = result
    if valid is None:
        return None
    if valid is True:
        return True
    if merge_shaped:
        return False
    return _NOT_WRAPPER


def _guc_tail_status(text: str, call: re.Match[str]) -> bool | None:
    """True valid tail, False prose, None when parser exhaustion is indeterminate."""
    if _is_copy_statement(text):
        return _copy_statement_tail_status(text, call)
    merge_status = _merge_tail_status(text, call)
    if merge_status is None:
        return None
    if merge_status is not _NOT_WRAPPER:
        return merge_status
    stripped = _call_tail(text, call).strip()
    if _is_set_local_call(call):
        return _set_local_tail_status(text, call, stripped)
    if not stripped:
        return True
    return _tail_fragment_status(
        stripped,
        _statement_select_head(text, call),
        _open_case_depth(text, call.start()),
        _statement_first_word(text) in _PRIMARY_SETOP_WORDS,
    )


def _guc_tail_ok(text: str, call: re.Match[str]) -> bool:
    """True when the tail is write evidence (indeterminate fails closed)."""
    return _guc_tail_status(text, call) is not False


def _tail_rejects(tail: bool | None, certified: bool) -> bool:
    """True when the tail denies write credit (indeterminate denies pin credit)."""
    if tail is None:
        return certified
    return tail is False


def _is_guc_write_literal(
    literal: str, *, certified: bool = False
) -> bool:
    """True when a literal actually writes the org GUC in valid SQL shape.

    ``certified`` rejects an indeterminate tail (parser exhaustion) so it can
    supply write evidence without ever granting pin credit.
    """
    text = _statement_text(literal)
    call = _guc_write_match(text)
    if call is None:
        return False
    if GUC_WRITE_STATEMENT.match(text) is None:
        return False
    if not _statement_groups_balanced(text):
        return False
    if _tail_rejects(_guc_tail_status(text, call), certified):
        return False
    if _is_prose_literal(text):
        return False
    return not _combined_bind_prose(text)


def _sql_guc_literals(nocomment: str, unit: Unit) -> str:
    """String literals in the body that write the org GUC, full pin statement or not."""
    return "\n".join(
        _strip_comments(literal)
        for literal in _body_literals(nocomment, unit)
        if _is_guc_write_literal(literal)
    )


def _guc_const_literals(
    nocomment: str, masked: str, unit: Unit, consts: dict[str, str]
) -> str:
    """Resolved SQL consts in the unit that write the org GUC."""
    code = _own_masked(masked, unit)
    text = _own_text(nocomment, unit)
    return "\n".join(
        _strip_comments(value)
        for value in _resolved_consts(code, unit, consts, text)
        if _is_guc_write_literal(value)
    )


def _unit_guc_text(
    pin_text: str, nocomment: str, unit: Unit, const_guc: str
) -> str:
    """Text GUC-write detection reads: the pin text plus every GUC write call.

    Only this predicate is independent of the pin-statement grammar. The pin
    rule keeps its stricter view: ``_unit_pin_text`` supplies the GUC half of a
    role+GUC pin only from a full statement, while a GUC call the grammar
    rejected (an alias, an extra clause) still counts as a write on its own.
    """
    return "\n".join([pin_text, _sql_guc_literals(nocomment, unit), const_guc])


def _unit_pin_text(
    nocomment: str, masked: str, unit: Unit, consts: dict[str, str]
) -> str:
    """Text pin and GUC detection may read: Go code plus pin SQL.

    Code is the masked body, so a comment or a log line that merely mentions
    ``pgtenant.PinOrg`` or ``set_config`` is not evidence. SQL is only a string
    literal or resolved const that actually carries a pin statement. The two
    are separated by NUL so a Go pin call cannot be forged by SQL text and a
    role pin is matched only at the start of a SQL statement.
    """
    code = _own_masked(masked, unit)
    sql_parts = _pin_sql_literals(nocomment, unit, code, consts)
    return "\x00".join([code.replace("\x00", "\n"), *sql_parts])


def _unit_read_text(
    nocomment: str, masked: str, unit: Unit, consts: dict[str, str]
) -> str:
    """Text table-reference detection reads: SQL string literals and consts.

    Only literal contents (plus resolved consts) are inspected, separated by a
    NUL so a statement cannot bridge two literals, and Go code cannot look like
    SQL. This keeps comma-list detection from matching ordinary Go slice commas
    in front of a string containing a tenant table name.
    """
    code = _own_masked(masked, unit)
    text = _own_text(nocomment, unit)
    values = _resolved_consts(code, unit, consts, text)
    return "\x00".join([*_body_literals(nocomment, unit), *values])


_EMPTY_SCOPE = UnitScope("", frozenset())


def _pinned(text: str, scope: UnitScope = _EMPTY_SCOPE) -> bool:
    code_text, _, sql_text = text.partition("\x00")
    if not _local_binding_in_scope(code_text, "pgtenant", scope) and PIN_ORG.search(
        code_text
    ):
        return True
    if not _local_binding_in_scope(code_text, "setOrgRLS", scope) and re.search(
        r"(?<![\w.])setOrgRLS\s*\(", code_text
    ):
        return True
    if not _local_binding_in_scope(code_text, "setOrgScope", scope) and re.search(
        r"(?<![\w.])setOrgScope\s*\(", code_text
    ):
        return True
    return bool(PIN_ROLE_STATEMENT.search(sql_text)) and bool(
        GUC_WRITE.search(sql_text)
    )


def _unit_problems(
    texts: _UnitTexts,
    exempt: bool,
    scope: UnitScope = _EMPTY_SCOPE,
) -> list[str]:
    pinned = _pinned(texts.pin, scope)
    problems: list[str] = []
    if GUC_WRITE.search(texts.guc) and not pinned:
        problems.append("writes app.current_org_id without pinning a tenant role")
    if pinned or exempt:
        return problems
    reads = _tenant_table_refs(texts.read)
    if reads:
        tables = ", ".join(dict.fromkeys(reads))
        problems.append(f"reads or writes {tables} without pinning a tenant role")
    return problems


def _pinned_units(
    nocomment: str, masked: str, units: list[Unit], consts: dict[str, str]
) -> dict[int, bool]:
    """Whether each unit's own code (nested literals removed) pins the role."""
    return {
        id(unit): _pinned(
            _unit_pin_text(nocomment, masked, unit, consts),
            _unit_scope(unit),
        )
        for unit in units
    }


def _is_allowlisted(unit: Unit, allowed: set[str]) -> bool:
    """True when the unit is one of the file's hand-asserted exceptions."""
    return unit.name is not None and unit.name in allowed


def _shape_exempt(
    unit: Unit,
    tx_wrappers: dict[str, set[str]],
    body: str,
    helper_scope: HelperScope,
) -> bool:
    """True when the unit's shape, not its body, is what exempts it."""
    if unit.kind == "literal":
        if unit.callee not in PINNING_HELPERS:
            return False
        scope = _call_site_scope(
            unit, helper_scope.raw_newlines, helper_scope.nocomment
        )
        return not _local_binding_in_scope(
            helper_scope.masked, unit.callee, scope
        )
    if unit.name is None:
        return False
    if unit.name[0].isupper():
        return False
    if re.search(r"\*sql\.Tx\b", unit.params):
        return True
    texts = _OwnTexts(unit.raw_newlines, unit.own_nocomment)
    return _struct_tx_exempt(unit.params, tx_wrappers, body, texts)


def _decl_names(units: list[Unit]) -> set[str]:
    """Names of the declared functions among ``units``."""
    return {unit.name for unit in units if unit.kind == "decl" and unit.name}


def _caller_graph(
    masked: str, units: list[Unit], decl_names: set[str]
) -> dict[str, list[Unit]]:
    """In-file caller graph: declaration name -> the units that call it."""
    callers: dict[str, list[Unit]] = {name: [] for name in decl_names}
    for unit in units:
        text = _own_masked(masked, unit)
        for name in _called_names(text, decl_names, unit.name):
            callers[name].append(unit)
    return callers
