#!/usr/bin/env python3
"""Fail when a function reaches a tenant table without pinning the tenant role.

The tenancy claim rests on one rule: a transaction that reads or writes tenant
rows must first assume a role that RLS actually applies to. Under the owner
login a missing pin is invisible -- ``SET LOCAL`` outside a transaction is a
silent no-op and the owner bypasses every policy -- so the defect does not
surface until the DSN moves to a capability login. That is exactly how six
stores shipped inert.

S08 sharpened the check from file scope to function scope. The earlier guard
only looked at a file that contained ``set_config('app.current_org_id'`` and
then let one ``pgtenant.PinOrg`` or ``SET LOCAL ROLE`` anywhere in that file
exempt every other line. A sibling function that read a tenant table with no
pin was invisible, and a file whose only pin was ``pgtenant.PinOrg`` (with no
GUC literal) was never scanned at all. This guard now parses every tracked Go
file, walks each function and func literal separately, and asks one question
per function:

* Does it write the org GUC without also pinning a role? (the original rule,
  kept so an unpinned ``set_config`` is still a hard failure)
* Does it reference a tenant table -- ``ibex_core.<ident>`` after ``FROM``,
  ``JOIN``, ``UPDATE``, ``INSERT INTO`` or ``DELETE FROM`` -- without a pin?

After ``FROM`` or ``JOIN``, a reference immediately followed by ``(`` is a
SECURITY DEFINER call, not a table read, and is out of scope here; the definer
owns the access decision. After ``INSERT INTO``, ``UPDATE`` or ``DELETE FROM`` a
following ``(`` is a column list, so the table is still a tenant write.

Package-level ``var X = func(...) {...}`` literals are scanned as units of their
own. A package-level string const/var is resolved only when a function passes it
directly as the SQL argument of an ``Exec*``/``Query*`` call in the same file.
Anything else -- a const built by a call, declared in another file, or assembled
at runtime -- is not resolved, and its SQL is not seen.

What counts as a pin
--------------------
A function is pinning when its own body contains ``pgtenant.PinOrg``, calls the
package's pin wrapper (``setOrgRLS`` or ``setOrgScope``), or issues both
``SET LOCAL ROLE ibex_app`` and ``set_config('app.current_org_id', ...)``. Only
``ibex_app`` counts: ``SET LOCAL ROLE ibex_service`` (or any other role) is not
a tenant pin, because that role can bypass RLS. Comments are dropped before
matching, so a commented-out pin does not count.

What the exemptions assume (they do not prove a pin)
----------------------------------------------------
Two shapes are exempt, and both are assumptions about the caller. Neither is
evidence in the callee:

* A func literal passed to one of the pinning helpers is assumed to run after
  that helper issued ``SET LOCAL ROLE ibex_app`` and then the GUC. The exempt set is
  ``withTenant``, ``withOrgReadTx``, ``withOrgTx``, ``withClaimTx``, and
  ``settle`` -- each body was read and confirmed to pin. ``withReaderTx`` and
  ``withTx`` do **not** pin (``services/auth/internal/repository/tenant.go:44-50``);
  a literal passed to either is scanned like any other code, not exempted.
* An unexported helper that takes a ``*sql.Tx`` parameter is assumed to receive a
  transaction its caller already pinned. An unexported method/function whose
  parameter or receiver is a same-file struct with a ``*sql.Tx`` field is exempt
  only when its own body also references that field (``.tx``); a method that
  carries the field but opens a fresh transaction without touching it is scanned.
  Either shape is exempt only when every caller visible in the same file is
  itself pinned, exempt, or an unexported pass-through that receives a
  transaction and has no tenant access of its own. A helper reached from an
  exported function that does not pin is **not** exempt: that is the
  ``GetAgents`` -> ``getAgents`` delegation the old rule let through. Callers in
  other files are not visible to this parser, so a helper called only from
  another file is treated as having no in-file caller and stays exempt.

Known limits (the guard does not catch these)
---------------------------------------------
The check is same-file and syntactic, so a passing tree is not proof of
correctness. The known gaps are asserted in ``test_check_tenant_pin.py`` so they
stay visible:

* Not path- or order-sensitive. A pin that runs *after* the read, or a pin on
  only one branch of a conditional, passes: any pin text in the function body
  satisfies the rule.
* Matches one table-reference shape. ``FROM ONLY ibex_core.t``, quoted schema
  identifiers (``"ibex_core"."t"``), unqualified table names, ``TRUNCATE`` and
  ``ibex_billing.*`` are not matched and are out of scope.
* Cross-file callers are invisible. A helper called only from another file is
  treated as having no in-file caller.
* A SQL string assembled at runtime, built by a call, or declared in another
  file is not resolved, so its tenant read is not seen.
* A helper with no in-file caller is trusted, so its caller's pin is never
  checked.

The allowlist is the only place a cross-tenant access is asserted by hand. It is
keyed by ``(file, function)``: an entry exempts only the named function, and the
rest of the file is still scanned. The reason names the ``ibex_core`` object the
function reaches and either a SECURITY DEFINER function or an owner-DSN CLI path.

Exit 1 on a violation, 0 otherwise. Stdlib only.
"""

