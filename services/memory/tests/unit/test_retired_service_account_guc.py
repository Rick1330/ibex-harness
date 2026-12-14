"""The retired service-account GUC stays out of the memory fixtures.

Migration ``000063_unforgeable_rls_role_term`` replaced every tenant policy's
``current_setting('app.is_service_account')`` term with ``current_user =
'ibex_service'``, and nothing reads the flag since. The memory integration
fixtures still wrote it as ``'true'``; those writes are dead SQL, and dead SQL is
not harmless — if the term ever returned, the fixtures would silently start
bypassing RLS instead of failing.

``_sets_bypass`` in ``tests/integration/test_rls_role_pinning.py`` is a runtime
check, but it is not this guard's equivalent: it reads the statement stream for
three ``PgVectorStore`` calls inside one test, so it never sees fixture seeding.
Re-adding the writer to ``seed_org_agent_memory`` leaves the suite green — that
was measured, not assumed. This is the source-level counterpart, the same shape
as ``services/api/tests/unit/test_retired_service_account_guc.py``.

The pattern is lexical, not a SQL parser. A raw ``SET app.is_service_account =
'true'``, a double-quoted identifier, or a statement assembled at runtime from
fragments would not match, and no such form exists under ``services/memory``.
Two things are deliberately skipped: this file, which holds the writer form as
test data, and one explicit reader — the containment test in
``tests/integration/test_rls_role_pinning.py``, where the literal is an ``in``
operand and nothing is executed. That exemption is scoped to that file and to
the constant's own character span, so a writer nested in a comparison, or one
sharing the reader's line, is still reported. Everything else under
``services/memory`` is scanned, including the production tree, so a dead write
there is caught at the source too.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

MEMORY_ROOT = Path(__file__).resolve().parents[2]

# The writer form the issue names. ``\s`` spans newlines, so a triple-quoted
# literal that splits the call across lines is caught — which is why the scan
# below reads whole files instead of lines.
RETIRED_WRITER = re.compile(
    r"\bset_config\s*\(\s*'app\.is_service_account'\s*,\s*'true'",
    re.IGNORECASE,
)

# ``rglob`` would walk a virtualenv or a cache; none of these can hold a fixture
# writer, and a third-party package may legitimately mention the GUC.
SKIP_DIRECTORIES = frozenset({".git", ".venv", "__pycache__", "node_modules", "site-packages"})

# The only file allowed a containment assertion against the writer form. The
# exemption is explicit and file-scoped so an executable writer elsewhere cannot
# borrow it; giving another file a reader is a deliberate edit here, in review.
READER_RELATIVE = "tests/integration/test_rls_role_pinning.py"
READER_FILES = frozenset({READER_RELATIVE})

# Pieces of the writer form, kept apart so this file does not match the grep
# that verifies issue #1397's acceptance criterion.
_APP_GUC = "app.is_service_account"
_TRUE_CALL = f"set_config('{_APP_GUC}', 'true'"
_FALSE_CALL = f"set_config('{_APP_GUC}', 'false', true)"
# Rendered sources for the two comparisons that can contain a writer; both put
# the statement on line 3 of the fixture, so one expectation covers both.
_NESTED_WRITER_BODIES = (
    '    return await session.execute(\n        text("SELECT {call}, true)")\n    ) is not None\n',
    '    return (\n        await session.execute(text("SELECT {call}, true)"))\n    ) in ("ok",)\n',
)


def _sources(root: Path) -> Iterator[Path]:
    """Every Python source under ``root``, minus this file and skipped trees."""
    this_file = Path(__file__).resolve()
    for path in root.rglob("*.py"):
        # Skip before resolving: a virtualenv holds thousands of files and
        # ``resolve`` on each of them dominates the scan.
        if any(
            part in SKIP_DIRECTORIES or part.startswith(".")
            for part in path.relative_to(root).parts[:-1]
        ):
            continue
        if path.resolve() == this_file:
            continue
        yield path


def _absolute(source: str, lineno: int, column: int) -> int:
    """Character offset of an AST position (AST columns count UTF-8 bytes)."""
    lines = source.splitlines(keepends=True)
    start = sum(len(line) for line in lines[: lineno - 1])
    return start + len(lines[lineno - 1].encode("utf-8")[:column].decode("utf-8"))


def _contains_writer(operand: ast.AST) -> bool:
    """True when ``operand`` is a string constant holding the writer form."""
    if not isinstance(operand, ast.Constant):
        return False
    if not isinstance(operand.value, str):
        return False
    return bool(RETIRED_WRITER.search(operand.value))


def _is_containment(node: ast.AST) -> bool:
    """True for an ``in``/``not in`` comparison, the reader's shape."""
    if not isinstance(node, ast.Compare):
        return False
    return any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)


