"""CodeRabbit review edge fixtures for the S14 message guard.

Each fixture is valid Python and represents a reported bypass, crash, or
false-negative.  Clean controls guard against over-broad invalidation.
"""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_clean import (
    APP_ROOT_CLEAN_CASES,
    CLEAN_CASES,
)
from tests.unit.s14_guard.edge_fixtures_precise import PRECISE_CASES
from tests.unit.s14_guard.edge_fixtures_primary import APP_ROOT_CASES, CASES
from tests.unit.s14_message_guard import ScanResult, scan


def _write_sources(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for filename, source in files.items():
        ast.parse(source)
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root


def _scan_sources(tmp_path: Path, name: str, files: dict[str, str]) -> ScanResult:
    return scan(_write_sources(tmp_path / name, files))


def _matches_violation(violation: dict[str, object], expected: tuple) -> bool:
    filename, kind, expected_expr, expected_unresolved = expected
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
    expectation: tuple[str | None, tuple[str, ...] | None] | None = None,
) -> None:
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    expected_expr, expected_unresolved = expectation or (None, None)
    expected = (filename, kind, expected_expr, expected_unresolved)
    matches = [
        v for v in result.violations if _matches_violation(v, expected)
    ]
    assert matches, (
        f"expected {filename}:{kind} expr={expected_expr!r} "
        f"unresolved={expected_unresolved!r} in {result.violations}"
    )


@pytest.mark.parametrize("name", sorted(CASES))
def test_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind = CASES[name]
    root = tmp_path / "app" if name in APP_ROOT_CASES else tmp_path / name
    result = scan(_write_sources(root, files))
    _assert_flagged(result, filename, kind)


@pytest.mark.parametrize("name", sorted(CLEAN_CASES))
def test_review_clean_control_stays_clean(tmp_path: Path, name: str) -> None:
    root = (
        tmp_path / "app"
        if name in APP_ROOT_CLEAN_CASES
        else tmp_path / name
    )
    result = scan(_write_sources(root, CLEAN_CASES[name]))
    assert result.violations == []


@pytest.mark.parametrize("name", sorted(PRECISE_CASES))
def test_second_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind, expr, unresolved, root_name = PRECISE_CASES[name]
    root = tmp_path / root_name if root_name is not None else tmp_path / name
    result = scan(_write_sources(root, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


def test_self_alias_call_scan_is_bounded(tmp_path: Path) -> None:
    assignments = "".join(
        "    value = value\n" for _ in range(8)
    )
    source = f'''def safe(value):
{assignments}    print(value, "label")
    return value
'''
    result = _scan_sources(tmp_path, "self_alias", {"case.py": source})
    assert result.violations == []


def _branch_dag_lines(depth: int) -> list[str]:
    lines = ["def f(flag, x0):"]
    for index in range(1, depth + 1):
        lines.append(
            f"    x{index} = x{index - 1} if flag else x{index - 1}"
        )
    return lines


@pytest.mark.parametrize(
    ("name", "tail", "expect_clean"),
    [
        (
            "branch_dag",
            '    return (lambda: setattr(x{depth}, "TEXT", "raw"))',
            True,
        ),
        (
            "branch_dag_mutation",
            '    x{depth}(setattr, "TARGET", "__init__")',
            False,
        ),
    ],
)
def test_branch_dag_alias_scan_is_bounded(
    tmp_path: Path, name: str, tail: str, expect_clean: bool
) -> None:
    depth = 20
    lines = _branch_dag_lines(depth)
    lines.append(tail.format(depth=depth))
    source = "\n".join(lines) + "\n"
    started = time.perf_counter()
    result = _scan_sources(tmp_path, name, {"case.py": source})
    elapsed = time.perf_counter() - started
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    if expect_clean:
        assert result.violations == []
    assert elapsed < 0.5