from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tenant_pin_lexer import _blank, _match_pair, _nesting_delta, lex  # noqa: E402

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
IDENT = re.compile(r"[A-Za-z_]\w*")
# A query/exec call whose SQL argument is a bare identifier: the const name is
# the first argument, or the second after the context argument.
CONTEXT_SQL_ARG = re.compile(
    r"\b(?:QueryContext|QueryRowContext|ExecContext)\s*"
    r"\(\s*[A-Za-z_][\w.]*\s*,\s*([A-Za-z_]\w*)\s*[,)]"
)
PLAIN_SQL_ARG = re.compile(r"\b(?:Query|QueryRow|Exec)\s*\(\s*([A-Za-z_]\w*)\s*[,)]")
CONST_DECL = re.compile(
    r'^[ \t]*(?:const[ \t]+|var[ \t]+)?([A-Za-z_]\w*)[ \t]*(?:string[ \t]*)?=[ \t]*'
    r'("(?:[^"\\]|\\.)*"|`[^`]*`)',
    re.MULTILINE,
)


class AllowlistEntry(NamedTuple):
    """One hand-asserted exception, scoped to a single function."""

    file: str
    function: str
    reason: str
    date: str


# Functions that legitimately reach tenant data without a function-level pin,
# each with the reason it is safe. Keep this list short and justified; it is the
# only way to bypass the guard, so an unexplained entry defeats it. An entry
# exempts exactly one named function: the rest of the file is still scanned, so a
# new unpinned read in a sibling function is caught. Every entry is a
# ``(file, function)`` pair, never a bare file and never a ``with*Tx`` helper.
ALLOWED: tuple[AllowlistEntry, ...] = (
    AllowlistEntry(
        file="packages/privacyaudit/ledger.go",
        function="SetCurrentOrgID",
        reason=(
            "Owner-DSN CLI (infra/scripts/cmd/privacy-audit-verify) sets "
            "app.current_org_id for its ibex_core.privacy_audit_ledger "
            "verification under the owner login; it never serves a tenant "
            "request."
        ),
        date="2026-12-06",
    ),
    AllowlistEntry(
        file="packages/privacyaudit/ledger.go",
        function="listDistinctOrgs",
        reason=(
            "Reached only from tests today: ResolveOrgs returns before it when a "
            "filter is set, and the owner-DSN CLI's no-filter path calls the "
            "SECURITY DEFINER ibex_core.privacy_audit_list_orgs() instead of this "
            "ibex_core.privacy_audit_ledger read. No service imports the package; "
            "its only production consumer is that owner-DSN CLI."
        ),
        date="2026-12-06",
    ),
    AllowlistEntry(
        file="packages/privacyaudit/ledger.go",
        function="LoadEntries",
        reason=(
            "Owner-DSN CLI reads ibex_core.privacy_audit_ledger under the owner "
            "login to verify the hash chain; it never serves a tenant request."
        ),
        date="2026-12-06",
    ),
)