def _reader_operands(node: ast.Compare) -> Iterator[ast.Constant]:
    """The writer literals used directly as operands of a containment test."""
    for operand in (node.left, *node.comparators):
        if _contains_writer(operand):
            yield operand


def _reader_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of containment readers, where nothing is executed.

    Only the operand's own span is exempt. A whole-comparison range would cover
    a writer nested in the compared expression — ``await
    session.execute(text("…")) is not None`` executes — and a line range would
    cover a writer sharing the reader's line.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        # An unparseable file cannot run, but its text can still hold a writer;
        # scan all of it rather than hide it behind an exclusion.
        return []
    return [
        (
            _absolute(text, operand.lineno, operand.col_offset),
            _absolute(
                text,
                operand.end_lineno or operand.lineno,
                operand.end_col_offset or operand.col_offset,
            ),
        )
        for node in ast.walk(tree)
        if _is_containment(node)
        for operand in _reader_operands(node)  # type: ignore[arg-type]
    ]


def _exempt(start: int, spans: list[tuple[int, int]]) -> bool:
    """True when the match at ``start`` sits inside an exempt reader literal."""
    return any(begin <= start < end for begin, end in spans)


def _file_offenders(path: Path, relative: str) -> list[str]:
    """``relative:line`` for each writer in one file, outside the reader."""
    text = path.read_text(encoding="utf-8")
    spans = _reader_spans(text) if relative in READER_FILES else []
    return [
        f"{relative}:{text.count(chr(10), 0, match.start()) + 1}"
        for match in RETIRED_WRITER.finditer(text)
        if not _exempt(match.start(), spans)
    ]


def _offenders(root: Path) -> list[str]:
    """``path:line`` for every retired writer outside the explicit reader."""
    return sorted(
        offender
        for path in _sources(root)
        for offender in _file_offenders(path, path.relative_to(root).as_posix())
    )


def _write_python(root: Path, relative: str, source: str) -> Path:
    """Write ``source`` under ``root``, refusing a fixture that does not parse.

    A malformed fixture would exercise the ``SyntaxError`` fallback instead of
    the rule under test and pass for the wrong reason.
    """
    ast.parse(source)
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def _write_reader_file(root: Path, source: str) -> None:
    """Write ``source`` to the one path allowed a containment reader."""
    _write_python(root, READER_RELATIVE, source)


def test_no_memory_source_writes_the_retired_service_account_guc() -> None:
    scanned = {path.relative_to(MEMORY_ROOT).as_posix() for path in _sources(MEMORY_ROOT)}
    # Guard against a vacuous pass: the root and the walk must reach the trees
    # that actually hold fixtures and production code, and must not wander into
    # an environment tree.
    assert "tests/integration/conftest.py" in scanned
    assert "app/org_context.py" in scanned
    assert not any(
        part.startswith(".") or part == "site-packages" for p in scanned for part in p.split("/")[:-1]
    )

    offenders = _offenders(MEMORY_ROOT)
    assert offenders == [], (
        "the retired app.is_service_account GUC is written again; migration 000063 "
        f"removed every policy term that read it: {offenders}"
    )


def test_the_scan_catches_the_spellings_that_mean_the_same_writer(tmp_path: Path) -> None:
    """The forms a fixture author actually writes, not only the exact literal."""
    _write_python(
        tmp_path,
        "writers.py",
        f'a = "{_TRUE_CALL})"\n'
        f'b = "SELECT {_TRUE_CALL}, true)"\n'
        "c = \"  SET_CONFIG ( 'app.is_service_account' , 'true' )\"\n"
        "d = \"select set_config('app.is_service_account','true', true)\"\n",
    )
    assert _offenders(tmp_path) == ["writers.py:1", "writers.py:2", "writers.py:3", "writers.py:4"]


