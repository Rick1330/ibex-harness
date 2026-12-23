#!/usr/bin/env python3
"""Console reporting helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import sys


def report_missing(paths: list[str]) -> None:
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


def report_clean() -> None:
    """Print the success message the guard has always printed."""
    print(
        "check-tenant-pin: scanned Go functions pin the role, or are exempt by the "
        "documented heuristic (same-file and syntactic; see known limits)"
    )


def report_violations(violations: list[str]) -> None:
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
