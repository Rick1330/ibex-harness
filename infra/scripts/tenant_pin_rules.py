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
from tenant_pin_scope import (
    UnitScope,
    _call_site_scope,
    _local_binding_in_scope,
    _unit_scope,
)
from tenant_pin_sql import _block_comment_end, _tenant_table_refs
from tenant_pin_prefix import (  # noqa: E402
    _guc_call_has_sql_prefix,
    _strip_leading_statement_separators,
)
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
_SET_LOCAL_CLAUSE = (
    rf"(?i:SET)\s+(?:(?i:LOCAL)\s+|(?i:SESSION)\s+)?{_GUC_NAME_BODY}"
    r"\s*=\s*(?:'[^']*'|\$\d+)"
)
_SET_CONFIG_GUC = re.compile(
    rf"(?<![\w.])(?:{_SET_CONFIG_CALL}{_GUC_NAME_ARG})"
)
_SET_LOCAL_GUC = re.compile(rf"(?<![\w.]){_SET_LOCAL_CLAUSE}")
GUC_WRITE = re.compile(
    rf"(?<![\w.])(?:{_SET_CONFIG_CALL}{_GUC_NAME_ARG}|{_SET_LOCAL_CLAUSE})"
)


def _comment_end(text: str, index: int) -> int:
    """Offset just past the SQL comment at ``index``; ``index`` when none.

    Both comment forms are recognised: a block comment (``/* ... */``) and a
    line comment (``-- ...``) that runs to the newline. PostgreSQL block
    comments nest, so the body is scanned with a depth count (the same scanner
    the table-reference tokenizer uses). An unterminated comment runs to the
    end of the text, which is how SQL's lexer treats it.
    """
    if text.startswith("/*", index):
        return _block_comment_end(text, index)
    if text.startswith("--", index):
        newline = text.find("\n", index + 2)
        return len(text) if newline == -1 else newline + 1
    return index


def _strip_leading_comments(text: str) -> int:
    """Offset of the first token after leading SQL comments and whitespace.

    A statement may begin after one or more comments, so the guard skips them
    before anchoring the statement grammar. This walks the text once: whitespace
    advances one character, a comment is skipped in a single ``find`` over a
    span no later comment overlaps, and the first other character ends the walk.
    There is no regex quantifier over comment alternatives, so the cost is
    linear and a crafted literal cannot drive it into backtracking.
    """
    index = 0
    length = len(text)
    while index < length:
        if text[index].isspace():
            index += 1
            continue
        end = _comment_end(text, index)
        if end == index:
            break
        index = end
    return index


def _skip_sql_quoted(text: str, index: int, quote: str) -> int:
    """Offset just past a doubled-quote SQL string starting at ``index``."""
    index += 1
    length = len(text)
    while index < length:
        if text[index] != quote:
            index += 1
            continue
        if index + 1 < length and text[index + 1] == quote:
            index += 2
            continue
        return index + 1
    return length


def _skip_sql_estring(text: str, index: int) -> int:
    """Offset just past a PostgreSQL ``E'...'`` string starting at ``index``."""
    index += 2
    length = len(text)
    while index < length:
        if text[index] == "\\":
            index += 2
            continue
        if text[index] != "'":
            index += 1
            continue
        if index + 1 < length and text[index + 1] == "'":
            index += 2
            continue
        return index + 1
    return length


def _is_sql_estring_start(text: str, index: int) -> bool:
    """True when ``E'`` or ``e'`` opens an escape string at ``index``."""
    if text[index] not in ("E", "e"):
        return False
    if index + 1 >= len(text):
        return False
    if text[index + 1] != "'":
        return False
    if index == 0:
        return True
    return not (text[index - 1].isalnum() or text[index - 1] == "_")


def _strip_comments(text: str) -> str:
    """Remove SQL comments, replacing each with a single space.

    A comment is never evidence, so the pin and GUC predicates read this text:
    a commented-out ``pgtenant.PinOrg`` or ``SET LOCAL ROLE ibex_app`` must not
    satisfy the pin. One space, not an empty string, keeps tokens a comment
    separated from fusing into a token SQL would not have (``SE/*x*/T`` is not
    ``SET``). Quoted strings and identifiers -- including ``$tag$`` dollar-quoted
    bodies -- are copied verbatim so a ``/*`` or ``--`` inside a SQL string value
    is not treated as a comment, and block comments nest. Linear: each
    character is copied once and each comment span is found once.
    """
    parts: list[str] = []
    index = 0
    last = 0
    length = len(text)
    while index < length:
        opaque_end = _opaque_sql_end(text, index)
        if opaque_end != index:
            index = opaque_end
            continue
        end = _comment_end(text, index)
        if end == index:
            index += 1
            continue
        parts.append(text[last:index])
        parts.append(" ")
        index = end
        last = end
    parts.append(text[last:])
    return "".join(parts)