# Test code sets the GUC to *simulate* a tenant and asserts on it; it is not a
# production read path and pinning it would test the pin with the pin. Test
# support packages (``relaytest``, ``testutil``) are imported only by tests and
# are skipped for the same reason.
SKIP_SUFFIXES = ("_test.go",)
SKIP_SEGMENTS = (
    "/tests/",
    "/testdata/",
    "/.venv/",
    "/build/",
    "/relaytest/",
    "/testutil/",
)
# Benchmark harnesses run against an owner DSN by design, like the privacy-audit
# CLI: they seed and measure, they do not serve a tenant request.
SKIP_PREFIXES = ("benchmarks/",)


@dataclass
class Unit:
    """One function or func literal, with its own body span and children."""

    name: str | None
    kind: str
    params: str
    body: tuple[int, int]
    callee: str | None = None
    children: list["Unit"] = field(default_factory=list)


def _is_keyword(text: str, index: int, word: str) -> bool:
    if not text.startswith(word, index):
        return False
    before = text[index - 1] if index > 0 else " "
    after = text[index + len(word)] if index + len(word) < len(text) else " "
    return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")


def _skip_space(text: str, index: int, limit: int) -> int:
    while index < limit and text[index].isspace():
        index += 1
    return index


def _skip_group(masked: str, index: int, opening: str, closing: str) -> int:
    """Offset just past the balanced group at ``index``; -1 when unbalanced."""
    end = _match_pair(masked, index, opening, closing)
    if end == -1:
        return -1
    return _skip_space(masked, end + 1, len(masked))


def _skip_optional_group(masked: str, index: int, opening: str, closing: str) -> int:
    """Offset past a group when one opens at ``index``; ``index`` when none does."""
    if index >= len(masked) or masked[index] != opening:
        return index
    return _skip_group(masked, index, opening, closing)


def _parse_decl(masked: str, start: int) -> Unit | None:
    """Parse a top-level ``func`` declaration starting at ``start``."""
    index = _skip_space(masked, start + len("func"), len(masked))
    receiver = ""
    if masked[index:index + 1] == "(":
        end = _match_pair(masked, index, "(", ")")
        if end == -1:
            return None
        receiver = masked[index:end + 1]
        index = _skip_space(masked, end + 1, len(masked))
    signature = _parse_signature(masked, index)
    if signature is None:
        return None
    name, params, params_end = signature
    body = _find_body(masked, params_end + 1, len(masked))
    if body is None:
        return None
    # The receiver joins the params so a method on a transaction-carrying
    # wrapper is recognized like a *sql.Tx parameter.
    return Unit(name=name, kind="decl", params=receiver + params, body=body)


def _parse_signature(masked: str, index: int) -> tuple[str, str, int] | None:
    """Name, parameter text, and the params' closing offset of a declaration."""
    match = IDENT.match(masked, index)
    if match is None:
        return None
    name = match.group(0)
    index = _skip_space(masked, match.end(), len(masked))
    index = _skip_optional_group(masked, index, "[", "]")
    if index < 0:
        return None
    if index >= len(masked) or masked[index] != "(":
        return None
    params_end = _match_pair(masked, index, "(", ")")
    if params_end == -1:
        return None
    return name, masked[index:params_end + 1], params_end


TYPE_STRUCT = re.compile(r"\btype\s+([A-Za-z_]\w*)\s+struct\s*\{")
TYPE_WORD = re.compile(r"(?<![A-Za-z0-9_])(?:interface|struct)\s*$")
# One struct field that holds a transaction: a named field (``tx *sql.Tx``) or
# an embedded ``*sql.Tx``, whose promoted name is ``Tx``.
TX_FIELD = re.compile(r"^(?:(?P<name>[A-Za-z_]\w*)\s+)?\*sql\.Tx\b")


def _tx_wrapper_types(masked: str) -> dict[str, set[str]]:
    """Same-file struct types with a ``*sql.Tx`` field, mapped to the field name.

    The field name is what a method must reference before it can be assumed to
    use the caller's transaction. A struct that merely carries a tx is not
    evidence that a given method uses it: the method may ignore the field and
    open a fresh, unpinned transaction, so the body is checked separately.
    """
    wrappers: dict[str, set[str]] = {}
    for match in TYPE_STRUCT.finditer(masked):
        start = match.end() - 1
        end = _match_pair(masked, start, "{", "}")
        if end == -1:
            continue
        fields = _tx_field_names(masked[start:end + 1])
        if fields:
            wrappers[match.group(1)] = fields
    return wrappers


