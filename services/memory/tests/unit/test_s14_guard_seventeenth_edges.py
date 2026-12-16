"""Seventeenth-pass guard regression tests."""

from __future__ import annotations

import ast
import time
from pathlib import Path

import pytest

from tests.unit.s14_guard.edge_fixtures_seventeenth import (
    SEVENTEENTH_CASES,
    _exponential_spread_source,
    _long_alias_chain_source,
)
from tests.unit.s14_guard.edge_fixtures_seventeenth_clean import (
    SEVENTEENTH_CLEAN_CASES,
)
from tests.unit.s14_guard.expressions import (
    evaluate,
    helper_returns,
)
from tests.unit.s14_guard.loading import load_state
from tests.unit.s14_guard.models import ScanState, Scope
from tests.unit.s14_guard.resolver import symbol
from tests.unit.s14_guard.value_fields import _classify_resolution
from tests.unit.s14_guard.value_receivers import SourceValue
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


@pytest.mark.parametrize("name", sorted(SEVENTEENTH_CASES))
def test_seventeenth_review_edge_is_flagged(
    tmp_path: Path, name: str
) -> None:
    files, filename, kind, expr, unresolved = SEVENTEENTH_CASES[name]
    result = scan(_write_sources(tmp_path / name, files))
    _assert_flagged(result, filename, kind, (expr, unresolved))


@pytest.mark.parametrize("name", sorted(SEVENTEENTH_CLEAN_CASES))
def test_seventeenth_review_clean_control_stays_clean(
    tmp_path: Path, name: str
) -> None:
    result = scan(
        _write_sources(tmp_path / name, SEVENTEENTH_CLEAN_CASES[name])
    )
    assert result.violations == []


def test_seventeenth_helper_cutoff_is_not_cached(tmp_path: Path) -> None:
    source = '''def separator():
    return ":"

def target():
    return separator().join(("fixed",))
'''
    root = _write_sources(tmp_path / "cutoff", {"case.py": source})
    state = ScanState(root=root.resolve())
    assert load_state(state) is None
    module = state.by_relative["case.py"]
    target = symbol(state, module, "target")
    assert target is not None
    state.helper_call_depth = 23
    assert helper_returns(state, target) == {"<eval-limit>"}
    assert state.helper_cache == {}
    state.helper_call_depth = 0
    assert helper_returns(state, target) == set()
    assert state.helper_cache


def test_seventeenth_expression_budget_resets_per_check(
    tmp_path: Path,
) -> None:
    root = _write_sources(
        tmp_path / "budget", {"case.py": 'X = "fixed"\n'}
    )
    state = ScanState(root=root.resolve())
    assert load_state(state) is None
    module = state.by_relative["case.py"]
    scope = Scope(module, None, {})
    literal = ast.Constant(value="fixed")
    for _ in range(20050):
        evaluate(state, scope, literal)
    assert evaluate(state, scope, literal) == set()


_REBIND_FORMS = {
    "ordinary": "    local = raw\n",
    "annotated": "    local: object = raw\n",
    "unpacked": "    local, other = raw, 1\n",
    "loop": "    for local in [raw]:\n        pass\n",
    "comprehension": "    values = [local for local in [raw]]\n",
    "with": '    with open("x") as local:\n        pass\n',
}


@pytest.mark.parametrize("name", sorted(_REBIND_FORMS))
def test_seventeenth_rebind_no_longer_treats_payload_as_mutation(
    tmp_path: Path, name: str
) -> None:
    source = (
        "def leak(raw):\n"
        '    e = ValueError("fixed")\n'
        "    local = e.__dict__\n"
        + _REBIND_FORMS[name]
        + "    raise e\n"
    )
    result = scan(_write_sources(tmp_path / name, {"case.py": source}))
    assert len(result.violations) == 1
    assert result.violations[0]["line"] == 3
    assert result.violations[0]["message_expr"] == "e.__dict__"


def test_seventeenth_default_scope_ignores_body_local(
    tmp_path: Path,
) -> None:
    source = '''LABEL = []
class Holder:
    def __init__(self, value=LABEL):
        self.tuple = (value,)
        LABEL = unknown_source()

def safe(raw):
    holder = Holder()
    notes, = holder.tuple
    notes.append(raw)
'''
    result = scan(_write_sources(tmp_path / "default", {"case.py": source}))
    assert not any(
        item["function"] == "safe" for item in result.violations
    )


def test_seventeenth_long_alias_chain_is_iterative(
    tmp_path: Path,
) -> None:
    source = _long_alias_chain_source(1100)
    result = scan(_write_sources(tmp_path / "chain", {"case.py": source}))
    assert not any(v["kind"] == "syntax_error" for v in result.violations)
    assert any(
        tuple(v["unresolved"]) == ("container_escape",)
        for v in result.violations
    )


def test_seventeenth_short_alias_chain_still_resolves(
    tmp_path: Path,
) -> None:
    source = '''def target(value, *rest):
    return value

def safe(raw):
    a0 = ([],)
    a1 = a0
    a2 = a1
    a3 = a2
    return target(*a3)
'''
    result = scan(_write_sources(tmp_path / "short", {"case.py": source}))
    assert result.violations == []


def test_seventeenth_exponential_spread_is_bounded(tmp_path: Path) -> None:
    source = _exponential_spread_source(25)
    root = _write_sources(tmp_path / "spread", {"case.py": source})
    started = time.perf_counter()
    result = scan(root)
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0
    assert not any(v["kind"] == "syntax_error" for v in result.violations)


def test_seventeenth_merged_unknown_keeps_collected_values() -> None:
    values = [SourceValue(ast.Constant(value="fixed"), None)]  # type: ignore[arg-type]
    resolution = _classify_resolution(values, False, True)
    assert resolution.status == "unknown"
    assert resolution.values == tuple(values)
