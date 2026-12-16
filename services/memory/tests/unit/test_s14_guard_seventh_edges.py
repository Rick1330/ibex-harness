"""Seventh-pass CodeRabbit edge regressions for the S14 guard."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_seventh import (
    SEVENTH_CASES,
    SEVENTH_CLEAN_CASES,
)
from tests.unit.s14_guard.expressions import helper_returns
from tests.unit.s14_guard.loading import load_state
from tests.unit.s14_guard.models import ScanState
from tests.unit.s14_guard.resolver import symbol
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
    expectation: tuple[str | None, tuple[str, ...] | None] | None = None,
) -> None:
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    expected = expectation or (None, None)
    matches = [
        v
        for v in result.violations
        if _matches_violation(v, filename, kind, expected)
    ]
    assert matches, result.violations


@pytest.mark.parametrize("name", sorted(SEVENTH_CASES))
def test_seventh_review_edge_is_flagged(tmp_path: Path, name: str) -> None:
    files, filename, kind, expr, unresolved = SEVENTH_CASES[name]
    result = _scan_sources(tmp_path, name, files)
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(SEVENTH_CLEAN_CASES))
def test_seventh_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = _scan_sources(tmp_path, name, SEVENTH_CLEAN_CASES[name])
    assert result.violations == []


def _call_chain_source(
    depth: int, prefix: str, first_body: str, leak: str
) -> str:
    lines = [f"def {prefix}0():", f"    {first_body}"]
    for index in range(1, depth):
        lines += [
            f"def {prefix}{index}():",
            f"    return {prefix}{index - 1}()",
        ]
    last = f"{prefix}{depth - 1}"
    lines += ["def leak():", f"    {leak.format(last=last)}"]
    return "\n".join(lines) + "\n"


def test_expression_helper_chain_is_bounded(tmp_path: Path) -> None:
    depth = 160
    source = _call_chain_source(
        depth,
        "h",
        'return "fixed"',
        "raise ValueError({last}())",
    )
    result = _scan_sources(tmp_path, "expr_chain", {"case.py": source})
    _assert_flagged(
        result,
        "case.py",
        "exception_call",
        (f"h{depth - 1}()", ("<eval-limit>",)),
    )
    assert len(result.violations) == 1


def test_expression_helper_short_chain_stays_clean(tmp_path: Path) -> None:
    source = _call_chain_source(
        5,
        "h",
        'return "fixed"',
        "raise ValueError({last}())",
    )
    result = _scan_sources(tmp_path, "expr_short", {"case.py": source})
    assert result.violations == []


def test_helper_limit_result_is_not_cached(tmp_path: Path) -> None:
    root = _write_sources(
        tmp_path / "cache",
        {"case.py": 'def target():\n    return "fixed"\n'},
    )
    state = ScanState(root=root.resolve())
    assert load_state(state) is None
    module = state.by_relative["case.py"]
    target = symbol(state, module, "target")
    assert target is not None
    state.helper_call_depth = 24
    assert helper_returns(state, target) == {"<eval-limit>"}
    assert state.helper_cache == {}
    state.helper_call_depth = 0
    assert helper_returns(state, target) == set()
    assert state.helper_cache


def test_factory_chain_is_bounded(tmp_path: Path) -> None:
    depth = 160
    source = _call_chain_source(
        depth,
        "make",
        'return ValueError("fixed")',
        "raise {last}()",
    )
    result = _scan_sources(tmp_path, "factory_chain", {"case.py": source})
    _assert_flagged(
        result,
        "case.py",
        "raise_unknown_call",
        (f"make{depth - 1}()", (f"raise_call:make{depth - 1}",)),
    )


def test_factory_short_chain_stays_clean(tmp_path: Path) -> None:
    source = _call_chain_source(
        5,
        "make",
        'return ValueError("fixed")',
        "raise {last}()",
    )
    result = _scan_sources(tmp_path, "factory_short", {"case.py": source})
    assert result.violations == []


def test_factory_local_alias_chain_is_bounded(tmp_path: Path) -> None:
    depth = 160
    lines = [
        "def make():",
        '    x0 = ValueError("fixed")',
    ]
    for index in range(1, depth):
        lines.append(f"    x{index} = x{index - 1}")
    lines += [
        f"    return x{depth - 1}",
        "",
        "def leak():",
        "    raise make()",
    ]
    result = _scan_sources(
        tmp_path,
        "factory_alias_chain",
        {"case.py": "\n".join(lines) + "\n"},
    )
    _assert_flagged(
        result,
        "case.py",
        "raise_unknown_call",
        ("make()", ("raise_call:make",)),
    )


def test_alias_cycle_scan_is_bounded(tmp_path: Path) -> None:
    files = {
        "case.py": '''def f():
    a = []
    a = a.append
    return a
'''
    }
    result = _scan_sources(tmp_path, "alias_cycle", files)
    assert result.violations == []


def test_alias_cycle_call_scan_is_bounded(tmp_path: Path) -> None:
    files = {
        "case.py": '''def f():
    a = []
    a = a.append
    a(None)
'''
    }
    result = _scan_sources(tmp_path, "alias_cycle_call", files)
    _assert_flagged(
        result,
        "case.py",
        "unresolved_local_call",
        ("a(None)", ("local_call:a",)),
    )


def _export_chain_files(*, short_first: bool) -> dict[str, str]:
    files = {"m0.py": 'TEXT = "fixed"\n'}
    for index in range(1, 11):
        files[f"m{index}.py"] = f"from m{index - 1} import TEXT\n"
    long_source = '''from m10 import TEXT

def long_case():
    raise ValueError(TEXT)
'''
    short_source = '''from m5 import TEXT

def short_case():
    raise ValueError(TEXT)
'''
    if short_first:
        files["a_long.py"] = short_source
        files["z_short.py"] = long_source
    else:
        files["a_long.py"] = long_source
        files["z_short.py"] = short_source
    return files


def test_export_lookup_depth_does_not_poison_short_cache(
    tmp_path: Path,
) -> None:
    long_first = _scan_sources(
        tmp_path, "long_first", _export_chain_files(short_first=False)
    )
    assert len(long_first.violations) == 1
    _assert_flagged(
        long_first,
        "a_long.py",
        "exception_call",
        ("TEXT", ("TEXT",)),
    )


def test_export_short_lookup_resolves_before_long_lookup(
    tmp_path: Path,
) -> None:
    short_first = _scan_sources(
        tmp_path, "short_first", _export_chain_files(short_first=True)
    )
    assert len(short_first.violations) == 1
    _assert_flagged(
        short_first,
        "z_short.py",
        "exception_call",
        ("TEXT", ("TEXT",)),
    )
    assert all(
        item["function"] != "short_case"
        for item in short_first.violations
    )