def _tx_field_names(struct_body: str) -> set[str]:
    """Names of the ``*sql.Tx`` fields declared inside one struct body."""
    names: set[str] = set()
    for line in struct_body.splitlines():
        match = TX_FIELD.match(line.strip())
        if match is not None:
            names.add(match.group("name") or "Tx")
    return names


def _find_body(masked: str, index: int, limit: int) -> tuple[int, int] | None:
    """Span of the body block that opens between ``index`` and ``limit``."""
    body_start = _find_brace(masked, index, limit)
    if body_start == -1:
        return None
    body_end = _match_pair(masked, body_start, "{", "}")
    return (body_start, body_end) if body_end != -1 else None


def _find_brace(masked: str, index: int, limit: int) -> int:
    """Offset of the ``{`` that opens outside every paren and bracket group.

    A ``{`` inside a parameter list or a generic constraint belongs to a type,
    not to the body, so the scan ignores it until both groups close. An inline
    ``interface{...}`` or ``struct{...}`` result type is skipped the same way.
    """
    parens = 0
    brackets = 0
    for cursor in range(index, limit):
        char = masked[cursor]
        parens += _nesting_delta(char, "(", ")")
        brackets += _nesting_delta(char, "[", "]")
        if char == "{" and _at_top_level(parens, brackets):
            return _brace_or_nested(masked, cursor, limit)
    return -1


def _brace_or_nested(masked: str, cursor: int, limit: int) -> int:
    """The body brace at ``cursor``, or the body found after a type group."""
    if TYPE_WORD.search(masked, 0, cursor) is None:
        return cursor
    end = _skip_group(masked, cursor, "{", "}")
    return _find_brace(masked, end, limit) if end != -1 else -1


def _at_top_level(parens: int, brackets: int) -> bool:
    """True when no paren or bracket group is open."""
    return parens == 0 and brackets == 0


def _callee_before(masked: str, position: int) -> str | None:
    """Name of the call whose argument list contains ``position``, if any."""
    index = position - 1
    while index >= 0 and masked[index].isspace():
        index -= 1
    if index < 0 or masked[index] not in "(,":
        return None
    opening = _open_paren_of(masked, index)
    if opening == -1:
        return None
    match = re.search(r"([A-Za-z_]\w*)\s*$", masked[max(0, opening - 120):opening])
    return match.group(1) if match else None


def _open_paren_of(masked: str, index: int) -> int:
    """Offset of the ``(`` that opens the argument list closed at ``index``."""
    depth = 0
    for cursor in range(index, -1, -1):
        char = masked[cursor]
        if char == ")":
            depth += 1
        elif char == "(" and depth == 0:
            return cursor
        elif char == "(":
            depth -= 1
    return -1


def _find_literals(masked: str, body: tuple[int, int]) -> list[Unit]:
    """Func literals directly inside ``body`` (nested literals belong to them)."""
    units: list[Unit] = []
    index = body[0] + 1
    while index < body[1]:
        unit = _next_literal(masked, index, body[1])
        if unit is None:
            index += 1
            continue
        units.append(unit)
        index = unit.body[1] + 1
    return units


def _next_literal(masked: str, index: int, limit: int) -> Unit | None:
    """The func literal whose ``func`` keyword sits at ``index``, if it has a body."""
    if not _is_keyword(masked, index, "func"):
        return None
    if not _is_literal_context(masked, index):
        return None
    cursor = _skip_space(masked, index + len("func"), limit)
    if cursor >= limit or masked[cursor] != "(":
        return None
    params_end = _match_pair(masked, cursor, "(", ")")
    if params_end == -1:
        return None
    body = _find_body(masked, params_end + 1, limit)
    if body is None:
        return None
    return Unit(
        name=None,
        kind="literal",
        params=masked[cursor:params_end + 1],
        body=body,
        callee=_callee_before(masked, index),
    )


# Characters that put a func keyword in expression position. A func keyword
# preceded by an identifier is a function *type* (``var hook func()``), whose
# following block is unrelated code, not its body.
LITERAL_PREFIXES = frozenset("=(,:{;")
LITERAL_KEYWORDS = frozenset({"return", "go", "defer", "case"})


