#!/usr/bin/env python3
"""Mechanism cases: the real scripts, and what they do when PITR cannot run.

The report writer is only half of the honesty boundary: the producer decides
what it observed. These cases drive `restore-drill.sh` and
`pgbackrest-restore.sh` themselves, with a stubbed container engine, so the
mechanism guard, the target comparison, the exit trap and the report write are
the ones that ship.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess  # nosec B404 - the drill tests must run the real scripts; argv is fixed and there is no shell
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from restore_drill_test_support import DRILL_SH, PITR_RESTORE_SH, PITR_TIME_SH

# A local throwaway database that is never connected to: the mechanism guard and
# the refusal path both fire before any database access. Not a credential.
_DSN_FIXTURE = "postgres://drill:drill@127.0.0.1:1/drill?sslmode=disable"

# Commands the drill needs before it reaches the mechanism guard. pgbackrest is
# deliberately absent from the directory, which is the condition under test;
# nothing here is a stub of the script's own logic.
_DRILL_PATH_COMMANDS = (
    "bash",
    "cat",
    "date",
    "dirname",
    "grep",
    "mkdir",
    "python3",
    "seq",
    "sleep",
    "tail",
    "tee",
    "tr",
)

# Container-engine stub for the scratch PITR path. Every psql answer is matched
# on the SQL the script actually issues, so a query this stub does not know
# returns nothing — which the script must treat as unmeasured, not as a pass.
# The values are fixtures: none is a credential and none is real cluster data.
_ENGINE_STUB = r"""#!/usr/bin/env bash
set -u
printf 'ENGINE %s\n' "$*" >>"${STUB_LOG:-/dev/null}"
first="${1:-}"
shift || true
case "$first" in
  volume | rm | logs | run) exit 0 ;;
  inspect) printf '%s\n' "${STUB_NETWORK:-stubnet}"; exit 0 ;;
  compose)
    case " $* " in
      *" stop "*) exit 1 ;;
      *" ps -q objectstore "*) printf 'objectcid\n' ;;
      *" config "*) printf '%s\n' "${STUB_COMPOSE_CONFIG:-}" ;;
      *) : ;;
    esac
    exit 0
    ;;
  exec)
    case " $* " in
      *"SET LOCAL ROLE ibex_app"*)
        if [[ -n "${STUB_RLS_OUTPUT+x}" ]]; then
          printf '%b\n' "$STUB_RLS_OUTPUT"
        else
          printf 'BEGIN\nSET\n'
          printf 'a_own=%s\n' "${STUB_A_OWN:-1}"
          printf 'a_cross=%s\n' "${STUB_A_CROSS:-0}"
          printf 'b_own=%s\n' "${STUB_B_OWN:-1}"
          printf 'b_cross=%s\n' "${STUB_B_CROSS:-0}"
          printf 'COMMIT\n'
        fi
        exit "${STUB_RLS_EXIT:-0}"
        ;;
      *"deleted_at IS NULL"*)
        if [[ -n "${STUB_ORG_IDS+x}" ]]; then
          printf '%b\n' "$STUB_ORG_IDS"
        else
          printf '11111111-1111-4111-8111-111111111111\n'
          printf '22222222-2222-4222-8222-222222222222\n'
        fi
        ;;
      *pg_is_in_recovery*) printf 'f\n' ;;
      *pg_last_xact_replay_timestamp*) printf '%s|12345678\n' "${STUB_REPLAY_US:--1}" ;;
      *ibex_core.organizations*) printf '2\n' ;;
      *ibex_core.memories*) printf '9\n' ;;
      *) : ;;
    esac
    exit 0
    ;;
