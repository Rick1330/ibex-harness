"""Ninth-pass guard regression and scaling tests."""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_ninth import (
    NINTH_CASES,
    NINTH_CLEAN_CASES,
)
from tests.unit.s14_message_guard import ScanResult, scan


def _write_sources(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for filename, source in files.items():
        ast.parse(source)
        compile(source, filename, "exec")
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


def _matches_violation(
    violation: dict[str, object],
    filename: str,
    kind: str,
    expectation: tuple[str | None, tuple[str, ...] | None],
) -> bool:
    expected_expr, expected_unresolved = expectation
    if violation["file"] != filename or violation["kind"] != kind:
        return False
    if expected_expr is not None and violation["message_expr"] != expected_expr:
        return False
    return not (
        expected_unresolved is not None
        and tuple(violation["unresolved"]) != expected_unresolved
    )


def _assert_flagged(
    result: ScanResult,
    filename: str,
    kind: str,
    expectation: tuple[str | None, tuple[str, ...] | None],
) -> None:
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    matches = [
        v
        for v in result.violations
        if _matches_violation(v, filename, kind, expectation)
    ]
    assert matches, result.violations


@pytest.mark.parametrize("name", sorted(NINTH_CASES))
def test_ninth_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind, expr, unresolved = NINTH_CASES[name]
    result = scan(_write_sources(tmp_path / name, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(NINTH_CLEAN_CASES))
def test_ninth_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = scan(
        _write_sources(tmp_path / name, NINTH_CLEAN_CASES[name])
    )
    assert result.violations == []


def _class_scaling_source(statements: int) -> str:
    lines = [
        "import os",
        'LABEL = os.environ.get("X", "")',
        "class C:",
    ]
    for index in range(statements):
        lines.append(f"    v{index} = LABEL")
    lines.append(f"    exc = ValueError(v{statements - 1})")
    return "\n".join(lines) + "\n"


def _timed_class_scan(tmp_path: Path, statements: int) -> tuple[ScanResult, float]:
    root = _write_sources(
        tmp_path / f"class_scale_{statements}",
        {"case.py": _class_scaling_source(statements)},
    )
    started = time.perf_counter()
    result = scan(root)
    return result, time.perf_counter() - started


def test_class_prefix_scan_scales_without_cubic_blowup(
    tmp_path: Path,
) -> None:
    small_result, small_elapsed = _timed_class_scan(tmp_path, 50)
    large_result, large_elapsed = _timed_class_scan(tmp_path, 200)
    _assert_flagged(
        small_result,
        "case.py",
        "exception_call",
        ("v49", ("LABEL",)),
    )
    _assert_flagged(
        large_result,
        "case.py",
        "exception_call",
        ("v199", ("LABEL",)),
    )
    allowed = max(12.0 * small_elapsed, 1.0)
    assert large_elapsed <= allowed, (
        f"200-statement scan {large_elapsed:.4f}s vs "
        f"50-statement {small_elapsed:.4f}s (allowed {allowed:.4f}s)"
    )
    assert large_elapsed <= 5.0, (
        f"200-statement scan took {large_elapsed:.4f}s"
    )