def test_the_scan_finds_a_writer_split_across_lines(tmp_path: Path) -> None:
    """A triple-quoted literal can split the call; a per-line scan would miss it."""
    _write_python(
        tmp_path,
        "fixture_writer.py",
        "SQL = '''\n"
        "SELECT set_config(\n"
        f"  '{_APP_GUC}', 'true', true)\n"
        "'''\n",
    )
    assert _offenders(tmp_path) == ["fixture_writer.py:2"]


def test_the_scan_ignores_the_false_clear_and_the_reader(tmp_path: Path) -> None:
    """The production clear and the detector's containment test must not trip it."""
    detector = f'    return any("{_TRUE_CALL}" in line for line in statements)\n'
    _write_reader_file(
        tmp_path,
        f'CLEAR = "SELECT {_FALSE_CALL}"\n'
        "\n"
        "\n"
        "def _sets_bypass(statements):\n" + detector + "\n"
        "\n"
        "async def _sets_bypass(statements):\n" + detector,
    )
    assert _offenders(tmp_path) == []


@pytest.mark.parametrize("body", _NESTED_WRITER_BODIES, ids=["is-not-none", "in-tuple"])
def test_a_writer_nested_in_a_comparison_is_reported(tmp_path: Path, body: str) -> None:
    """A comparison must not shield the statement it executes.

    Both shapes are ``Compare`` nodes containing an executed ``execute(...)``;
    only the containment operand is exempt, so the write is reported.
    """
    _write_reader_file(tmp_path, "async def _sets_bypass(session):\n" + body.format(call=_TRUE_CALL))
    assert _offenders(tmp_path) == [f"{READER_RELATIVE}:3"]


def test_a_writer_on_the_reader_line_is_reported(tmp_path: Path) -> None:
    """A shared line is not a shared exemption.

    Line granularity would exempt both matches on the reader's line; the
    exemption is the reader constant's own character span.
    """
    _write_reader_file(
        tmp_path,
        "def check(statements, session):\n"
        f'    return ("{_TRUE_CALL}" in statements, session.execute("{_TRUE_CALL}, true)"))\n',
    )
    assert _offenders(tmp_path) == [f"{READER_RELATIVE}:2"]


def test_a_writer_inside_a_detector_named_helper_is_reported(tmp_path: Path) -> None:
    """A name is not a licence to execute the statement.

    A helper called ``_sets_bypass`` that runs the write is a writer; a
    name-keyed exclusion would have handed it a clean result.
    """
    _write_python(
        tmp_path,
        "fixture.py",
        "def _sets_bypass(session):\n"
        f'    session.execute("{_TRUE_CALL}, true)")\n',
    )
    assert _offenders(tmp_path) == ["fixture.py:2"]


def test_a_reader_outside_the_detector_file_is_reported(tmp_path: Path) -> None:
    """The reader exemption is file-scoped, so it cannot be borrowed."""
    _write_python(
        tmp_path,
        "fixture.py",
        f'def check(statements):\n    return any("{_TRUE_CALL}" in line for line in statements)\n',
    )
    assert _offenders(tmp_path) == ["fixture.py:2"]


def test_a_writer_beside_the_reader_is_still_reported(tmp_path: Path) -> None:
    """Excluding the reader must not blind the scan to the rest of its file."""
    _write_reader_file(
        tmp_path,
        "def _sets_bypass(statements):\n"
        f'    return any("{_TRUE_CALL}" in line for line in statements)\n'
        "\n"
        "\n"
        f'LEAK = "SELECT {_TRUE_CALL}, true)"\n',
    )
    assert _offenders(tmp_path) == [f"{READER_RELATIVE}:5"]


def test_the_scan_skips_environment_and_hidden_trees(tmp_path: Path) -> None:
    """A virtualenv or a cache must not be scanned, and must not hide a real file."""
    for relative in (".venv/lib/site.py", "pkg/site-packages/dep.py", "real.py"):
        _write_python(tmp_path, relative, f'SQL = "SELECT {_TRUE_CALL}, true)"\n')
    assert _offenders(tmp_path) == ["real.py:1"]