esac
exit 0
"""


class RestoreRequest(NamedTuple):
    """One scratch restore: where, to which target, and where the report goes."""

    root: Path
    target: str
    replay_us: int
    report: Path
    scratch: str | None = "stubvol"


def utc_micros(iso: str) -> int:
    """Integer microseconds for an ISO8601 UTC timestamp, without float rounding."""
    parsed = datetime.datetime.fromisoformat(iso)
    epoch = datetime.datetime(1970, 1, 1, tzinfo=datetime.UTC)
    delta = parsed - epoch
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def run_bash(script: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    """Run a repository script with a fixed argv and no shell."""
    # Fixed argv, no shell: the only variable is the script path this test owns.
    return subprocess.run(  # nosec B603
        ["/bin/bash", str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def command_path(directory: Path, commands: tuple[str, ...]) -> Path:
    """A PATH holding only ``commands``, so pgbackrest is deliberately absent."""
    directory.mkdir(exist_ok=True)
    for name in commands:
        found = shutil.which(name)
        if found:
            os.symlink(found, directory / name)
    return directory


def drill_env(root: Path, *, mechanism: str | None) -> dict[str, str]:
    """The drill's environment, with pgbackrest missing from PATH.

    ``mechanism`` is how the caller requests pgBackRest: ``None`` leaves
    ``IBEX_DRILL_MECHANISM`` unset for the flag form, and a value sets it for the
    environment form.
    """
    env = {
        **os.environ,
        "PATH": str(command_path(root / "bin", _DRILL_PATH_COMMANDS)),
        "RESTORE_DRILL_REPORT_DIR": str(root / "reports"),
        "IBEX_DRILL_METRICS_PATH": str(root / "metrics.prom"),
        "IBEX_DRILL_ENVIRONMENT_CLASS": "test-harness",
        "SKIP_COMPOSE": "1",
        "POSTGRES_DSN": _DSN_FIXTURE,
    }
    env.pop("IBEX_DRILL_MECHANISM", None)
    env.pop("POSTGRES_CONTAINER", None)
    if mechanism is not None:
        env["IBEX_DRILL_MECHANISM"] = mechanism
    return env


def restore_env(request: RestoreRequest) -> dict[str, str]:
    """The environment `pgbackrest-restore.sh` runs a scratch restore under."""
    root = request.root
    bindir = root / "bin"
    bindir.mkdir(exist_ok=True)
    stub = bindir / "stub-engine"
    stub.write_text(_ENGINE_STUB, encoding="utf-8")
    stub.chmod(0o755)
    conf = root / "pgbackrest.conf"
    conf.write_text("[global]\nrepo1-type=s3\n", encoding="utf-8")
    compose = root / "compose.yml"
    compose.write_text("services: {}\n", encoding="utf-8")
    env = {
        **os.environ,
        # Fixtures for a throwaway local repository: nothing here reaches a
        # network and no credential is real. Bandit B105 reads the names.
        "PGBACKREST_REPO1_CIPHER_PASS": "fixture-cipher",  # nosec B105
        "PGBACKREST_REPO1_S3_KEY": "fixture-key",
        "PGBACKREST_REPO1_S3_KEY_SECRET": "fixture-secret",  # nosec B105
        "PGBACKREST_CONF": str(conf),
        "PGBACKREST_STANZA": "ibex-main",
        "COMPOSE_FILE": str(compose),
        "IBEX_CONTAINER_CLI": str(stub),
        "PGBACKREST_RESTORE_TARGET": request.target,
        "PGBACKREST_RESTORE_REPORT": str(request.report),
        # A host data directory that does not exist, so the destructive branch
        # refuses deterministically when no scratch volume is given.
        "PGBACKREST_PGDATA": str(root / "no-such-datadir"),
        "STUB_REPLAY_US": str(request.replay_us),
        "STUB_LOG": str(root / "engine.log"),
        # Compose metadata for the profile: what a stopped primary still
        # answers, and the identity a recovery must connect with.
        "STUB_COMPOSE_CONFIG": (
            '{"services": {"postgres": {"environment": '
            '{"POSTGRES_USER": "ibex", "POSTGRES_DB": "ibex"}}}}'
        ),
        "TMPDIR": str(root),
    }
    if request.scratch is None:
        env.pop("PGBACKREST_RESTORE_SCRATCH_VOLUME", None)
    else:
        env["PGBACKREST_RESTORE_SCRATCH_VOLUME"] = request.scratch
    return env


def run_restore(
    request: RestoreRequest, *, with_report: bool = True, **extra_env: str
) -> subprocess.CompletedProcess:
    """Drive the shipped restore script through its scratch branch."""
    env = restore_env(request)
    if not with_report:
        env.pop("PGBACKREST_RESTORE_REPORT", None)
    env.update(extra_env)
    return run_bash(PITR_RESTORE_SH, env)


class DrillMechanismFallbackTests(unittest.TestCase):
    """`--mechanism=pgbackrest` must fail, not degrade into pg_dump."""

    def test_pgbackrest_mechanism_fails_loudly_when_absent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc = run_bash(DRILL_SH, drill_env(root, mechanism=None), "--mechanism=pgbackrest")
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 1, output)
            self.assertIn("refusing to fall back to pg_dump", output)
            self.assertIn("pgbackrest binary is not installed", output)
            # It failed before touching a database: no seeding, no data loss.
            self.assertNotIn("seeding org markers", output)
            written = json.loads((root / "reports" / "restore-drill-report.json").read_text())
            self.assertEqual(written["postgres"]["mechanism"], "unavailable")
            self.assertTrue(written["blocked_by"])
            self.assertFalse(written["postgres"]["rpo_pass"])
            self.assertFalse(written["evidence_eligible"])
            self.assertEqual(written["environment_class"], "test-harness")
            # A run that never restored used no target, so it records none.
            self.assertIsNone(written["postgres"]["restore_target"])
            # The producer's own value: this run measured nothing, so isolation
            # is "not measured" (null), never `false` (measured and failed).
            self.assertIsNone(written["tenant_isolation_post_restore"])

    def test_env_equivalent_selects_the_same_path(self) -> None:
        # The env form and the flag form must select the same mechanism.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc = run_bash(DRILL_SH, drill_env(root, mechanism="pgbackrest"))
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 1, output)
            self.assertIn("refusing to fall back to pg_dump", output)
            written = json.loads((root / "reports" / "restore-drill-report.json").read_text())
            self.assertEqual(written["postgres"]["mechanism"], "unavailable")


class DrillIsolationProducerTests(unittest.TestCase):
    """The drill's own report must not turn an unmeasured check into a failure.

    These cases drive the shipped script, not a hand-written environment: the
    value under test is the one the producer writes at the isolation section.
    """

    def test_a_drill_with_no_rls_dsn_records_isolation_as_unmeasured(self) -> None:
        # No container runtime and no POSTGRES_RLS_DSN, so the cross-tenant check
        # never runs. The producer must write null, not false. This run is an
        # ALLOW_NO_DB smoke, so the writer accepts the null with a residual and
        # writes the report. Without the smoke flag the run exits at the seed
        # step, before it can reach this section.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = drill_env(root, mechanism="pg_dump")
            env["ALLOW_NO_DB"] = "1"
            proc = run_bash(DRILL_SH, env)
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            self.assertIn("tenant isolation unproven", output)
            written = json.loads((root / "reports" / "restore-drill-report.json").read_text())
            self.assertIsNone(written["tenant_isolation_post_restore"])
            self.assertEqual(
                written["residual"], "tenant_isolation_unproven_no_postgres"
            )


class PitrRestoreScriptTests(unittest.TestCase):
    """End-to-end cases against the real restore script, with a stubbed engine.

    The report writer is only half of the honesty boundary: the producer decides
    what it observed. These cases drive `pgbackrest-restore.sh` through its
    scratch branch so the comparison, the exit trap and the report write are the
    ones that ship.
    """

    def test_replay_fractionally_before_the_target_passes(self) -> None:
        # The defect: replay .800 against target .900. PostgreSQL rounds the
        # replay epoch to 49 and `date +%s` truncates the target to 48, so the
        # whole-second comparison failed a restore that was correct.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48.900Z",
                    replay_us=utc_micros("2026-11-16T07:42:48.800Z"),
                    report=report,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            self.assertIn("recovery target reached", output)
            written = json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(written["postgres"]["recovery_target_reached"])
            self.assertEqual(
                written["postgres"]["recovery_replay_timestamp"],
                "2026-11-16T07:42:48.800000Z",
            )
            self.assertTrue(written["postgres"]["restore_ok"])
            # The producer records the branch it took, and the scratch branch
            # now measures post-restore tenant isolation read-only.
            self.assertEqual(written["postgres"]["restore_target"], "scratch")
            self.assertTrue(written["tenant_isolation_post_restore"])
            self.assertNotIn("residual", written)
            self.assertTrue(written["evidence_eligible"])
            self.assertFalse(written["postgres"]["rpo_pass"])
            self.assertEqual(
                written["postgres_rpo_residual"],
                "targeted_restore_proves_target_not_rpo",
            )
            calls = (root / "engine.log").read_text(encoding="utf-8")
            self.assertIn("SET LOCAL ROLE ibex_app", calls)
            self.assertIn("app.current_org_id", calls)
            self.assertIn("-U ibex -d ibex", calls)
            self.assertNotIn("-U postgres", calls)

    def test_replay_fractionally_after_the_target_fails(self) -> None:
        # The other half of the same comparison: rounding must not hide a miss.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48.100Z",
                    replay_us=utc_micros("2026-11-16T07:42:48.900Z"),
                    report=report,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("replayed past the target", output)
            written = json.loads(report.read_text(encoding="utf-8"))
            self.assertFalse(written["postgres"]["recovery_target_reached"])
            self.assertFalse(written["postgres"]["restore_ok"])
            self.assertTrue(written["blocked_by"])

    def test_unproven_target_fails_a_targeted_restore(self) -> None:
        # psql failing, a malformed row, or replay == -1 leaves the result empty.
        # A targeted restore with an unproven target is not a success.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48Z",
                    replay_us=-1,
                    report=report,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("did not prove the requested target", output)
            written = json.loads(report.read_text(encoding="utf-8"))
            self.assertIsNone(written["postgres"]["recovery_target_reached"])
            self.assertFalse(written["postgres"]["restore_ok"])
            self.assertFalse(written["postgres"]["rpo_pass"])
            self.assertFalse(written["evidence_eligible"])
            self.assertTrue(written["blocked_by"])

    def test_offline_primary_uses_the_profile_identity(self) -> None:
        # The live primary is stopped — the exact state of a real recovery. The
        # restored cluster is bootstrapped with the profile's `ibex` role, so a
        # verification that connected as `postgres` would fail every query for
        # 120 s and fail a restore that worked.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48Z",
                    replay_us=utc_micros("2026-11-16T07:42:47Z"),
                    report=report,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            calls = (root / "engine.log").read_text(encoding="utf-8")
            self.assertIn("-U ibex -d ibex", calls)
            self.assertNotIn("-U postgres", calls)
            written = json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(written["postgres"]["recovery_target_reached"])

    def test_unexplained_failure_replaces_a_stale_success(self) -> None:
        # A run that dies before any caller records a reason must still leave a
        # report saying why — and must not leave the previous run's success.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            report.write_text(
                # Field names, not credentials: Bandit B105 reads the "_pass"
                # suffix as a password-like literal.
                json.dumps({"evidence_eligible": True, "postgres": {"rpo_pass": True}}),  # nosec B105
                encoding="utf-8",
            )
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48Z",
                    replay_us=utc_micros("2026-11-16T07:42:47Z"),
                    report=report,
                    scratch=None,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("refused: could not stop Postgres", output)
            written = json.loads(report.read_text(encoding="utf-8"))
            # The stale success is gone: this is the current run's report.
            self.assertFalse(written["evidence_eligible"])
            self.assertFalse(written["postgres"]["rpo_pass"])
            self.assertEqual(written["postgres"]["mechanism"], "unavailable")
            self.assertTrue(written["blocked_by"])
            self.assertIn("exited with status", written["blocked_by"])
            self.assertFalse(written["evidence_eligible"])

    def test_report_write_failure_fails_a_successful_restore(self) -> None:
        # The restore and its verification succeed, then the report cannot be
        # written. A run that cannot produce evidence must not exit zero.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report_dir = root / "report-is-a-directory"
            report_dir.mkdir()
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48Z",
                    replay_us=utc_micros("2026-11-16T07:42:47Z"),
                    report=report_dir,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertIn("scratch restore ok", output)
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("could not write the report", output)
            self.assertIn("the PITR report writer failed", output)

    def _scratch_request(self, root: Path) -> RestoreRequest:
        return RestoreRequest(
            root=root,
            target="2026-11-16T07:42:48Z",
            replay_us=utc_micros("2026-11-16T07:42:47Z"),
            report=root / "pitr-report.json",
        )

    def _assert_scratch_cleanup_ran(self, root: Path) -> None:
        calls = (root / "engine.log").read_text(encoding="utf-8")
        self.assertIn("rm -f ibex-pitr-verify-", calls)

    def _assert_isolation_report_failure(
        self, request: RestoreRequest, output: str
    ) -> None:
        self.assertIn("tenant isolation check failed", output)
        written = json.loads(request.report.read_text(encoding="utf-8"))
        self.assertIs(written["tenant_isolation_post_restore"], False)
        self.assertFalse(written["evidence_eligible"])

    def test_scratch_restore_measures_post_restore_tenant_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = self._scratch_request(root)
            proc = run_restore(request)
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            self.assertIn(
                "tenant isolation A_own=1 A_cross=0 B_own=1 B_cross=0 ok=true",
                output,
            )
            written = json.loads(request.report.read_text(encoding="utf-8"))
            self.assertEqual(written["postgres"]["restore_target"], "scratch")
            self.assertTrue(written["tenant_isolation_post_restore"])
            self.assertNotIn("residual", written)
            self.assertTrue(written["evidence_eligible"])
            calls = (root / "engine.log").read_text(encoding="utf-8")
            self.assertIn("SET LOCAL ROLE ibex_app", calls)
            self.assertIn("app.current_org_id", calls)
            self.assertIn("deleted_at IS NULL", calls)
            self.assertIn("-U ibex -d ibex", calls)
            self.assertNotIn("-U postgres", calls)
            # The verify container is removed before the report is written.
            self.assertIn("rm -f ibex-pitr-verify-", calls)

    def test_cross_tenant_visibility_is_a_measured_failure(self) -> None:
        for overrides in (
            {"STUB_A_CROSS": "1"},
            {"STUB_B_CROSS": "1"},
            {"STUB_A_OWN": "0"},
        ):
            with self.subTest(overrides=overrides), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                request = self._scratch_request(root)
                proc = run_restore(request, **overrides)
                output = proc.stdout + proc.stderr
                self.assertNotEqual(proc.returncode, 0, output)
                self._assert_isolation_report_failure(request, output)
                self._assert_scratch_cleanup_ran(root)

    def test_unmeasured_isolation_cases_leave_evidence_eligible(self) -> None:
        cases = (
            (
                "fewer than two orgs",
                "11111111-1111-4111-8111-111111111111",
                "tenant isolation unmeasured",
                None,
            ),
            (
                "zero org rows",
                "",
                "tenant isolation unmeasured: expected two active organizations, read 0",
                "read 1",
            ),
            (
                "invalid org ids",
                "not-a-uuid\n11111111-1111-4111-8111-111111111111",
                "tenant isolation unmeasured",
                None,
            ),
        )
        for why, org_ids, expected, forbidden in cases:
            with self.subTest(why=why), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                request = self._scratch_request(root)
                proc = run_restore(request, STUB_ORG_IDS=org_ids)
                output = proc.stdout + proc.stderr
                self.assertEqual(proc.returncode, 0, output)
                self.assertIn(expected, output)
                if forbidden is not None:
                    self.assertNotIn(forbidden, output)
                written = json.loads(request.report.read_text(encoding="utf-8"))
                self.assertTrue(written["postgres"]["recovery_target_reached"])
                self.assertIsNone(written["tenant_isolation_post_restore"])
                self.assertEqual(
                    written["residual"], "tenant_isolation_not_measured_pitr"
                )
                self.assertTrue(written["evidence_eligible"])

    def test_incomplete_rls_output_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = self._scratch_request(root)
            proc = run_restore(request, STUB_RLS_OUTPUT="BEGIN\nSET\n")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("failing closed", output)
            self._assert_isolation_report_failure(request, output)
            self._assert_scratch_cleanup_ran(root)

    def test_rls_query_nonzero_exit_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = self._scratch_request(root)
            proc = run_restore(request, STUB_RLS_EXIT="1")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("RLS transaction exited with status 1", output)
            self._assert_isolation_report_failure(request, output)
            self._assert_scratch_cleanup_ran(root)

    def test_isolation_failure_without_report_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = self._scratch_request(root)
            proc = run_restore(request, with_report=False, STUB_A_CROSS="1")
            output = proc.stdout + proc.stderr
            self.assertNotEqual(proc.returncode, 0, output)
            self.assertIn("tenant isolation check failed", output)
            self.assertNotIn("The restored cluster is not running", output)
            self._assert_scratch_cleanup_ran(root)

    def test_unmeasured_isolation_without_report_still_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = self._scratch_request(root)
            proc = run_restore(
                request,
                with_report=False,
                STUB_ORG_IDS="11111111-1111-4111-8111-111111111111",
            )
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, output)
            self.assertIn("tenant isolation unmeasured", output)
            self.assertIn("The restored cluster is not running", output)


def iso_micros(raw: str) -> str:
    """Call the shipped converter, which is sourced and never executed."""
    proc = subprocess.run(  # nosec B603 - fixed argv, no shell interpolation of the value
        ["/bin/bash", "-c", 'source "$1"; iso_micros "$2"', "iso_micros", str(PITR_TIME_SH), raw],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.stdout.strip()


class RecoveryTargetOffsetTests(unittest.TestCase):
    """A recovery target without a UTC offset has no defined instant."""

    # Every accepted form: `Z`, and the numeric offsets pgBackRest also takes.
    _WITH_OFFSET = (
        "2026-11-16T07:42:48Z",
        "2026-11-16T07:42:48+00",
        "2026-11-16T07:42:48+0000",
        "2026-11-16T07:42:48+00:00",
        "2026-11-16T07:42:48.900-05:30",
    )

    def test_iso_micros_refuses_a_zoneless_timestamp(self) -> None:
        # `date -d` would read this in the host's local time.
        self.assertEqual(iso_micros("2026-11-16T07:42:48"), "")

    def test_iso_micros_parses_every_offset_form(self) -> None:
        for target in self._WITH_OFFSET:
            with self.subTest(target=target):
                self.assertRegex(iso_micros(target), r"^[0-9]+$")

    def test_zoneless_restore_target_is_rejected_before_the_restore(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "pitr-report.json"
            proc = run_restore(
                RestoreRequest(
                    root=root,
                    target="2026-11-16T07:42:48",
                    replay_us=utc_micros("2026-11-16T07:42:47Z"),
                    report=report,
                )
            )
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 2, output)
            self.assertIn("explicit UTC offset", output)
            # Nothing was parsed, restored or stopped.
            self.assertNotIn("scratch restore ok", output)
            written = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(written["postgres"]["mechanism"], "unavailable")
            self.assertTrue(written["blocked_by"])

    def test_zoneless_drill_target_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc = run_bash(
                DRILL_SH,
                drill_env(root, mechanism=None),
                "--target=2026-11-16T07:42:48",
            )
            output = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 2, output)
            self.assertIn("explicit UTC offset", output)

    def test_offset_forms_pass_the_drill_validator(self) -> None:
        # The validator must not reject a legitimate offset. Reaching the
        # mechanism guard is the proof that the target was accepted.
        for target in self._WITH_OFFSET:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                proc = run_bash(
                    DRILL_SH,
                    drill_env(root, mechanism=None),
                    "--mechanism=pgbackrest",
                    f"--target={target}",
                )
                output = proc.stdout + proc.stderr
                self.assertNotIn("explicit UTC offset", output)
                self.assertEqual(proc.returncode, 1, output)
                self.assertIn("refusing to fall back to pg_dump", output)


if __name__ == "__main__":
    unittest.main()
