"""Thirteenth-pass guard regression tests."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_thirteenth import THIRTEENTH_CASES
from tests.unit.s14_guard.edge_fixtures_thirteenth_clean import (
    THIRTEENTH_CLEAN_CASES,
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


@pytest.mark.parametrize("name", sorted(THIRTEENTH_CASES))
def test_thirteenth_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind, expr, unresolved = THIRTEENTH_CASES[name]
    result = scan(_write_sources(tmp_path / name, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(THIRTEENTH_CLEAN_CASES))
def test_thirteenth_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = scan(
        _write_sources(tmp_path / name, THIRTEENTH_CLEAN_CASES[name])
    )
    assert result.violations == []