def _is_literal_context(masked: str, index: int) -> bool:
    """True when the ``func`` at ``index`` is a literal, not a function type."""
    before = masked[:index].rstrip()
    if not before:
        return True
    if before[-1] in LITERAL_PREFIXES:
        return True
    word = re.search(r"([A-Za-z_]\w*)$", before)
    if word is None:
        return False
    return word.group(1) in LITERAL_KEYWORDS


def _package_literals(masked: str) -> list[Unit]:
    """Top-level ``var X = func(...) {...}`` literals, each its own unit."""
    units: list[Unit] = []
    depth = 0
    for index, char in enumerate(masked):
        units.extend(_package_literal_at(masked, index, depth))
        depth += _nesting_delta(char, "{", "}")
    return units


def _package_literal_at(masked: str, index: int, depth: int) -> list[Unit]:
    """The unit for a package-level ``func`` keyword at ``index``, if any."""
    if depth != 0:
        return []
    if not _is_keyword(masked, index, "func"):
        return []
    unit = _next_literal(masked, index, len(masked))
    if unit is None:
        return []
    return [unit]


def _attach_children(unit: Unit, masked: str) -> None:
    unit.children = _find_literals(masked, unit.body)
    for child in unit.children:
        _attach_children(child, masked)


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


def _unit_text(nocomment: str, masked: str, unit: Unit, consts: dict[str, str]) -> str:
    """The unit's own text plus any package SQL constants it executes."""
    text = _own_text(nocomment, unit)
    own = _own_masked(masked, unit)
    names = CONTEXT_SQL_ARG.findall(own) + PLAIN_SQL_ARG.findall(own)
    values = [consts[name] for name in dict.fromkeys(names) if name in consts]
    return "\n".join([text] + values)


def _pinned(text: str) -> bool:
    if PIN_ORG.search(text) or PIN_WRAPPER.search(text):
        return True
    return bool(ROLE_PIN.search(text)) and bool(GUC_WRITE.search(text))


def _line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


def _unit_problems(text: str, exempt: bool) -> list[str]:
    pinned = _pinned(text)
    problems: list[str] = []
    if GUC_WRITE.search(text) and not pinned:
        problems.append("writes app.current_org_id without pinning a tenant role")
    if pinned or exempt:
        return problems
    reads = TENANT_WRITE.findall(text) + TENANT_READ.findall(text)
    if reads:
        tables = ", ".join(f"ibex_core.{name}" for name in dict.fromkeys(reads))
        problems.append(f"reads or writes {tables} without pinning a tenant role")
    return problems


