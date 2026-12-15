"""Entry point for the S14 memory exception-message guard."""

from __future__ import annotations

from pathlib import Path

from .checks import run_checks
from .loading import load_state
from .models import ScanResult, ScanState, Site


def _build_result(state: ScanState) -> ScanResult:
    violations = sorted(
        (item.as_dict() for item in state.violations),
        key=_sort_key,
    )
    return ScanResult(
        root=str(state.root),
        scanned_files=sorted(state.by_relative),
        sites=state.sites,
        violations=violations,
    )


def _sort_key(item: dict[str, object]) -> tuple[str, int, str, str]:
    return (
        str(item["file"]),
        int(item["line"]),  # type: ignore[arg-type]
        str(item["kind"]),
        str(item["message_expr"]),
    )


def _load_violation(error: str) -> Site:
    return Site(file="", line=0, kind=error, function="<root>")


def scan(root: Path) -> ScanResult:
    state = ScanState(root=root.resolve())
    error = load_state(state)
    if error is not None:
        site = _load_violation(error)
        state.report(site.violation("", (error,)))
        return _build_result(state)
    run_checks(state)
    return _build_result(state)
