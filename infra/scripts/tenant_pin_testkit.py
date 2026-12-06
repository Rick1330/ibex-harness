#!/usr/bin/env python3
"""Shared harness for the ``check-tenant-pin.py`` test modules.

The guard's tests write a scratch git checkout and run the real script against
it, because the script's only interface is ``git`` in the current directory.
That harness and the Go fixture fragments are shared by the entrypoint
``test_check_tenant_pin.py`` and the rule-regression module, so they live here
rather than in either test file. Splitting them out also keeps each test module
to one responsibility for CodeScene.
"""

from __future__ import annotations

import os
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
import tempfile
import textwrap
from pathlib import Path


SCRIPT = Path(__file__).resolve().with_name("check-tenant-pin.py")
REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "infra" / "migrations" / "postgres"
FIXTURE = "tenant_fixture.go"

GO_PACKAGE = """
    package fixture
"""
SQL_IMPORTS = """
    import (
        "context"
        "database/sql"
    )
"""
TENANT_IMPORTS = """
    import (
        "context"
        "database/sql"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )
"""


def go(*parts: str) -> str:
    """Compose Go fixture text.

    Each part is a fragment of Go source - package clause, imports, body. The
    join is fixture assembly; none of it is executed as SQL, so the SQL
    keywords inside the fragments are data, not a query.
    """
    return "".join(parts)


def scratch_env(repo: Path) -> dict[str, str]:
    """Environment that pins git to one scratch checkout.

    A fixture may run inside a caller that exports ``GIT_INDEX_FILE``,
    ``GIT_DIR``, or ``GIT_WORK_TREE`` (a hook, a wrapper script, a nested test
    runner). An inherited value would send ``git init``/``git add`` and the
    guard's own ``git ls-files``/``git grep`` at that caller's index or
    repository, staging into it instead of into the scratch checkout. Every
    scratch git call therefore gets a fixed environment of its own, and any
    other inherited ``GIT_*`` variable is dropped for the same reason.
    """
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_DIR"] = str(repo / ".git")
    env["GIT_WORK_TREE"] = str(repo)
    env["GIT_INDEX_FILE"] = str(repo / ".git" / "index")
    return env


def run_guard(
    body: str, *, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run check-tenant-pin.py against a one-file scratch checkout.

    The script enumerates tracked files with ``git ls-files`` in its working
    directory, so the checkout has to be a git index: ``git init`` plus
    ``git add`` is enough, no commit required. ``timeout`` bounds the guard run
    itself so a backtracking regression fails the test instead of hanging it.
    """
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        init = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            ["git", "init", "-q"],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
        )
        if init.returncode != 0:
            raise RuntimeError(f"git init failed: {init.stderr.strip()}")
        (repo / FIXTURE).write_text(textwrap.dedent(body), encoding="utf-8")
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        staged = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            ["git", "add", "--", FIXTURE],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
        )
        if staged.returncode != 0:
            raise RuntimeError(f"git add failed: {staged.stderr.strip()}")
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        return subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            [sys.executable, str(SCRIPT)],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )


def report(result: subprocess.CompletedProcess[str]) -> str:
    """The guard's whole answer, so a failed expectation shows what it said."""
    return (
        f"exit={result.returncode}\n"
        f"stdout={result.stdout.strip()!r}\n"
        f"stderr={result.stderr.strip()!r}"
    )


def run_guard_with_missing(
    body: str, missing: str = "gone.go"
) -> subprocess.CompletedProcess[str]:
    """Stage two Go files, delete one from the tree, then run the guard.

    ``git ls-files`` keeps returning a tracked path after ``rm``. The guard
    fails closed on it: the missing tracked Go file is reported and the guard
    exits non-zero, while the scan continues for the other files.
    """
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        init = subprocess.run(  # nosec B603 B607 - fixed argv (git + repo path), no shell, no user input
            ["git", "init", "-q"],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
        )
        if init.returncode != 0:
            raise RuntimeError(f"git init failed: {init.stderr.strip()}")
        (repo / FIXTURE).write_text(textwrap.dedent(body), encoding="utf-8")
        (repo / missing).write_text("package fixture\n", encoding="utf-8")
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        staged = subprocess.run(  # nosec B603 B607 - fixed argv (git + paths), no shell, no user input
            ["git", "add", "--", FIXTURE, missing],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
        )
        if staged.returncode != 0:
            raise RuntimeError(f"git add failed: {staged.stderr.strip()}")
        (repo / missing).unlink()
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        return subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            [sys.executable, str(SCRIPT)],
            cwd=repo,
            env=scratch_env(repo),
            capture_output=True,
            text=True,
            check=False,
        )