def _declarations(masked: str) -> list[Unit]:
    """Top-level ``func`` declarations; bodies are skipped as they are parsed."""
    units: list[Unit] = []
    depth = 0
    index = 0
    length = len(masked)
    while index < length:
        char = masked[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif _starts_decl(masked, index, depth):
            index = _collect_decl(masked, index, units)
            continue
        index += 1
    return units


def _starts_decl(masked: str, index: int, depth: int) -> bool:
    """True when a top-level ``func`` keyword starts at ``index``."""
    if depth != 0:
        return False
    return _is_keyword(masked, index, "func")


def _collect_decl(masked: str, index: int, units: list[Unit]) -> int:
    """Append the declaration at ``index``; return the offset just past it."""
    unit = _parse_decl(masked, index)
    if unit is None:
        return index + 1
    units.append(unit)
    return unit.body[1] + 1


@dataclass
class _Scan:
    """One file's text and units, plus the facts an exemption decision needs."""

    path: str
    source: str
    masked: str
    nocomment: str
    consts: dict[str, str]
    tx_wrappers: dict[str, set[str]]
    roots: list[Unit]
    allowed: set[str]
    pinned: dict[int, bool]
    callers: dict[str, list[Unit]]
    trusted: dict[int, bool] = field(default_factory=dict)
    visiting: set[int] = field(default_factory=set)

    @classmethod
    def load(cls, path: str) -> "_Scan":
        """Read one Go file and collect the facts a scan of it needs."""
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        masked, nocomment = lex(source)
        consts = _package_consts(masked, nocomment)
        roots = _declarations(masked) + _package_literals(masked)
        for root in roots:
            _attach_children(root, masked)
        units = _flatten(roots)
        return cls(
            path=path,
            source=source,
            masked=masked,
            nocomment=nocomment,
            consts=consts,
            tx_wrappers=_tx_wrapper_types(masked),
            roots=roots,
            allowed={entry.function for entry in ALLOWED if entry.file == path},
            pinned=_pinned_units(nocomment, masked, units, consts),
            callers=_caller_graph(masked, units, _decl_names(units)),
        )

    def violations(self) -> list[str]:
        """Every violation in the file, in the order the guard reports them."""
        messages: list[str] = []
        for unit in _scan_order(self.roots):
            if _is_allowlisted(unit, self.allowed):
                continue
            messages.extend(self._describe(unit))
        return messages

    def _describe(self, unit: Unit) -> list[str]:
        """The violation messages for one unit, in the guard's report format."""
        text = _unit_text(self.nocomment, self.masked, unit, self.consts)
        prefix = f"{self.path}:{_line_of(self.source, unit.body[0])}: {_label(unit)}"
        problems = _unit_problems(text, self.exempt(unit))
        return [f"{prefix} {problem}" for problem in problems]

    def exempt(self, unit: Unit) -> bool:
        """True when the unit needs no pin of its own (an assumed caller pins)."""
        if _is_allowlisted(unit, self.allowed):
            return True
        body = _own_masked(self.masked, unit)
        if not _shape_exempt(unit, self.tx_wrappers, body):
            return False
        if unit.kind == "literal":
            return True
        return self._trusted_by_callers(unit)

    def _trusted_by_callers(self, unit: Unit) -> bool:
        """Memoized caller-graph check; a cycle in that graph is not trusted."""
        key = id(unit)
        if key in self.trusted:
            return self.trusted[key]
        if key in self.visiting:
            return False
        self.visiting.add(key)
        trusted = self._all_callers_trusted(unit)
        self.visiting.discard(key)
        self.trusted[key] = trusted
        return trusted

    def _all_callers_trusted(self, unit: Unit) -> bool:
        """True when every in-file caller is itself pinned or exempt."""
        callers = self.callers.get(unit.name or "", [])
        return all(self._caller_trusted(caller, unit) for caller in callers)

    def _caller_trusted(self, caller: Unit, unit: Unit) -> bool:
        """True when ``caller`` pins the transaction before calling ``unit``."""
        if caller is unit:
            return True
        return (
            self.pinned[id(caller)]
            or self.exempt(caller)
            or _tx_conduit(caller, self.tx_wrappers)
        )


def _tx_conduit(unit: Unit, tx_wrappers: dict[str, set[str]]) -> bool:
    """True for an unexported unit that receives a transaction from its caller.

    Such a unit can pass the transaction to another helper, so it is a trusted
    *caller* in the exemption graph even when its own body never touches the tx
    field: a pass-through method has no tenant access to report. It is not
    exempt from being scanned itself; a direct unpinned read in its own body is
    still a violation.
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


def _flatten(roots: list[Unit]) -> list[Unit]:
    """Every unit, parents before their children."""
    units: list[Unit] = []
    for root in roots:
        units.append(root)
        units.extend(_flatten(root.children))
    return units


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
    """Declaration names called in ``text``, excluding the unit's own name."""
    return [
        name
        for name in decl_names
        if name != own_name and re.search(rf"\b{re.escape(name)}\s*\(", text)
    ]


def _pinned_units(
    nocomment: str, masked: str, units: list[Unit], consts: dict[str, str]
) -> dict[int, bool]:
    """Whether each unit's own text (nested literals removed) pins the role."""
    return {id(unit): _pinned(_unit_text(nocomment, masked, unit, consts)) for unit in units}


def _scan_order(roots: list[Unit]) -> list[Unit]:
    """Units in report order: a depth-first walk that includes every child.

    An allowlisted root stays in the walk so its nested func literals are
    reached; the caller skips only the root's own violations.
    """
    stack = list(roots)
    order: list[Unit] = []
    while stack:
        unit = stack.pop()
        order.append(unit)
        stack.extend(unit.children)
    return order


def _label(unit: Unit) -> str:
    """The function name, or the placeholder a func literal is reported under."""
    return unit.name if unit.name is not None else "<func literal>"


def tenant_pin_violations(path: str) -> list[str]:
    """Human-readable violations for one Go file, empty when it is clean.

    An allowlisted function is skipped by name; every other function in the same
    file is still scanned. An unexported ``*sql.Tx`` helper is exempt only when
    every caller visible in this file is pinned or exempt.
    """
    return _Scan.load(path).violations()


def tracked_go_files() -> list[str]:
    """Every tracked Go file; the rule is per function, not per GUC literal."""
    git = shutil.which("git")
    if git is None:
        sys.exit("check-tenant-pin: git is required to enumerate tracked files")
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
    out = subprocess.run(  # nosec B603 B607
        [git, "ls-files", "-z", "--", "*.go"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        sys.exit(f"check-tenant-pin: git ls-files failed: {out.stderr.strip()}")
    return [path for path in out.stdout.split("\0") if path]


def tracked_guc_python_files() -> list[str]:
    """Python files that write the GUC; Python keeps the legacy file-scope rule."""
    git = shutil.which("git")
    if git is None:
        sys.exit("check-tenant-pin: git is required to enumerate tracked files")
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
    out = subprocess.run(  # nosec B603 B607
        [git, "grep", "-l", "-e", "app.current_org_id", "--", "*.py"],
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode not in (0, 1):
        sys.exit(f"check-tenant-pin: git grep failed: {out.stderr.strip()}")
    return [line for line in out.stdout.splitlines() if line]


def is_skipped(path: str) -> bool:
    """True when the file is test code, build output, or an owner-DSN harness.

    The allowlist is intentionally not consulted here: an allowlisted file is
    still scanned, and ``tenant_pin_violations`` exempts only the named
    function.
    """
    if path.endswith(SKIP_SUFFIXES):
        return True
    if path.startswith(SKIP_PREFIXES):
        return True
    return any(segment in path for segment in SKIP_SEGMENTS)


def sets_org_guc_without_pin(path: str) -> bool:
    """Legacy file-scope rule for Python: GUC writer with no role pin at all."""
    with open(path, encoding="utf-8") as handle:
        body = handle.read()
    return bool(GUC_WRITE.search(body)) and not ROLE_PIN.search(body)


def _go_violations() -> list[str]:
    """Violations from every tracked Go file the rule applies to."""
    violations: list[str] = []
    for path in tracked_go_files():
        if not is_skipped(path):
            violations.extend(tenant_pin_violations(path))
    return violations


def _python_violations() -> list[str]:
    """Violations from the legacy file-scope rule that Python files still use."""
    violations: list[str] = []
    for path in tracked_guc_python_files():
        if is_skipped(path):
            continue
        if sets_org_guc_without_pin(path):
            violations.append(
                f"{path}: writes app.current_org_id without pinning a tenant role"
            )
    return violations


def _report_clean() -> None:
    """Print the success message the guard has always printed."""
    print(
        "check-tenant-pin: scanned Go functions pin the role, or are exempt by the "
        "documented heuristic (same-file and syntactic; see known limits)"
    )


def _report_violations(violations: list[str]) -> None:
    """Print every violation and the fix, to stderr."""
    print(
        "check-tenant-pin: these functions reach tenant data without pinning a "
        "tenant role:",
        file=sys.stderr,
    )
    for violation in violations:
        print(f"  {violation}", file=sys.stderr)
    print(
        "\nPin in the same function: call pgtenant.PinOrg, call the package's "
        "setOrgRLS/setOrgScope wrapper, or issue both SET LOCAL ROLE ibex_app and "
        "set_config('app.current_org_id', ...). A definer call needs an ALLOWED "
        "entry in infra/scripts/check-tenant-pin.py naming the file, the "
        "function, the ibex_core object it relies on, and a date.",
        file=sys.stderr,
    )


def main() -> int:
    violations = _go_violations() + _python_violations()
    if not violations:
        _report_clean()
        return 0
    _report_violations(violations)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
