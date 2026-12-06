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

from tenant_pin_lexer import _blank, _match_pair, _nesting_delta


GUC_WRITE = re.compile(r"set_config\(\s*'app\.current_org_id'")
# Only ibex_app enforces the RLS policies. ibex_service and the other capability
# roles can bypass them, so a SET LOCAL ROLE for any other role is not a pin.
ROLE_PIN = re.compile(r"SET\s+LOCAL\s+ROLE\s+ibex_app\b", re.IGNORECASE)
PIN_ORG = re.compile(r"pgtenant\.PinOrg")
# The package-local wrappers around pgtenant.PinOrg. A call to one pins the
# transaction exactly as the direct call does; listing them keeps the few
# packages that wrap the pin from needing a separate allowlist entry.
PIN_WRAPPER = re.compile(r"\b(?:setOrgRLS|setOrgScope)\s*\(")
# A tenant table after FROM or JOIN. The negative lookahead excludes
# ``ibex_core.some_definer(...)``, which is a function call and not a table read.
TENANT_READ = re.compile(
    r"(?is)\b(?:FROM|JOIN)\s+ibex_core\.([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*\()"
)
# A DML target. A column list may follow the table name
# (``INSERT INTO ibex_core.agents (id, ...)``), so a following ``(`` is not a
# function call here and the table is still a tenant write.
TENANT_WRITE = re.compile(
    r"(?is)\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+"
    r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)\b"
)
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
# A query/exec call whose SQL argument is a bare identifier. For the
# ``*Context`` forms the SQL is the second argument and the first may itself be
# a call (``context.Background()``), so the first argument is any run of
# non-comma, non-paren text with at most one parenthesized group.
CONTEXT_SQL_ARG = re.compile(
    r"\b(?:QueryContext|QueryRowContext|ExecContext)\s*\(\s*"
    r"(?:[^(),]|\([^()]*\))*,\s*([A-Za-z_]\w*)\s*[,)]"
)
PLAIN_SQL_ARG = re.compile(r"\b(?:Query|QueryRow|Exec)\s*\(\s*([A-Za-z_]\w*)\s*[,)]")
# A string literal is evidence only when it is a *full pin statement*. A log or
# error line that merely names both symbols (``expected SET LOCAL ROLE ibex_app;
# set_config('app.current_org_id', $1, true) first``) is prose, not SQL, so it is
# not evidence. Each statement is anchored at both ends of the literal, and Go
# format verbs (``%s``, ``%v``) or ``{}`` placeholders mark a format string
# rather than an executed statement. ``$N`` is a real SQL bind parameter, so it
# is allowed only where the anchored grammar puts it -- the value slot of
# ``set_config`` -- and prose that carries it elsewhere does not match.
PIN_SQL_STATEMENT = re.compile(
    r"(?is)^\s*(?:"
    r"SET\s+LOCAL\s+ROLE\s+ibex_app\s*;?"
    r"(?:\s*(?:SELECT\s+)?set_config\(\s*'app\.current_org_id'\s*,"
    r"\s*(?:'[^']*'|\$\d+)\s*,\s*(?:true|false)\s*\)\s*;?)?"
    r"|(?:SELECT\s+)?set_config\(\s*'app\.current_org_id'\s*,"
    r"\s*(?:'[^']*'|\$\d+)\s*,\s*(?:true|false)\s*\)\s*;?"
    r")\s*$"
)
PROSE_LITERAL = re.compile(r"%[-+ #0-9.*]*[a-zA-Z]|\{\}")
BIND_PLACEHOLDER = re.compile(r"\$\d+")
STRING_LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"|`[^`]*`')
CONST_DECL = re.compile(
    r'^[ \t]*(?:const[ \t]+|var[ \t]+)?([A-Za-z_]\w*)[ \t]*(?:string[ \t]*)?=[ \t]*'
    r'("(?:[^"\\]|\\.)*"|`[^`]*`)',
    re.MULTILINE,
)
GROUPED_DECL = re.compile(r"\b(?:var|const)\s*\(")


