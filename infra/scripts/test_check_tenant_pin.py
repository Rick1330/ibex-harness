#!/usr/bin/env python3
"""Tests for infra/scripts/check-tenant-pin.py.

S08: the guard used to be file-scoped. It only looked at a file that contained a
literal ``set_config('app.current_org_id'``, and once it looked, a single ``SET
LOCAL ROLE`` or ``pgtenant.PinOrg`` anywhere in the file exempted every other
line. A second function that read a tenant table with no pin therefore passed,
and a file whose only pin was ``pgtenant.PinOrg`` (no GUC literal) was never
scanned at all.

The review that followed found four ways the rewrite still over-claimed:

* ``with*Tx`` was treated as a pinning signal, but ``withReaderTx`` and a raw
  ``withTx`` do not pin; only an explicit, body-verified set does.
* an exported function could delegate to an exempt lowercase helper and escape.
* the allowlist skipped a whole file instead of one named function.
* ``SET LOCAL ROLE <anything>`` counted as a pin, but only ``ibex_app`` enforces
  RLS; ``ibex_service`` is a full bypass.

Each fixture writes a scratch git checkout and runs the real script against it,
because the script's only interface is ``git`` in the current directory.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("check-tenant-pin.py")
REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "infra" / "migrations" / "postgres"
FIXTURE = "tenant_fixture.go"


def run_guard(body: str) -> subprocess.CompletedProcess[str]:
    """Run check-tenant-pin.py against a one-file scratch checkout.

    The script enumerates tracked files with ``git ls-files`` in its working
    directory, so the checkout has to be a git index: ``git init`` plus
    ``git add`` is enough, no commit required.
    """
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        init = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            ["git", "init", "-q"], cwd=repo, capture_output=True, text=True, check=False
        )
        if init.returncode != 0:
            raise RuntimeError(f"git init failed: {init.stderr.strip()}")
        (repo / FIXTURE).write_text(textwrap.dedent(body), encoding="utf-8")
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        staged = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            ["git", "add", "--", FIXTURE], cwd=repo, capture_output=True, text=True, check=False
        )
        if staged.returncode != 0:
            raise RuntimeError(f"git add failed: {staged.stderr.strip()}")
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        return subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            [sys.executable, str(SCRIPT)],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )


def report(result: subprocess.CompletedProcess[str]) -> str:
    """The guard's whole answer, so a failed expectation shows what it said."""
    return (
        f"exit={result.returncode}\n"
        f"stdout={result.stdout.strip()!r}\n"
        f"stderr={result.stderr.strip()!r}"
    )


def load_guard():
    """Import the hyphenated script as a module so ALLOWED can be inspected."""
    spec = importlib.util.spec_from_file_location("check_tenant_pin", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# The requested shape: one function delegates to pgtenant.PinOrg, a sibling
# reads a tenant table with no role pin and no GUC. Under the old guard the file
# did not even reach the candidate filter (no set_config literal); once it did,
# PinOrg exempted the whole file.
PGTENANT_PIN_AND_UNPINNED_READ = """
    package fixture

    import (
        "context"
        "database/sql"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )

    func pinOne(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        return pgtenant.PinOrg(ctx, tx, orgID)
    }

    func readOne(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT id FROM ibex_core.directives WHERE org_id = $1`, uuid.Nil)
        return err
    }
"""

# The pure whole-file exemption: the file is a candidate (it writes the GUC)
# and it contains a role pin, so the old guard never inspected the second
# function.
DIRECT_PIN_AND_UNPINNED_READ = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func pinOne(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }

    func readOne(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.directives LIMIT 1`)
        return err
    }
"""

# Control: the only function pins both parts and reads nothing.
PIN_ONLY = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func pinOnly(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""

# Control: pgtenant.PinOrg and the tenant read are in the same function.
PIN_THEN_READ = """
    package fixture

    import (
        "context"
        "database/sql"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )

    func pinnedRead(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT id FROM ibex_core.directives LIMIT 1`)
        return err
    }
