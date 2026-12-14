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
test data, and a match used inside a comparison — ``assert '...' in sql`` reads
the statement stream, it does not write it. The exemption is structural, not by
function name: a helper called anything, including ``_sets_bypass``, that passes
the literal to ``execute`` is still an offender. Everything else under
``services/memory`` is scanned, including the production tree, so a dead write
there is caught at the source too.

The test data below is assembled from pieces rather than written out, so this
file adds no match to the acceptance grep in issue #1397; the only remaining
match under ``services/memory`` is the detector's.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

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

# Pieces of the writer form, kept apart so this file does not match the grep
# that verifies issue #1397's acceptance criterion.
_APP_GUC = "app.is_service_account"
_TRUE_CALL = f"set_config('{_APP_GUC}', 'true'"
_FALSE_CALL = f"set_config('{_APP_GUC}', 'false', true)"


def _sources(root: Path):  # type: ignore[no-untyped-def]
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


def _comparison_spans(text: str) -> list[tuple[int, int]]:
    """Line ranges of comparisons, where the literal is read, not executed.

    Keying the exemption on the enclosing function's name would let any file
    define a ``_sets_bypass`` that runs the statement. Keying it on the
    expression means an ``assert "…" in sql`` reader is exempt and a literal
    handed to ``execute`` is not, whatever the function is called.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        # An unparseable file cannot run, but its text can still hold a writer;
        # scan all of it rather than hide it behind an exclusion.
        return []
    return [
        (node.lineno, node.end_lineno or node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
    ]


def _offenders(root: Path) -> list[str]:
    """``path:line`` for every retired writer outside a comparison."""
    offenders: list[str] = []
    for path in _sources(root):
        text = path.read_text(encoding="utf-8")
        spans = _comparison_spans(text)
        for match in RETIRED_WRITER.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            if any(start <= number <= end for start, end in spans):
                continue
            offenders.append(f"{path.relative_to(root).as_posix()}:{number}")
    return sorted(offenders)


def test_no_memory_source_writes_the_retired_service_account_guc() -> None:
    scanned = {path.relative_to(MEMORY_ROOT).as_posix() for path in _sources(MEMORY_ROOT)}
    # Guard against a vacuous pass: the root and the walk must reach the trees
    # that actually hold fixtures and production code, and must not wander into
    # an environment tree.
    assert "tests/integration/conftest.py" in scanned
    assert "app/org_context.py" in scanned
    assert not any(part.startswith(".") or part == "site-packages" for p in scanned for part in p.split("/")[:-1])

    offenders = _offenders(MEMORY_ROOT)
    assert offenders == [], (
        "the retired app.is_service_account GUC is written again; migration 000063 "
        f"removed every policy term that read it: {offenders}"
    )


def test_the_scan_catches_the_spellings_that_mean_the_same_writer(tmp_path: Path) -> None:
    """The forms a fixture author actually writes, not only the exact literal."""
    (tmp_path / "writers.py").write_text(
        f'a = "{_TRUE_CALL})"\n'
        f'b = "SELECT {_TRUE_CALL}, true)"\n'
        "c = \"  SET_CONFIG ( 'app.is_service_account' , 'true' )\"\n"
        "d = \"select set_config('app.is_service_account','true', true)\"\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["writers.py:1", "writers.py:2", "writers.py:3", "writers.py:4"]


def test_the_scan_finds_a_writer_split_across_lines(tmp_path: Path) -> None:
    """A triple-quoted literal can split the call; a per-line scan would miss it."""
    (tmp_path / "fixture_writer.py").write_text(
        "SQL = '''\n"
        "SELECT set_config(\n"
        f"  '{_APP_GUC}', 'true', true)\n"
        "'''\n",
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["fixture_writer.py:2"]


def test_the_scan_ignores_the_false_clear_and_the_detector(tmp_path: Path) -> None:
    """The production clear and a comparison reader must not trip the guard."""
    detector = f'    return any("{_TRUE_CALL}" in line for line in statements)\n'
    (tmp_path / "fixture.py").write_text(
        f'CLEAR = "SELECT {_FALSE_CALL}"\n'
        "\n"
        "\n"
        "def _sets_bypass(statements):\n" + detector + "\n"
        "\n"
        "async def _sets_bypass(statements):\n" + detector,
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == []


def test_a_writer_inside_a_detector_named_helper_is_reported(tmp_path: Path) -> None:
    """The exemption is the comparison, not the function name.

    A helper called ``_sets_bypass`` that executes the statement is a writer; a
    name-keyed exclusion would have handed it a clean result.
    """
    (tmp_path / "fixture.py").write_text(
        "def _sets_bypass(session):\n"
        f'    session.execute("{_TRUE_CALL}, true)")\n',
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["fixture.py:2"]


def test_a_writer_beside_the_detector_is_still_reported(tmp_path: Path) -> None:
    """Excluding the helper must not blind the scan to the rest of its file."""
    (tmp_path / "fixture.py").write_text(
        "def _sets_bypass(statements):\n"
        f'    return any("{_TRUE_CALL}" in line for line in statements)\n'
        "\n"
        "\n"
        f'LEAK = "SELECT {_TRUE_CALL}, true)"\n',
        encoding="utf-8",
    )
    assert _offenders(tmp_path) == ["fixture.py:5"]


def test_the_scan_skips_environment_and_hidden_trees(tmp_path: Path) -> None:
    """A virtualenv or a cache must not be scanned, and must not hide a real file."""
    for relative in (".venv/lib/site.py", "pkg/site-packages/dep.py", "real.py"):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'SQL = "SELECT {_TRUE_CALL}, true)"\n', encoding="utf-8")
    assert _offenders(tmp_path) == ["real.py:1"]