@dataclass
class Unit:
    """One function or func literal, with its own body span and children."""

    name: str | None
    kind: str
    params: str
    body: tuple[int, int]
    callee: str | None = None
    children: list["Unit"] = field(default_factory=list)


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


def _line_depths(masked: str) -> dict[int, int]:
    """Brace depth at the start of every line."""
    depths = {0: 0}
    depth = 0
    for index, char in enumerate(masked):
        depth += _nesting_delta(char, "{", "}")
        if char == "\n":
            depths[index + 1] = depth
    return depths


def _package_consts(masked: str, nocomment: str) -> dict[str, str]:
    """Package-level string const/var values, for resolving SQL arguments."""
    depths = _line_depths(masked)
    consts: dict[str, str] = {}
    for match in CONST_DECL.finditer(nocomment):
        line = nocomment.rfind("\n", 0, match.start()) + 1
        if depths.get(line, 1) == 0:
            consts[match.group(1)] = match.group(2)[1:-1]
    return consts


def _sql_const_uses(code: str) -> list[tuple[str, int]]:
    """Bare const names and offsets in the SQL argument position of a call."""
    uses: list[tuple[str, int]] = []
    for pattern in (CONTEXT_SQL_ARG, PLAIN_SQL_ARG):
        uses.extend(
            (match.group(1), match.start(1)) for match in pattern.finditer(code)
        )
    return uses


def _grouped_binding_offsets(name: str, code: str) -> list[int]:
    """Offsets where a grouped ``var (...)`` / ``const (...)`` binds ``name``."""
    offsets: list[int] = []
    for match in GROUPED_DECL.finditer(code):
        opening = code.find("(", match.start())
        closing = _match_pair(code, opening, "(", ")")
        if closing == -1:
            continue
        entry = re.search(
            rf"(?m)^[ \t]*{re.escape(name)}\b", code[opening + 1:closing]
        )
        if entry is not None:
            offsets.append(opening + 1 + entry.start())
    return offsets


def _binding_offsets(name: str, code: str) -> list[int]:
    """Offsets in the body where a local declaration binds ``name``."""
    word = re.escape(name)
    offsets = [
        match.end()
        for match in re.finditer(rf"\b(?:var|const)\s+{word}\b", code)
    ]
    offsets.extend(
        match.end()
        for match in re.finditer(rf"(?<![A-Za-z0-9_]){word}\s*:=", code)
    )
    return offsets + _grouped_binding_offsets(name, code)


def _shadowed_at(name: str, unit: Unit, code: str, position: int) -> bool:
    """True when a local binding hides the package const at ``position``.

    A parameter binds at function entry, so it shadows for the whole body. A
    local ``var``/``const``/``:=`` binds only from its declaration onward: a use
    before it still reads the package const, and importing the local value there
    (or dropping the const value there) would be wrong in the opposite direction.
    """
    word = rf"(?<![A-Za-z0-9_]){re.escape(name)}\b"
    if re.search(word, unit.params):
        return True
    return any(offset <= position for offset in _binding_offsets(name, code))


def _resolved_consts(code: str, unit: Unit, consts: dict[str, str]) -> list[str]:
    """Package const values the unit uses as SQL, minus names it shadows."""
    values: list[str] = []
    seen: set[str] = set()
    for name, position in _sql_const_uses(code):
        if name in seen:
            continue
        if name not in consts:
            continue
        if _shadowed_at(name, unit, code, position):
            continue
        values.append(consts[name])
        seen.add(name)
    return values


def _combined_bind_prose(literal: str) -> bool:
    """True for one literal that joins both statements with a bind placeholder.

    ``LoadOrg`` issues the role and the GUC as two separate statements. A single
    literal that packs both together *and* carries a ``$N`` placeholder is what a
    log or error format string looks like, so it is not evidence. A combined
    statement that uses a literal value still counts.
    """
    both = ROLE_PIN.search(literal) and GUC_WRITE.search(literal)
    return bool(both) and BIND_PLACEHOLDER.search(literal) is not None


def _is_pin_statement(literal: str) -> bool:
    """True when a string literal is a full pin statement, not prose."""
    if PROSE_LITERAL.search(literal):
        return False
    if PIN_SQL_STATEMENT.match(literal) is None:
        return False
    return not _combined_bind_prose(literal)


