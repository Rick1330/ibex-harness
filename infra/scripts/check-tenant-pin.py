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
  kept so an unpinned ``set_config`` is still a hard failure). GUC-write
  detection does not require a full pin statement: an aliased call
  (``... AS org_id``) still writes the GUC, so it is still reported.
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
a tenant pin, because that role can bypass RLS. Comments and non-SQL string
literals are dropped before matching, so a commented-out pin, or a log line that
merely names a pin symbol, does not count. A string literal counts only when it
is a full pin statement -- the ``SET LOCAL ROLE ibex_app`` and/or
``set_config('app.current_org_id', ...)`` statement, anchored end to end, with no
Go format verb that marks it as prose. That keeps a pin the function builds and
hands to a helper, such as ``LoadOrg``'s statement slice, while rejecting a log
line that names both symbols.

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
  itself pinned, exempt, or a transaction conduit whose own callers are trusted.
  A pass-through that merely carries a transaction cannot launder trust for a
  caller that was already rejected. A helper reached from an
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

The Go parser, the file selection, the allowlist, and the CLI are here; the
detection rules -- const resolution, the pin/GUC predicates, the exemption
predicates, and the caller-graph helpers -- live in ``tenant_pin_rules.py``.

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
# The parsing surface stays importable from this module: the tests import
# ``lex``, ``_match_pair`` and ``_declarations`` here, and the move did not
# change that entry point. ``_blank`` is re-exported only.
from tenant_pin_lexer import _blank, _match_pair, _nesting_delta, lex  # noqa: F401,E402
from tenant_pin_rules import (  # noqa: E402
    GUC_WRITE,
    ROLE_PIN,
    Unit,
    _caller_graph,
    _decl_names,
    _is_allowlisted,
    _own_masked,
    _package_consts,
    _pinned_units,
    _shape_exempt,
    _tx_conduit,
    _unit_guc_text,
    _unit_pin_text,
    _unit_problems,
    _unit_read_text,
)


IDENT = re.compile(r"[A-Za-z_]\w*")
TYPE_STRUCT = re.compile(r"\btype\s+([A-Za-z_]\w*)\s+struct\s*\{")
TYPE_WORD = re.compile(r"(?<![A-Za-z0-9_])(?:interface|struct)\s*$")
# One struct field that holds a transaction: a named field (``tx *sql.Tx``) or
# an embedded ``*sql.Tx``, whose promoted name is ``Tx``.
TX_FIELD = re.compile(r"^(?:(?P<name>[A-Za-z_]\w*)\s+)?\*sql\.Tx\b")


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


def _line_of(source: str, offset: int) -> int:
    return source.count("\n", 0, offset) + 1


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
    def load(cls, path: str, allow: set[str]) -> "_Scan":
        """Read one Go file and collect the facts a scan of it needs.

        ``allow`` is the set of function names the allowlist exempts in this
        file. The caller resolves it from ``ALLOWED``, so the allowlist is read
        at call time and the policy stays in one place.
        """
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
            allowed=set(allow),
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
        pin_text = _unit_pin_text(self.nocomment, self.masked, unit, self.consts)
        guc_text = _unit_guc_text(pin_text, self.nocomment, unit)
        read_text = _unit_read_text(self.nocomment, self.masked, unit, self.consts)
        prefix = f"{self.path}:{_line_of(self.source, unit.body[0])}: {_label(unit)}"
        problems = _unit_problems(pin_text, guc_text, read_text, self.exempt(unit))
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
        """True when ``caller`` already pins the transaction it passes on.

        A transaction conduit launders trust only when its own callers are
        trusted: a conduit reached from an unpinned exported function was
        rejected, and that rejection must reach the callee. A conduit is not
        itself exempt from scanning, so a direct read in its own body is still
        reported.
        """
        if caller is unit:
            return True
        if self.pinned[id(caller)] or self.exempt(caller):
            return True
        return _tx_conduit(caller, self.tx_wrappers) and self._trusted_by_callers(
            caller
        )


def _flatten(roots: list[Unit]) -> list[Unit]:
    """Every unit, parents before their children."""
    units: list[Unit] = []
    for root in roots:
        units.append(root)
        units.extend(_flatten(root.children))
    return units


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


def _allowed_functions(path: str) -> set[str]:
    """Function names the allowlist exempts in ``path``."""
    return {entry.function for entry in ALLOWED if entry.file == path}


def tenant_pin_violations(path: str) -> list[str]:
    """Human-readable violations for one Go file, empty when it is clean.

    The scan lives in ``tenant_pin_rules.py`` and the parser here; this wrapper
    supplies the allowlist, which is authored in this file. An allowlisted
    function is skipped by name; every other function in the same file is still
    scanned. An unexported ``*sql.Tx`` helper is exempt only when every caller
    visible in this file is pinned or exempt.
    """
    return _Scan.load(path, _allowed_functions(path)).violations()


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


def _go_violations() -> tuple[list[str], list[str]]:
    """Violations from tracked Go files, and tracked paths with no file.

    ``git ls-files`` still names a file after it is deleted from the working
    tree. A missing path is not skipped: a sparse or broken checkout would then
    hide an unpinned read, so it is returned as a hard failure instead.
    """
    violations: list[str] = []
    missing: list[str] = []
    for path in tracked_go_files():
        if is_skipped(path):
            continue
        if not Path(path).is_file():
            missing.append(path)
            continue
        violations.extend(tenant_pin_violations(path))
    return violations, missing


def _report_missing(paths: list[str]) -> None:
    """Report tracked paths with no working-tree file, and why that fails closed."""
    for path in paths:
        print(
            "check-tenant-pin: tracked file missing from the working tree: "
            f"{path}",
            file=sys.stderr,
        )
    print(
        "check-tenant-pin: failing closed: a sparse or broken checkout must not "
        "hide an unpinned read; restore the file (git checkout -- <path>) or "
        "update the index.",
        file=sys.stderr,
    )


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
    go_violations, missing = _go_violations()
    violations = go_violations + _python_violations()
    if missing:
        _report_missing(missing)
    if violations:
        _report_violations(violations)
    if violations or missing:
        return 1
    _report_clean()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
