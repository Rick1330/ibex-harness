"""Eighteenth-pass guard regression tests."""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_eighteenth import (
    EIGHTEENTH_CASES,
    _nested_dict_source,
    _nested_tuple_source,
)
from tests.unit.s14_guard.edge_fixtures_eighteenth_clean import (
    EIGHTEENTH_CLEAN_CASES,
)
from tests.unit.s14_guard.expressions import evaluate
from tests.unit.s14_guard.loading import load_state
from tests.unit.s14_guard.models import ScanState, Scope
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


@pytest.mark.parametrize("name", sorted(EIGHTEENTH_CASES))
def test_eighteenth_review_edge_is_flagged(
    tmp_path: Path, name: str
) -> None:
    files, filename, kind, expr, unresolved = EIGHTEENTH_CASES[name]
    result = scan(_write_sources(tmp_path / name, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(EIGHTEENTH_CLEAN_CASES))
def test_eighteenth_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = scan(
        _write_sources(tmp_path / name, EIGHTEENTH_CLEAN_CASES[name])
    )
    assert result.violations == []


def _near_limit_expression() -> ast.AST:
    call = ast.Call(
        func=ast.Name(id="label", ctx=ast.Load()),
        args=[],
        keywords=[],
    )
    return ast.Tuple(
        elts=[
            ast.Constant(value=0) for _ in range(19998)
        ]
        + [call],
        ctx=ast.Load(),
    )


def _expression_state(tmp_path: Path) -> tuple[ScanState, Scope]:
    root = _write_sources(
        tmp_path / "near_limit",
        {"case.py": 'def label():\n    return "fixed"\n'},
    )
    state = ScanState(root=root.resolve())
    assert load_state(state) is None
    module = state.by_relative["case.py"]
    return state, Scope(module, None, {})


def test_eighteenth_cached_helper_work_charged_both_orders(
    tmp_path: Path,
) -> None:
    near = _near_limit_expression()
    call = ast.Call(
        func=ast.Name(id="label", ctx=ast.Load()),
        args=[],
        keywords=[],
    )
    literal = ast.Constant(value="fixed")

    state_a, scope_a = _expression_state(tmp_path / "cold_first")
    assert evaluate(state_a, scope_a, near) == {"<eval-limit>"}
    assert evaluate(state_a, scope_a, call) == set()
    assert evaluate(state_a, scope_a, literal) == set()

    state_b, scope_b = _expression_state(tmp_path / "warm_first")
    assert evaluate(state_b, scope_b, call) == set()
    assert evaluate(state_b, scope_b, near) == {"<eval-limit>"}
    assert evaluate(state_b, scope_b, literal) == set()


def test_eighteenth_nested_unpack_is_bounded(tmp_path: Path) -> None:
    for name, source, tail in (
        ("tuple", _nested_tuple_source(220), "a220"),
        ("dict", _nested_dict_source(220), "d220"),
    ):
        root = _write_sources(tmp_path / name, {"case.py": source})
        started = time.perf_counter()
        result = scan(root)
        elapsed = time.perf_counter() - started
        assert elapsed < 5.0
        assert not any(
            v["kind"] == "syntax_error" for v in result.violations
        )
        assert any(
            v["message_expr"] == tail
            and tuple(v["unresolved"]) == ("container_escape",)
            for v in result.violations
        ), result.violations


def test_eighteenth_derived_super_clean_has_no_mutation_violation(
    tmp_path: Path,
) -> None:
    source = '''class Base:
    def __init__(self, items):
        self.items = items

class Derived(Base):
    def __init__(self, debug, items):
        super().__init__(items)

def safe(raw):
    holder = Derived(False, [])
    notes, = holder.items
    notes.append(raw)
'''
    result = scan(
        _write_sources(tmp_path / "super_clean", {"case.py": source})
    )
    assert not any(
        v["kind"] == "exception_mutation"
        for v in result.violations
    )


def test_eighteenth_dataclass_chain_is_linear(tmp_path: Path) -> None:
    lines = [
        "from dataclasses import dataclass",
        "@dataclass",
        "class A0:",
        "    f0: int",
    ]
    for index in range(1, 21):
        lines.extend(
            [
                "@dataclass",
                f"class A{index}(A{index - 1}):",
                f"    f{index}: int",
            ]
        )
    args = ", ".join(["0"] * 20 + ["[]"])
    lines.extend(
        [
            "",
            "def safe(label):",
            f"    holder = A20({args})",
            "    holder.f20.append(label)",
        ]
    )
    source = "\n".join(lines) + "\n"
    root = _write_sources(tmp_path / "chain20", {"case.py": source})
    started = time.perf_counter()
    result = scan(root)
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0
    assert result.violations == []