def _statement_text(literal: str) -> str:
    """The literal from its first token on, with every comment removed.

    The leading-comment walk handles the prefix; ``_strip_comments`` handles a
    comment between the remaining tokens. The result is what the anchored
    statement grammars match, so a statement behind a comment is still seen
    while text inside a comment is never part of the statement.
    """
    start = _strip_leading_comments(literal)
    return _strip_comments(literal[start:])


# A literal is a GUC write only when it opens as SQL and the call is not
# followed by prose. The statement test is deliberately linear: the call itself
# is checked separately, and the tail is inspected with a small scanner.
GUC_WRITE_STATEMENT = re.compile(
    r"(?is)^\s*(?:;\s*)*(?:"
    r"SELECT\b|"
    r"WITH\s+(?:RECURSIVE\s+)?(?:\"[^\"]+\"|[^\W\d]\w*)"
    r"(?:\s*\([^)]*\))?\s+AS\s+(?:(?:NOT\s+)?MATERIALIZED\s+)?\(|"
    r"VALUES\s*\(|"
    r"SET\s+(?:LOCAL\s+|SESSION\s+)?(?:app\.current_org_id|\"app\.current_org_id\")\s*=|"
    r"(?:INSERT|UPDATE|DELETE|EXPLAIN)\b|"
    rf"{_SET_CONFIG_CALL}|"
    r"(?:\(\s*)+(?:SELECT\b|WITH\b|VALUES\s*\(|TABLE\b))"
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
    r"%(?:\[\d+\]|[-+ #0-9.*])*[a-zA-Z]|\{\}"
)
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
    enclosing_local_names: frozenset[str] = frozenset()
    raw_newlines: frozenset[int] = frozenset()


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
    if PROSE_LITERAL.search(text):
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
        if _is_pin_statement(literal)
        or _is_guc_write_literal(literal, certified=True)
    ]
    text = _own_text(nocomment, unit)
    literals.extend(
        _strip_comments(value)
        for value in _resolved_consts(code, unit, consts, text)
        if _is_pin_statement(value, executed_const=True)
        or _is_guc_write_literal(value, certified=True)
    )
    return literals


def _paren_step(text: str, index: int, depth: int) -> tuple[int, int, bool]:
    if _is_sql_estring_start(text, index):
        return _skip_sql_estring(text, index), depth, False
    char = text[index]
    if char in ("'", '"'):
        return _skip_sql_quoted(text, index, char), depth, False
    if char == "(":
        return index + 1, depth + 1, False
    if char == ")":
        depth -= 1
        return index + 1, depth, depth == 0
    return index + 1, depth, False


def _closing_paren(text: str, opening: int) -> int:
    """Offset just past the ``)`` matching the ``(`` at ``opening``."""
    depth = 0
    index = opening
    while index < len(text):
        index, depth, done = _paren_step(text, index, depth)
        if done:
            return index
    return len(text)


def _is_dollar_quote_boundary(text: str, index: int) -> bool:
    """True when ``$`` at ``index`` cannot be part of a preceding identifier."""
    if index == 0:
        return True
    previous = text[index - 1]
    return not (previous.isalnum() or previous in "_$")


def _dollar_quote_end(text: str, index: int) -> int:
    if not _is_dollar_quote_boundary(text, index):
        return index
    match = re.match(r"\$(?:[A-Za-z_]\w*)?\$", text[index:])
    if match is None:
        return index
    tag = match.group(0)
    close = text.find(tag, index + len(tag))
    return len(text) if close == -1 else close + len(tag)


def _opaque_sql_end(text: str, index: int) -> int:
    """Offset past a quoted SQL region at ``index``; ``index`` when none."""
    if _is_sql_estring_start(text, index):
        return _skip_sql_estring(text, index)
    char = text[index]
    if char == "$":
        return _dollar_quote_end(text, index)
    if char in ("'", '"'):
        return _skip_sql_quoted(text, index, char)
    return index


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


