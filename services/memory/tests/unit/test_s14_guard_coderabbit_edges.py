"""CodeRabbit review edge fixtures for the S14 message guard.

Each fixture is valid Python and represents a reported bypass, crash, or
false-negative.  Clean controls guard against over-broad invalidation.
"""

from __future__ import annotations

import ast
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_clean import (
    APP_ROOT_CLEAN_CASES,
    CLEAN_CASES,
)
from tests.unit.s14_guard.edge_fixtures_precise import PRECISE_CASES
from tests.unit.s14_guard.edge_fixtures_primary import APP_ROOT_CASES, CASES
from tests.unit.s14_guard.edge_fixtures_sixth import (
    SIXTH_CASES,
    SIXTH_CLEAN_CASES,
)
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


@pytest.mark.parametrize("name", sorted(SIXTH_CASES))
def test_sixth_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind, expr, unresolved = SIXTH_CASES[name]
    result = scan(_write_sources(tmp_path / name, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(SIXTH_CLEAN_CASES))
def test_sixth_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = scan(_write_sources(tmp_path / name, SIXTH_CLEAN_CASES[name]))
    assert result.violations == []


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


_MAX_LINEAR_FACTOR = 8.0
_SCALING_FLOOR_SECONDS = 1.0
_MAX_DEPTH20_SECONDS = 5.0


def _scan_timed(root: Path) -> tuple[ScanResult, float]:
    started = time.perf_counter()
    result = scan(root)
    return result, time.perf_counter() - started


def _assert_depth_scaling(
    tmp_path: Path,
    name: str,
    source_for_depth: Callable[[int], str],
) -> tuple[ScanResult, ScanResult]:
    small_root = _write_sources(
        tmp_path / f"{name}_8", {"case.py": source_for_depth(8)}
    )
    large_root = _write_sources(
        tmp_path / f"{name}_20", {"case.py": source_for_depth(20)}
    )
    small_result, small_elapsed = _scan_timed(small_root)
    large_result, large_elapsed = _scan_timed(large_root)
    allowed = max(
        _MAX_LINEAR_FACTOR * small_elapsed,
        _SCALING_FLOOR_SECONDS,
    )
    assert large_elapsed <= allowed, (
        f"depth-20 scan took {large_elapsed:.4f}s vs depth-8 "
        f"{small_elapsed:.4f}s (allowed {allowed:.4f}s)"
    )
    assert large_elapsed <= _MAX_DEPTH20_SECONDS, (
        f"depth-20 scan took {large_elapsed:.4f}s "
        f"(cap {_MAX_DEPTH20_SECONDS:.4f}s)"
    )
    return small_result, large_result


def _branch_dag_source(depth: int, tail: str) -> str:
    lines = _branch_dag_lines(depth)
    lines.append(tail.format(depth=depth))
    return "\n".join(lines) + "\n"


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
    small_result, result = _assert_depth_scaling(
        tmp_path,
        name,
        lambda depth: _branch_dag_source(depth, tail),
    )
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    assert not any(
        v["kind"] == "syntax_error" for v in small_result.violations
    )
    if expect_clean:
        assert result.violations == []
    else:
        _assert_flagged(
            result,
            "case.py",
            "unresolved_local_call",
            (
                "x20(setattr, 'TARGET', '__init__')",
                ("local_call:x20",),
            ),
        )
        _assert_flagged(
            result,
            "case.py",
            "class_patch_unresolved",
            ("'TARGET'", ("class_patch_target",)),
        )


def _partial_alias_dag_source(depth: int) -> str:
    lines = [
        "from functools import partial",
        "",
        "def leak(raw, flag):",
        '    e = ValueError("fixed")',
        '    x0 = partial(setattr, e, "args")',
    ]
    for index in range(1, depth + 1):
        lines += [
            "    if flag:",
            f"        x{index} = x{index - 1}",
            "    else:",
            f"        x{index} = x{index - 1}",
        ]
    lines += [
        "    if flag:",
        f"        put = x{depth}",
        "    else:",
        f"        put = x{depth}",
        "    put((raw,))",
        "    raise e",
    ]
    return "\n".join(lines) + "\n"


def test_partial_alias_branch_dag_is_bounded(tmp_path: Path) -> None:
    small_result, result = _assert_depth_scaling(
        tmp_path, "partial_dag", _partial_alias_dag_source
    )
    middle_result = _scan_sources(
        tmp_path,
        "partial_dag_16",
        {"case.py": _partial_alias_dag_source(16)},
    )
    for scanned in (small_result, middle_result, result):
        _assert_flagged(
            scanned,
            "case.py",
            "exception_mutation",
            ("(raw,)", ("raw",)),
        )
        assert len(scanned.violations) == 1


def _factory_alias_dag_source(depth: int) -> str:
    lines = ["def factory(flag):", '    x0 = ValueError("fixed")']
    for index in range(1, depth + 1):
        lines += [
            "    if flag:",
            f"        x{index} = x{index - 1}",
            "    else:",
            f"        x{index} = x{index - 1}",
        ]
    lines += [f"    return x{depth}", "", "def leak():", "    raise factory()"]
    return "\n".join(lines) + "\n"


def test_factory_alias_branch_dag_is_bounded(tmp_path: Path) -> None:
    small_result, result = _assert_depth_scaling(
        tmp_path, "factory_dag", _factory_alias_dag_source
    )
    middle_result = _scan_sources(
        tmp_path,
        "factory_dag_16",
        {"case.py": _factory_alias_dag_source(16)},
    )
    assert small_result.violations == []
    assert middle_result.violations == []
    assert result.violations == []


def test_chained_sensitive_assignment_dedupes_diagnostics(
    tmp_path: Path,
) -> None:
    source = '''def leak(raw):
    e = ValueError("fixed")
    e.args = e.args = raw
    raise e
'''
    result = _scan_sources(tmp_path, "chained_dedupe", {"case.py": source})
    mutation = [
        item
        for item in result.violations
        if item["kind"] == "exception_mutation"
    ]
    assert len(mutation) == 1
    _assert_flagged(
        result,
        "case.py",
        "exception_mutation",
        ("raw", ("raw",)),
    )