def _sql_pin_literals(nocomment: str, unit: Unit) -> str:
    """String literals in the body that are full SQL pin statements.

    The pin is a SQL statement string even when the function builds it and hands
    it to a helper (``LoadOrg`` passes its SET LOCAL ROLE / set_config strings to
    ``loadOverrides``). A log line that merely names both symbols is prose and is
    not a SQL pin statement, so it is not evidence.
    """
    body = _own_text(nocomment, unit)
    literals = [
        literal[1:-1]
        for literal in STRING_LITERAL.findall(body)
        if _is_pin_statement(literal[1:-1])
    ]
    return "\n".join(literals)


def _unit_pin_text(
    nocomment: str, masked: str, unit: Unit, consts: dict[str, str]
) -> str:
    """Text pin and GUC detection may read: Go code plus pin SQL.

    Code is the masked body, so a comment or a log line that merely mentions
    ``pgtenant.PinOrg`` or ``set_config`` is not evidence. SQL is only a string
    literal that actually carries a pin statement, plus resolved consts.
    """
    code = _own_masked(masked, unit)
    values = _resolved_consts(code, unit, consts)
    return "\n".join([code, _sql_pin_literals(nocomment, unit), *values])


def _unit_read_text(
    nocomment: str, masked: str, unit: Unit, consts: dict[str, str]
) -> str:
    """Text table-reference detection reads: the body's string contents."""
    text = _own_text(nocomment, unit)
    values = _resolved_consts(_own_masked(masked, unit), unit, consts)
    return "\n".join([text, *values])


def _pinned(text: str) -> bool:
    if PIN_ORG.search(text) or PIN_WRAPPER.search(text):
        return True
    return bool(ROLE_PIN.search(text)) and bool(GUC_WRITE.search(text))


def _unit_problems(pin_text: str, read_text: str, exempt: bool) -> list[str]:
    pinned = _pinned(pin_text)
    problems: list[str] = []
    if GUC_WRITE.search(pin_text) and not pinned:
        problems.append("writes app.current_org_id without pinning a tenant role")
    if pinned or exempt:
        return problems
    reads = TENANT_WRITE.findall(read_text) + TENANT_READ.findall(read_text)
    if reads:
        tables = ", ".join(f"ibex_core.{name}" for name in dict.fromkeys(reads))
        problems.append(f"reads or writes {tables} without pinning a tenant role")
    return problems


def _pinned_units(
    nocomment: str, masked: str, units: list[Unit], consts: dict[str, str]
) -> dict[int, bool]:
    """Whether each unit's own code (nested literals removed) pins the role."""
    return {
        id(unit): _pinned(_unit_pin_text(nocomment, masked, unit, consts))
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
        re.search(rf"(?<![A-Za-z0-9_])\*?{re.escape(name)}\b", unit.params)
        for name in tx_wrappers
    )


def _is_allowlisted(unit: Unit, allowed: set[str]) -> bool:
    """True when the unit is one of the file's hand-asserted exceptions."""
    return unit.name is not None and unit.name in allowed


def _shape_exempt(unit: Unit, tx_wrappers: dict[str, set[str]], body: str) -> bool:
    """True when the unit's shape, not its body, is what exempts it."""
    if unit.kind == "literal":
        return unit.callee in PINNING_HELPERS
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
        if not re.search(rf"(?<![A-Za-z0-9_])\*?{re.escape(name)}\b", params):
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
    """Declaration names referenced in ``text``, excluding the unit's own name.

    A bare reference is a call edge too: ``f := forward`` then ``f(tx)`` runs
    ``forward`` even though the name never appears in call position. A broad
    word match records both shapes; a selector (``x.forward``) is a different
    symbol, so a leading ``.`` disqualifies the match. Extra edges can only make
    an unexported helper *less* trusted, so over-recording fails closed.
    """
    return [
        name
        for name in decl_names
        if name != own_name
        and re.search(rf"(?<![A-Za-z0-9_.]){re.escape(name)}\b", text)
    ]