def _call_tail(text: str, call: re.Match[str]) -> str:
    if call.group(0).lower().startswith("set "):
        return text[call.end():]
    opening = text.find("(", call.start())
    return text[_closing_paren(text, opening):] if opening != -1 else ""


def _statement_opener(text: str) -> str:
    """``text`` after leading whitespace, empty statements, and grouping ``(``."""
    rest = _strip_leading_statement_separators(text)
    while rest.startswith("("):
        rest = _strip_leading_statement_separators(rest[1:])
    return rest


def _guc_tail_status(text: str, call: re.Match[str]) -> bool | None:
    """True valid tail, False prose, None when parser exhaustion is indeterminate."""
    stripped = _call_tail(text, call).strip()
    if not stripped:
        return True
    select_head = _statement_opener(text).lower().startswith("select")
    return _tail_fragment_status(
        stripped,
        select_head,
        _open_case_depth(text, call.start()),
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
    if _tail_rejects(_guc_tail_status(text, call), certified):
        return False
    if PROSE_LITERAL.search(text):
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


def _tx_conduit(unit: Unit, tx_wrappers: dict[str, set[str]]) -> bool:
    """True for an unexported unit that receives a transaction from its caller.

    Such a unit can pass the transaction to another helper without touching the
    tx field itself, so it can be a trusted *caller* in the exemption graph. It
    is not exempt from being scanned: a direct unpinned read in its own body is
    still a violation, and it confers trust only when its own callers are
    trusted (see ``_caller_trusted``).
    """
    if unit.kind != "decl":
        return False
    if unit.name is None:
        return False
    if unit.name[0].isupper():
        return False
    if re.search(r"\*sql\.Tx\b", unit.params):
        return True
    return any(
        re.search(rf"(?<![\w.])\*?{re.escape(name)}\b", unit.params)
        for name in tx_wrappers
    )


def _is_allowlisted(unit: Unit, allowed: set[str]) -> bool:
    """True when the unit is one of the file's hand-asserted exceptions."""
    return unit.name is not None and unit.name in allowed


def _shape_exempt(
    unit: Unit,
    tx_wrappers: dict[str, set[str]],
    body: str,
    code: str,
) -> bool:
    """True when the unit's shape, not its body, is what exempts it."""
    if unit.kind == "literal":
        if unit.callee not in PINNING_HELPERS:
            return False
        scope = _call_site_scope(unit)
        return not _local_binding_in_scope(code, unit.callee, scope)
    if unit.name is None:
        return False
    if unit.name[0].isupper():
        return False
    if re.search(r"\*sql\.Tx\b", unit.params):
        return True
    return _struct_tx_exempt(unit.params, body, tx_wrappers)


def _struct_tx_exempt(
    params: str, body: str, tx_wrappers: dict[str, set[str]]
) -> bool:
    """True when the unit receives a tx-carrying struct and reads its tx field.

    Carrying a ``*sql.Tx`` is not enough: the method must actually use that
    field. A method that ignores it and opens a fresh transaction is scanned like
    any other code, so its unpinned read is reported.
    """
    for name, fields in tx_wrappers.items():
        if not re.search(rf"(?<![\w.])\*?{re.escape(name)}\b", params):
            continue
        if any(re.search(rf"\.\s*{re.escape(tx_field)}\b", body) for tx_field in fields):
            return True
    return False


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


def _called_names(text: str, decl_names: set[str], own_name: str | None) -> list[str]:
    """Declaration names referenced or method-called in ``text``, minus self.

    A bare reference is a call edge too: ``f := forward`` then ``f(tx)`` runs
    ``forward`` even though the name never appears in call position. A method
    call (``s.readAgents(...)``) is an edge as well: the receiver selects the
    same-file method, and a method that reads through its receiver's transaction
    must keep the caller that reached it. A bare selector without a call
    (``x.forward``) is a different symbol, so only a dotted name followed by an
    argument list counts. Extra edges can only make an unexported helper *less*
    trusted, so over-recording fails closed.
    """
    edges: list[str] = []
    for name in decl_names:
        if name == own_name:
            continue
        word = re.escape(name)
        bare = re.search(rf"(?<![\w.]){word}\b", text)
        method = re.search(rf"\.\s*{word}\s*\(", text)
        if bare or method:
            edges.append(name)
    return edges
