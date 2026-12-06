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

A reference immediately followed by ``(`` is a SECURITY DEFINER call, not a
table read, and is out of scope here; the definer owns the access decision.

What counts as a pin
--------------------
A function is pinning when its own body contains ``pgtenant.PinOrg``, calls the
package's pin wrapper (``setOrgRLS`` or ``setOrgScope``), or issues both
``SET LOCAL ROLE ibex_app`` and ``set_config('app.current_org_id', ...)``. Only
``ibex_app`` counts: ``SET LOCAL ROLE ibex_service`` (or any other role) is not
a tenant pin, because that role can bypass RLS. Comments are dropped before
matching, so a commented-out pin does not count; the SQL string the code
actually executes is what matches.

What the exemptions assume (they do not prove a pin)
----------------------------------------------------
Two shapes are exempt, and both are assumptions about the caller. Neither is
evidence in the callee:

* A func literal passed to one of the pinning helpers is assumed to run after
  that helper issued ``SET LOCAL ROLE ibex_app`` and then the GUC. The exempt set is
  ``withTenant``, ``withOrgReadTx``, ``withOrgTx``, and ``withClaimTx`` -- each
  body was read and confirmed to pin. ``withReaderTx`` and ``withTx`` do **not**
  pin (``services/auth/internal/repository/tenant.go:44-50``); a literal passed
  to either is scanned like any other code, not exempted.
* An unexported helper that takes a ``*sql.Tx`` parameter is assumed to receive
  a transaction its caller already pinned. It is exempt only when every caller
  visible in the same file is itself pinned or exempt. A helper reached from an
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
from typing import NamedTuple

GUC_WRITE = re.compile(r"set_config\(\s*'app\.current_org_id'")
# Only ibex_app enforces the RLS policies. ibex_service and the other capability
# roles can bypass them, so a SET LOCAL ROLE for any other role is not a pin.
ROLE_PIN = re.compile(r"SET\s+LOCAL\s+ROLE\s+ibex_app\b", re.IGNORECASE)
PIN_ORG = re.compile(r"pgtenant\.PinOrg")
# The package-local wrappers around pgtenant.PinOrg. A call to one pins the
# transaction exactly as the direct call does; listing them keeps the few
# packages that wrap the pin from needing a separate allowlist entry.
PIN_WRAPPER = re.compile(r"\b(?:setOrgRLS|setOrgScope)\s*\(")
# A table reference is a schema-qualified identifier after a DML keyword. The
# negative lookahead excludes ``ibex_core.some_definer(...)``, which is a
# function call and not a table read.
TENANT_READ = re.compile(
    r"(?is)\b(?:FROM|JOIN|UPDATE|INSERT\s+INTO|DELETE\s+FROM)\s+"
    r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*\()"
)
# Helpers whose bodies were read and confirmed to issue a tenant pin before
# invoking the func literal. Only these exempt a literal:
#   withTenant     services/auth/internal/repository/tenant.go:25  (ROLE ibex_app + GUC)
#   withOrgReadTx  packages/modelpolicy/store.go:87                (setOrgRLS -> pgtenant.PinOrg)
#   withOrgTx      packages/budgetledger/ledger.go:279             (setOrgScope -> pgtenant.PinOrg)
#   withClaimTx    packages/idempotency/ledger.go:222              (pgtenant.PinOrg)
# withReaderTx and withTx do NOT pin (tenant.go:44-50); a literal passed to
# either is scanned. The match is by name, so a future helper that reuses one of
# these names is trusted on its name alone -- read its body before reusing it.
PINNING_HELPERS = frozenset({"withTenant", "withOrgReadTx", "withOrgTx", "withClaimTx"})
IDENT = re.compile(r"[A-Za-z_]\w*")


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


def _blank(chars: list[str], start: int, end: int) -> None:
    """Replace a span with spaces, preserving newlines and offsets."""
    for index in range(start, end):
        if chars[index] != "\n":
            chars[index] = " "


def lex(source: str) -> tuple[str, str]:
    """Return (masked, nocomment).

    ``masked`` has comments and every string/rune literal blanked, so braces and
    keywords inside SQL or prose cannot steer the parser. ``nocomment`` keeps
    string contents -- the SQL lives there -- while dropping comments, so a
    commented-out query is not mistaken for a live read.
    """
    masked = list(source)
    nocomment = list(source)
    length = len(source)
    index = 0
    while index < length:
        char = source[index]
        if char == "/" and index + 1 < length and source[index + 1] == "/":
            end = source.find("\n", index)
            end = length if end == -1 else end
            _blank(masked, index, end)
            _blank(nocomment, index, end)
            index = end
        elif char == "/" and index + 1 < length and source[index + 1] == "*":
            end = source.find("*/", index + 2)
            end = length if end == -1 else end + 2
            _blank(masked, index, end)
            _blank(nocomment, index, end)
            index = end
        elif char in ('"', "'"):
            end = index + 1
            while end < length:
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == char:
                    end += 1
                    break
                end += 1
            _blank(masked, index, end)
            index = end
        elif char == "`":
            end = source.find("`", index + 1)
            end = length if end == -1 else end + 1
            _blank(masked, index, end)
            index = end
        else:
            index += 1
    return "".join(masked), "".join(nocomment)


def _match_pair(text: str, start: int, opening: str, closing: str) -> int:
    depth = 0
    index = start
    length = len(text)
    while index < length:
        char = text[index]
        if char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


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


def _parse_decl(masked: str, start: int) -> Unit | None:
    """Parse a top-level ``func`` declaration starting at ``start``."""
    length = len(masked)
    index = _skip_space(masked, start + len("func"), length)
    if index < length and masked[index] == "(":
        end = _match_pair(masked, index, "(", ")")
        if end == -1:
            return None
        index = _skip_space(masked, end + 1, length)
    match = IDENT.match(masked, index)
    if match is None:
        return None
    name = match.group(0)
    index = _skip_space(masked, match.end(), length)
    if index < length and masked[index] == "[":
        end = _match_pair(masked, index, "[", "]")
        if end == -1:
            return None
        index = _skip_space(masked, end + 1, length)
    if index >= length or masked[index] != "(":
        return None
    params_end = _match_pair(masked, index, "(", ")")
    if params_end == -1:
        return None
    params = masked[index:params_end + 1]
    index = params_end + 1
    paren_depth = 0
    bracket_depth = 0
    body_start = -1
    while index < length:
        char = masked[index]
        if char == "(":
            paren_depth += 1
        elif char == ")":
            paren_depth -= 1
        elif char == "[":
            bracket_depth += 1
        elif char == "]":
            bracket_depth -= 1
        elif char == "{" and paren_depth == 0 and bracket_depth == 0:
            body_start = index
            break
        index += 1
    if body_start == -1:
        return None
    body_end = _match_pair(masked, body_start, "{", "}")
    if body_end == -1:
        return None
    return Unit(name=name, kind="decl", params=params, body=(body_start, body_end))


def _callee_before(masked: str, position: int) -> str | None:
    """Name of the call whose argument list contains ``position``, if any."""
    index = position - 1
    while index >= 0 and masked[index].isspace():
        index -= 1
    if index < 0 or masked[index] not in "(,":
        return None
    depth = 0
    cursor = index
    while cursor >= 0:
        if masked[cursor] == ")":
            depth += 1
        elif masked[cursor] == "(":
            if depth == 0:
                break
            depth -= 1
        cursor -= 1
    if cursor < 0:
        return None
    match = re.search(r"([A-Za-z_]\w*)\s*$", masked[max(0, cursor - 120):cursor])
    return match.group(1) if match else None


def _find_literals(masked: str, body: tuple[int, int]) -> list[Unit]:
    """Func literals directly inside ``body`` (nested literals belong to them)."""
    units: list[Unit] = []
    index = body[0] + 1
    while index < body[1]:
        if _is_keyword(masked, index, "func"):
            cursor = _skip_space(masked, index + len("func"), body[1])
            if cursor < body[1] and masked[cursor] == "(":
                params_end = _match_pair(masked, cursor, "(", ")")
                if params_end != -1:
                    tail = params_end + 1
                    paren_depth = 0
                    body_start = -1
                    while tail < body[1]:
                        char = masked[tail]
                        if char == "(":
                            paren_depth += 1
                        elif char == ")":
                            paren_depth -= 1
                        elif char == "{" and paren_depth == 0:
                            body_start = tail
                            break
                        tail += 1
                    if body_start != -1:
                        body_end = _match_pair(masked, body_start, "{", "}")
                        if body_end != -1:
                            units.append(
                                Unit(
                                    name=None,
                                    kind="literal",
                                    params=masked[cursor:params_end + 1],
                                    body=(body_start, body_end),
                                    callee=_callee_before(masked, index),
                                )
                            )
                            index = body_end + 1
                            continue
        index += 1
    return units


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
    reads = TENANT_READ.findall(text)
    if reads and not pinned and not exempt:
        tables = ", ".join(f"ibex_core.{name}" for name in dict.fromkeys(reads))
        problems.append(f"reads {tables} without pinning a tenant role")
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
        elif depth == 0 and _is_keyword(masked, index, "func"):
            unit = _parse_decl(masked, index)
            if unit is not None:
                units.append(unit)
                index = unit.body[1] + 1
                continue
        index += 1
    return units


def tenant_pin_violations(path: str) -> list[str]:
    """Human-readable violations for one Go file, empty when it is clean.

    An allowlisted function is skipped by name; every other function in the same
    file is still scanned. An unexported ``*sql.Tx`` helper is exempt only when
    every caller visible in this file is pinned or exempt.
    """
    with open(path, encoding="utf-8") as handle:
        source = handle.read()
    masked, nocomment = lex(source)
    roots = _declarations(masked)
    for root in roots:
        _attach_children(root, masked)

    units: list[Unit] = []

    def _collect(unit: Unit) -> None:
        units.append(unit)
        for child in unit.children:
            _collect(child)

    for root in roots:
        _collect(root)

    pinned_by_id = {id(unit): _pinned(_own_text(nocomment, unit)) for unit in units}
    allowed = {entry.function for entry in ALLOWED if entry.file == path}

    decl_names = {unit.name for unit in units if unit.kind == "decl" and unit.name}
    callers: dict[str, list[Unit]] = {name: [] for name in decl_names}
    for unit in units:
        text = _own_masked(masked, unit)
        for name in decl_names:
            if name == unit.name:
                continue
            if re.search(rf"\b{re.escape(name)}\s*\(", text):
                callers[name].append(unit)

    trusted_cache: dict[int, bool] = {}
    visiting: set[int] = set()

    def _shape_exempt(unit: Unit) -> bool:
        if unit.kind == "literal":
            return unit.callee in PINNING_HELPERS
        if unit.name is None:
            return False
        return not unit.name[0].isupper() and "*sql.Tx" in unit.params

    def _exempt(unit: Unit) -> bool:
        if unit.name is not None and unit.name in allowed:
            return True
        if not _shape_exempt(unit):
            return False
        if unit.kind == "literal":
            return True
        key = id(unit)
        if key in trusted_cache:
            return trusted_cache[key]
        if key in visiting:
            return False
        visiting.add(key)
        trusted = True
        for caller in callers.get(unit.name, []):
            if caller is unit:
                continue
            if pinned_by_id[id(caller)] or _exempt(caller):
                continue
            trusted = False
            break
        visiting.discard(key)
        trusted_cache[key] = trusted
        return trusted

    violations: list[str] = []
    stack = [root for root in roots if root.name not in allowed]
    while stack:
        unit = stack.pop()
        stack.extend(unit.children)
        text = _own_text(nocomment, unit)
        for problem in _unit_problems(text, _exempt(unit)):
            label = unit.name if unit.name is not None else "<func literal>"
            line = _line_of(source, unit.body[0])
            violations.append(f"{path}:{line}: {label} {problem}")
    return violations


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


def main() -> int:
    violations: list[str] = []
    for path in tracked_go_files():
        if is_skipped(path):
            continue
        violations.extend(tenant_pin_violations(path))
    for path in tracked_guc_python_files():
        if not is_skipped(path) and sets_org_guc_without_pin(path):
            violations.append(
                f"{path}: writes app.current_org_id without pinning a tenant role"
            )

    if not violations:
        print(
            "check-tenant-pin: scanned Go functions pin the role, or are exempt by the "
            "documented heuristic (same-file and syntactic; see known limits)"
        )
        return 0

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
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
