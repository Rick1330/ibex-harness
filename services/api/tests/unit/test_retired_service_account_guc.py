"""The forgeable service-account GUC stays retired in ``services/api``.

Migration ``000063_unforgeable_rls_role_term`` replaced every tenant policy's
``current_setting('app.is_service_account')`` term with ``current_user =
'ibex_service'`` and redefined all the policies that had it. Nothing reads the
flag afterwards — ``000069`` and ``000074`` mention it only in comments.

The API fixtures kept writing the flag as ``'true'`` after that, so they
exercised a term no policy consults. Dead SQL is not harmless: if the term ever
returned, those fixtures would silently start bypassing RLS instead of failing,
which is precisely the regression this test exists to catch.
``infra/tools/tenantpin`` guards the Go pinning; this is the Python analogue for
the retired flag.

The production clear (``'false'``) is expected and allowed: a pooled connection
must not carry a stale session flag between requests.
"""

from __future__ import annotations

import re
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2]

# The writer form the issue names: ``set_config('app.is_service_account', 'true')``.
# The pattern is lexical, in the same shape as ``infra/tools/tenantpin``'s
# ``gucWritePattern``: SQL keywords are case-insensitive, whitespace inside the
# call is irrelevant, and an optional leading ``SELECT`` is allowed, so
# ``SELECT set_config ( 'app.is_service_account' , 'true' )`` is caught too.
# ``\s`` spans newlines, so a triple-quoted literal that splits the call across
# lines is caught as well — which is why the scan below reads whole files.
#
# It does not parse SQL. A raw ``SET app.is_service_account = 'true'``, a
# different quoting, or a statement assembled at runtime from fragments would
# not match; an inventory of ``services/api`` when this guard landed found no
# such form — the only remaining mentions are the production ``'false'`` clear
# in ``app/db.py``, one explanatory comment in ``tests/integration/conftest.py``
# and this file. ``tenantpin`` scopes itself the same way.
RETIRED_WRITER = re.compile(
    r"\bset_config\s*\(\s*'app\.is_service_account'\s*,\s*'true'",
    re.IGNORECASE,
)


def _offenders(root: Path) -> list[str]:
    this_file = Path(__file__).resolve()
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if path.resolve() == this_file:
            continue
        text = path.read_text(encoding="utf-8")
        # Search the whole text and derive the line from the match offset. A
        # per-line scan would miss a literal that splits the call across lines,
        # even though the pattern claims that whitespace is irrelevant.
        for match in RETIRED_WRITER.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            offenders.append(f"{path.relative_to(root)}:{number}")
    return sorted(offenders)


def test_no_api_source_writes_the_retired_service_account_guc() -> None:
    offenders = _offenders(API_ROOT)
    assert offenders == [], (
        "the retired app.is_service_account GUC is written again; migration 000063 "
        f"removed every policy term that read it: {offenders}"
    )


def test_the_matcher_catches_the_spellings_that_mean_the_same_writer() -> None:
    """The forms a fixture author actually writes, not only the exact literal."""
    for variant in (
        "set_config('app.is_service_account', 'true')",
        "SELECT set_config('app.is_service_account', 'true')",
        "  SET_CONFIG ( 'app.is_service_account' , 'true' )",
        "select set_config('app.is_service_account','true', true)",
    ):
        assert RETIRED_WRITER.search(variant), variant


def test_the_matcher_does_not_fire_on_the_production_clear() -> None:
    """The clear must not satisfy or trip the guard."""
    assert RETIRED_WRITER.search("SELECT set_config('app.is_service_account', 'false', true)") is None


def test_the_scan_finds_a_writer_split_across_lines(tmp_path: Path) -> None:
    """A triple-quoted literal can split the call; a per-line scan would miss it."""
    writer = (
        "SQL = '''\n"
        "SELECT set_config(\n"
        "  'app.is_service_account', 'true', true)\n"
        "'''\n"
    )
    (tmp_path / "fixture_writer.py").write_text(writer, encoding="utf-8")
    assert _offenders(tmp_path) == ["fixture_writer.py:2"]


def test_the_production_clear_is_still_present() -> None:
    """The guard above must not be satisfied by deleting the clear too."""
    db_module = (API_ROOT / "app" / "db.py").read_text(encoding="utf-8")
    assert "set_config('app.is_service_account', 'false'" in db_module