"""

# Control that keeps the current rule honest: a GUC write with no pin is the
# defect the guard already catches, so the scratch harness is proven live.
GUC_WITHOUT_PIN = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func unpinned(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""

# The heuristic's positive control: unexported and fed a transaction by the
# caller, so the guard assumes the caller pinned it and stays quiet.
UNEXPORTED_TX_HELPER_READ = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""

# The heuristic is narrow: exported code that merely happens to take a
# transaction is still an entry point someone can call with an unpinned tx.
EXPORTED_TX_READ = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func ReadAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""

# A definer call is not a table read: the reference is followed by ``(``.
DEFINER_CALL_ONLY = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readToken(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM ibex_core.auth_find_token_by_prefix($1)`, "ibex_pat")
        return err
    }
"""

# withReaderTx does NOT pin (services/auth/internal/repository/tenant.go:44-50),
# so a tenant read inside a literal passed to it is still an unpinned read.
WITH_READER_TX_READS_AGENTS = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readViaReader(ctx context.Context, db *sql.DB) error {
        return withReaderTx(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""

# withTenant DOES pin (role and GUC, in order) before invoking the literal, so
# the same read behind it is exempt.
WITH_TENANT_READS_AGENTS = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readViaTenant(ctx context.Context, db *sql.DB, orgID string) error {
        return withTenant(ctx, db, orgID, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""

# Exported -> lowercase delegation: the exported entry point takes an unpinned
# transaction and hands it to a helper that reads. The helper must not inherit
# the unexported-helper exemption when the only caller does not pin.
EXPORTED_DELEGATES_TO_LOWERCASE = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func GetAgents(ctx context.Context, tx *sql.Tx) error {
        return getAgents(ctx, tx)
    }

    func getAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""

# Only ibex_app enforces RLS. ibex_service is a full bypass, so a SET LOCAL
# ROLE for it is not a tenant pin.
SERVICE_ROLE_PIN_READ = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readAsService(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_service`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""

# Control for the role pin: ibex_app plus the GUC is a real pin.
APP_ROLE_PIN_READ = """
    package fixture

    import (
        "context"
        "database/sql"
    )

    func readAsApp(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""

# KNOWN LIMITATION: the guard is not order-sensitive. A pin written *after* the
# tenant read still passes, because any pin text in the function body satisfies
# the rule. This fixture asserts today's behaviour, not a guarantee.
#
# Exported, and its transaction is opened from a *sql.DB argument rather than
# received as a *sql.Tx parameter, so the unexported-*sql.Tx helper exemption
# cannot be the reason it passes: stray pin text is.
PIN_AFTER_READ = """
    package fixture

    import (
        "context"
        "database/sql"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )

    func ReadAgentsThenPin(ctx context.Context, db *sql.DB, orgID uuid.UUID) error {
        if _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); err != nil {
            return err
        }
        tx, err := db.BeginTx(ctx, nil)
        if err != nil {
            return err
        }
        defer func() { _ = tx.Rollback() }()
        return pgtenant.PinOrg(ctx, tx, orgID)
    }
"""

# KNOWN LIMITATION: the guard is not path-sensitive. A pin on only one branch of
# a conditional still passes, even though the read runs unpinned when that
# branch is not taken. This fixture asserts today's behaviour, not a guarantee.
#
# Exported, and its transaction is opened from a *sql.DB argument rather than
# received as a *sql.Tx parameter, so the unexported-*sql.Tx helper exemption
# cannot be the reason it passes: the branch-local pin text is.
CONDITIONAL_PIN = """
    package fixture

    import (
        "context"
        "database/sql"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )

    func MaybePinnedReadAgents(
        ctx context.Context, db *sql.DB, orgID uuid.UUID, pin bool,
    ) error {
        tx, err := db.BeginTx(ctx, nil)
        if err != nil {
            return err
        }
        defer func() { _ = tx.Rollback() }()
        if pin {
            if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
                return err
            }
        }
        _, err = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""


class TenantPinGuardTests(unittest.TestCase):
    def test_pgtenant_pin_in_one_function_does_not_exempt_an_unpinned_read(self) -> None:
        result = run_guard(PGTENANT_PIN_AND_UNPINNED_READ)
        self.assertEqual(
            result.returncode,
            1,
            "S08: a pgtenant.PinOrg call in one function must not cover a sibling "
            "function that reads a tenant table with no pin.\n" + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_direct_pin_in_one_function_does_not_exempt_an_unpinned_read(self) -> None:
        result = run_guard(DIRECT_PIN_AND_UNPINNED_READ)
        self.assertEqual(
            result.returncode,
            1,
            "S08: one SET LOCAL ROLE + set_config pair must not exempt the rest of "
            "the file; the sibling read has neither.\n" + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_a_file_whose_only_function_pins_correctly_passes(self) -> None:
        result = run_guard(PIN_ONLY)
        self.assertEqual(
            result.returncode,
            0,
            "a file whose only function pins both the role and the GUC must pass.\n"
            + report(result),
        )

    def test_pin_and_read_in_the_same_function_pass(self) -> None:
        result = run_guard(PIN_THEN_READ)
        self.assertEqual(
            result.returncode,
            0,
            "a tenant read behind pgtenant.PinOrg in the same function must pass.\n"
            + report(result),
        )

    def test_a_guc_write_without_any_pin_is_still_flagged(self) -> None:
        result = run_guard(GUC_WITHOUT_PIN)
        self.assertEqual(
            result.returncode,
            1,
            "the existing rule (GUC write with no role pin) must still fail; this "
            "proves the scratch checkout reaches the guard.\n" + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_an_unexported_helper_taking_a_tx_is_exempt(self) -> None:
        result = run_guard(UNEXPORTED_TX_HELPER_READ)
        self.assertEqual(
            result.returncode,
            0,
            "the heuristic's positive control: an unexported helper taking "
            "*sql.Tx is assumed to have been handed a pinned transaction.\n"
            + report(result),
        )

    def test_an_exported_function_taking_a_tx_is_not_exempt(self) -> None:
        result = run_guard(EXPORTED_TX_READ)
        self.assertEqual(
            result.returncode,
            1,
            "the heuristic must stay narrow: an exported function taking *sql.Tx "
            "is an entry point and cannot rely on the caller's pin.\n"
            + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_a_definer_call_is_not_a_table_read(self) -> None:
        result = run_guard(DEFINER_CALL_ONLY)
        self.assertEqual(
            result.returncode,
            0,
            "ibex_core.auth_find_token_by_prefix(...) is a function call, not a "
            "table reference.\n" + report(result),
        )

    def test_a_literal_passed_to_with_reader_tx_is_not_exempt(self) -> None:
        result = run_guard(WITH_READER_TX_READS_AGENTS)
        self.assertEqual(
            result.returncode,
            1,
            "withReaderTx does not pin; a tenant read inside its literal must "
            "fail.\n" + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_a_literal_passed_to_with_tenant_is_exempt(self) -> None:
        result = run_guard(WITH_TENANT_READS_AGENTS)
        self.assertEqual(
            result.returncode,
            0,
            "withTenant pins role and GUC before invoking the literal, so the "
            "same read behind it must pass.\n" + report(result),
        )

    def test_exported_delegation_to_a_lowercase_helper_is_not_exempt(self) -> None:
        result = run_guard(EXPORTED_DELEGATES_TO_LOWERCASE)
        self.assertEqual(
            result.returncode,
            1,
            "an exported function that hands an unpinned tx to a lowercase helper "
            "must not inherit the unexported-helper exemption.\n" + report(result),
        )
        self.assertIn("getAgents", result.stderr)

    def test_only_ibex_app_counts_as_a_role_pin(self) -> None:
        result = run_guard(SERVICE_ROLE_PIN_READ)
        self.assertEqual(
            result.returncode,
            1,
            "SET LOCAL ROLE ibex_service is a full RLS bypass, not a tenant pin.\n"
            + report(result),
        )
        self.assertIn(FIXTURE, result.stderr)

    def test_ibex_app_with_the_guc_is_a_real_pin(self) -> None:
        result = run_guard(APP_ROLE_PIN_READ)
        self.assertEqual(
            result.returncode,
            0,
            "SET LOCAL ROLE ibex_app plus the GUC is the pin the guard requires.\n"
            + report(result),
        )


class KnownLimitTests(unittest.TestCase):
    """Assert the guard's *current* behaviour at its known blind spots.

    These are limitations, not guarantees: each one documents a shape the guard
    does not catch, so a green run is not misread as proof. They are ordinary
    passing assertions (no xfail) because the point is to notice if the
    behaviour ever changes, not to ask for a fix.
    """

    def test_pin_after_read_still_passes(self) -> None:
        result = run_guard(PIN_AFTER_READ)
        self.assertEqual(
            result.returncode,
            0,
            "KNOWN LIMITATION: a pin written after the tenant read passes today "
            "because the guard is not order-sensitive. The fixture is exported and "
            "takes *sql.DB, so the helper exemption cannot be what passes it. This "
            "asserts the current behaviour, not that the read is safe.\n" + report(result),
        )

    def test_pin_on_one_branch_still_passes(self) -> None:
        result = run_guard(CONDITIONAL_PIN)
        self.assertEqual(
            result.returncode,
            0,
            "KNOWN LIMITATION: a pin on only one branch of a conditional passes "
            "today because the guard is not path-sensitive. The fixture is exported "
            "and takes *sql.DB, so the helper exemption cannot be what passes it. "
            "This asserts the current behaviour, not that the unpinned branch is "
            "safe.\n"
            + report(result),
        )


class AllowlistSemanticsTests(unittest.TestCase):
    """An allowlist entry exempts one function, not the whole file."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()

    def test_an_allowlisted_function_does_not_hide_a_sibling(self) -> None:
        body = textwrap.dedent(
            """
            package fixture

            import (
                "context"
                "database/sql"
            )

            func AllowedRead(ctx context.Context, tx *sql.Tx) error {
                _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return err
            }

            func OtherRead(ctx context.Context, tx *sql.Tx) error {
                _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return err
            }
            """
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.go"
            path.write_text(body, encoding="utf-8")
            original = self.guard.ALLOWED
            self.guard.ALLOWED = (
                self.guard.AllowlistEntry(
                    file=str(path),
                    function="AllowedRead",
                    reason="test: ibex_core.agents owner-DSN CLI path",
                    date="2026-12-06",
                ),
            )
            try:
                violations = self.guard.tenant_pin_violations(str(path))
            finally:
                self.guard.ALLOWED = original
        joined = "\n".join(violations)
        self.assertIn("OtherRead", joined, "a sibling function must still be scanned")
        self.assertNotIn("AllowedRead", joined, "the named function is exempt")


class PrivacyAuditImportGuardTests(unittest.TestCase):
    """The privacyaudit allowlist is justified by no service importing the package.

    Every ``packages/privacyaudit`` entry in ALLOWED rests on that package being
    an owner-DSN CLI path with no service caller. If a non-``cmd``, non-test file
    imports it, that justification is stale, so this test fails and forces a
    re-review rather than letting the exemption silently cover service code.
    """

    IMPORT_LITERAL = '"github.com/Rick1330/ibex-harness/packages/privacyaudit"'

    def test_no_service_imports_privacyaudit(self) -> None:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        result = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            ["git", "grep", "-l", "-F", self.IMPORT_LITERAL, "--", "*.go"],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn(
            result.returncode,
            (0, 1),
            f"git grep failed: {result.stderr.strip()}",
        )
        offenders = [
            path
            for path in result.stdout.splitlines()
            if path
            and not path.endswith("_test.go")
            and not path.startswith("infra/scripts/cmd/")
            and not path.startswith("packages/privacyaudit/")
        ]
        self.assertEqual(
            offenders,
            [],
            "packages/privacyaudit must stay an owner-DSN CLI-only package; "
            "these non-cmd, non-test files import it, so the allowlist reasons "
            "are stale: " + ", ".join(offenders),
        )


class AllowlistAntiRotTests(unittest.TestCase):
    """Keep ALLOWED small, justified, and tied to the migrations it cites."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()
        cls.allowed = cls.guard.ALLOWED

    def _function_names(self, path: str) -> set[str]:
        source = (REPO / path).read_text(encoding="utf-8", errors="replace")
        masked, _ = self.guard.lex(source)
        return {unit.name for unit in self.guard._declarations(masked) if unit.name}

    def test_allowlist_is_at_most_three_complete_entries(self) -> None:
        self.assertLessEqual(len(self.allowed), 3, "ALLOWED is growing; justify it")
        for entry in self.allowed:
            self.assertTrue(entry.file.endswith(".go"), f"{entry.file}: must be a Go file")
            self.assertIn("/", entry.file, f"{entry.file}: must be a repository path")
            self.assertTrue((REPO / entry.file).is_file(), f"missing allowlisted file: {entry.file}")
            self.assertTrue(entry.function, "every entry must name a function")
            self.assertTrue(entry.reason.strip(), "every entry must carry a reason")
            self.assertRegex(entry.date, r"^\d{4}-\d{2}-\d{2}$")

    def test_every_named_function_exists_in_its_file(self) -> None:
        for entry in self.allowed:
            names = self._function_names(entry.file)
            self.assertIn(
                entry.function,
                names,
                f"{entry.file}: allowlisted function {entry.function!r} does not exist",
            )

    def test_every_reason_names_an_ident_that_exists_in_migrations(self) -> None:
        corpus = "\n".join(
            migration.read_text(encoding="utf-8", errors="replace")
            for migration in MIGRATIONS.rglob("*")
            if migration.is_file()
        )
        migration_idents = set(
            re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", corpus)
        )
        self.assertTrue(migration_idents, "no ibex_core identifiers found in migrations")
        for entry in self.allowed:
            named = set(
                re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", entry.reason)
            )
            self.assertTrue(
                named, f"{entry.file}: reason must name the ibex_core identifier it relies on"
            )
            missing = sorted(named - migration_idents)
            self.assertEqual(
                missing,
                [],
                f"{entry.file}: reason cites identifiers absent from the migrations: {missing}",
            )

    def test_each_ident_is_a_definer_function_or_the_file_is_owner_dsn_cli(self) -> None:
        corpus = "\n".join(
            migration.read_text(encoding="utf-8", errors="replace")
            for migration in MIGRATIONS.rglob("*")
            if migration.is_file()
        )
        definer_idents = self._definer_idents(corpus)
        for entry in self.allowed:
            named = set(re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", entry.reason))
            for ident in named:
                self.assertTrue(
                    ident in definer_idents or self._owner_dsn_cli(entry.file),
                    f"{entry.file}: {ident} is neither a SECURITY DEFINER function nor "
                    "the file an owner-DSN CLI path",
                )

    def _definer_idents(self, corpus: str) -> set[str]:
        idents: set[str] = set()
        pattern = re.compile(
            r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+ibex_core\.([A-Za-z_]\w*)",
            re.IGNORECASE,
        )
        for match in pattern.finditer(corpus):
            rest = corpus[match.start():]
            following = re.search(r"\n\s*CREATE\s+", rest, re.IGNORECASE)
            window = rest[: following.start()] if following else rest
            if re.search(r"\bSECURITY\s+DEFINER\b", window, re.IGNORECASE):
                idents.add(match.group(1))
        return idents

    def _owner_dsn_cli(self, file: str) -> bool:
        """True when a ``main`` package under infra/scripts/cmd imports the file's package."""
        package_dir = Path(file).parent.as_posix()
        marker = f"/{package_dir}\""
        cmd_dir = REPO / "infra" / "scripts" / "cmd"
        if not cmd_dir.is_dir():
            return False
        for candidate in cmd_dir.rglob("*.go"):
            text = candidate.read_text(encoding="utf-8", errors="replace")
            if "package main" in text and marker in text:
                return True
        return False

    def test_no_entry_duplicates_another(self) -> None:
        pairs = [(entry.file, entry.function) for entry in self.allowed]
        self.assertEqual(len(pairs), len(set(pairs)), "duplicate allowlist entry")

    def test_allowlist_targets_files_and_functions_not_tx_receivers(self) -> None:
        for entry in self.allowed:
            self.assertNotIn(":", entry.file, f"{entry.file}: keys must be files, not file:function")
            self.assertNotRegex(entry.function, r"^with\w*Tx$", "with*Tx helpers are never allowlisted")

    def test_the_real_repository_is_clean(self) -> None:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        result = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            [sys.executable, str(SCRIPT)],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            "the real tree must satisfy the guard; do not widen ALLOWED to hide "
            "an unexpected violation.\n" + report(result),
        )
        self.assertLessEqual(len(self.allowed), 3)


if __name__ == "__main__":
    unittest.main()
