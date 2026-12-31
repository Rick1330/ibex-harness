#!/usr/bin/env python3
"""Tests for the read-only benchmark provenance derivation audit.

The audit must stay honest: it derives only what the repository can prove from git objects,
never promotes an unrecorded run, never invents runner identity, and renders deterministic JSON.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import io
import json
import shutil
import subprocess  # nosec B404 - fixed argv, no shell
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from benchmark_test_support import ROOT, SCRIPTS, load_module  # noqa: E402

audit = load_module(
    "audit_benchmark_provenance",
    SCRIPTS / "audit_benchmark_provenance.py",
)
EVIDENCE = ROOT / "engineering" / "evidence" / "benchmark-provenance-audit.v1.json"
RUN_KEYS = {
    "index",
    "sha",
    "short_sha",
    "recorded",
    "run_url",
    "run_timestamp",
    "git_commit_present",
    "git_commit_timestamp",
    "derived_corpus_identity",
    "missing_for_recorded",
}


@functools.lru_cache(maxsize=1)
def audit_text() -> str:
    return audit.render_audit(audit.build_audit())


@functools.lru_cache(maxsize=1)
def audit_payload() -> dict[str, object]:
    return json.loads(audit_text())


def _git_executable() -> str:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git executable not found on PATH; tests need git")
    return git


def _git(root: Path, *args: str) -> str:
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit -- fixed argv, resolved git path, no shell, no user input
    result = subprocess.run(  # nosec B603 B607 - fixed argv, no shell, repo-controlled args
        [_git_executable(), *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def _init_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "audit@example.invalid")
    _git(root, "config", "user.name", "Audit Test")


def _commit_all(root: Path, message: str) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


class AuditPayloadTests(unittest.TestCase):
    def test_summary_matches_current_artifacts(self) -> None:
        summary = audit_payload()["summary"]
        self.assertEqual(summary["artifact_count"], 5)
        self.assertEqual(summary["run_count"], 153)
        self.assertEqual(summary["recorded_count"], 2)
        self.assertEqual(summary["unrecorded_count"], 151)
        self.assertEqual(summary["newly_recorded"], 0)
        self.assertEqual(summary["derivable_commit_count"], 152)
        self.assertEqual(summary["missing_commit_count"], 1)
        self.assertEqual(summary["corpus_registered_run_count"], 50)
        self.assertEqual(summary["corpus_less_run_count"], 103)
        self.assertEqual(summary["derivable_corpus_identity_count"], 49)
        self.assertEqual(summary["unavailable_corpus_identity_count"], 1)

    def test_artifact_digests_and_paths_are_current(self) -> None:
        artifacts = audit_payload()["artifacts"]
        self.assertEqual(
            [artifact["path"] for artifact in artifacts],
            sorted(artifact["path"] for artifact in artifacts),
        )
        for artifact in artifacts:
            path = ROOT / artifact["path"]
            self.assertEqual(
                artifact["sha256"], hashlib.sha256(path.read_bytes()).hexdigest()
            )
            self.assertEqual(
                artifact["run_count"],
                artifact["recorded_count"] + artifact["unrecorded_count"],
            )

    def test_no_unrecorded_run_is_promoted(self) -> None:
        artifacts = audit_payload()["artifacts"]
        recorded_total = 0
        unrecorded_total = 0
        for artifact in artifacts:
            raw_runs = json.loads((ROOT / artifact["path"]).read_text(encoding="utf-8"))[
                "runs"
            ]
            self.assertEqual(len(raw_runs), len(artifact["runs"]))
            for entry, raw in zip(artifact["runs"], raw_runs, strict=True):
                provenance = raw.get("provenance")
                expected = (
                    isinstance(provenance, dict)
                    and provenance.get("status") == "recorded"
                )
                self.assertEqual(entry["recorded"], expected)
                if entry["recorded"]:
                    recorded_total += 1
                    self.assertEqual(entry["missing_for_recorded"], [])
                else:
                    unrecorded_total += 1
                    self.assertFalse(entry["recorded"])
                    self.assertTrue(entry["missing_for_recorded"])
        self.assertEqual(recorded_total, 2)
        self.assertEqual(unrecorded_total, 151)
        self.assertEqual(audit_payload()["summary"]["newly_recorded"], 0)

    def test_corpus_less_kinds_report_missing_registered_corpus(self) -> None:
        artifacts = audit_payload()["artifacts"]
        corpus_less = [a for a in artifacts if a["corpus_kind"] is None]
        self.assertEqual(len(corpus_less), 3)
        for artifact in corpus_less:
            for run in artifact["runs"]:
                derived = run["derived_corpus_identity"]
                self.assertEqual(derived["status"], "unavailable")
                self.assertEqual(
                    derived["reason"], "artifact kind has no registered corpus identity"
                )
                self.assertIn(
                    "registered_corpus_identity", run["missing_for_recorded"]
                )

    def test_registered_corpus_kinds_derive_or_explain_unavailable(self) -> None:
        artifacts = {
            artifact["corpus_kind"]: artifact
            for artifact in audit_payload()["artifacts"]
            if artifact["corpus_kind"] is not None
        }
        self.assertEqual(set(artifacts), {"hnsw", "gold_v1"})
        hnsw = artifacts["hnsw"]
        self.assertEqual(
            sum(
                1
                for run in hnsw["runs"]
                if run["derived_corpus_identity"]["status"] == "derived"
            ),
            28,
        )
        unavailable = [
            run
            for run in hnsw["runs"]
            if run["derived_corpus_identity"]["status"] == "unavailable"
        ]
        self.assertEqual(len(unavailable), 1)
        self.assertIn(
            "benchmarks/memory/synth.py",
            unavailable[0]["derived_corpus_identity"]["reason"],
        )
        for run in artifacts["gold_v1"]["runs"]:
            derived = run["derived_corpus_identity"]
            self.assertEqual(derived["status"], "derived")
            self.assertEqual(
                derived["corpus_manifest"],
                f"gold_set_v1.json={derived['corpus_hash']}",
            )

    def test_no_fabricated_runner_or_other_provenance_fields(self) -> None:
        for artifact in audit_payload()["artifacts"]:
            for run in artifact["runs"]:
                self.assertEqual(set(run), RUN_KEYS)
                if run["recorded"]:
                    continue
                for field in (
                    "runner_cpu_model",
                    "runner_cpu_count",
                    "runner_ram_mib",
                    "dirty",
                ):
                    self.assertIn(field, run["missing_for_recorded"])
                if not run["run_url"]:
                    self.assertIn("run_url", run["missing_for_recorded"])
                derived = run["derived_corpus_identity"]
                self.assertEqual(
                    set(derived),
                    {"status", "corpus_hash", "corpus_manifest", "reason"},
                )
                self.assertNotIn("runner_cpu_model", derived)

    def test_committed_evidence_matches_current_tree(self) -> None:
        self.assertEqual(EVIDENCE.read_text(encoding="utf-8"), audit_text())


class DeterminismAndCliTests(unittest.TestCase):
    def test_repeated_builds_are_byte_identical(self) -> None:
        artifact = ROOT / "site" / "public" / "benchmarks" / (
            "extraction-quality-benchmark-data.json"
        )
        first = audit.render_audit(
            audit.build_audit([artifact], probe=audit.GitProbe(ROOT))
        )
        second = audit.render_audit(
            audit.build_audit([artifact], probe=audit.GitProbe(ROOT))
        )
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("\n"))
        parsed = json.loads(first)
        self.assertEqual(list(parsed), sorted(parsed))

    def test_check_mode_accepts_current_and_rejects_stale(self) -> None:
        payload = audit_payload()
        with mock.patch.object(audit, "build_audit", return_value=payload):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(audit.main(["--check"]), 0)
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "stale.json"
            stale.write_text("{}\n", encoding="utf-8")
            with mock.patch.object(audit, "build_audit", return_value=payload):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    self.assertEqual(
                        audit.main(["--check", "--output", str(stale)]), 1
                    )
                self.assertIn("stale", errors.getvalue())
            missing = Path(tmp) / "missing.json"
            with mock.patch.object(audit, "build_audit", return_value=payload):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    self.assertEqual(
                        audit.main(["--check", "--output", str(missing)]), 1
                    )


class FailureHandlingTests(unittest.TestCase):
    def test_oldest_run_without_run_url_lists_it_missing(self) -> None:
        runs = [
            run
            for artifact in audit_payload()["artifacts"]
            for run in artifact["runs"]
            if not run["run_url"]
        ]
        self.assertEqual(len(runs), 1)
        self.assertIn("run_url", runs[0]["missing_for_recorded"])

    def test_malformed_runs_field_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact = Path(tmp) / "hnsw-benchmark-data.json"
            artifact.write_text('{"runs": {}}\n', encoding="utf-8")
            with self.assertRaisesRegex(audit.AuditError, "runs must be a JSON array"):
                audit.build_audit([artifact], probe=audit.GitProbe(ROOT))

    def test_git_operational_failure_is_raised_and_not_cached(self) -> None:
        probe = audit.GitProbe(ROOT)
        sha = "e" * 40
        error = subprocess.TimeoutExpired(["git"], 1)
        with mock.patch("subprocess.run", side_effect=error):
            with self.assertRaises(audit.AuditError):
                probe.commit_info(sha)
        self.assertNotIn(sha, probe._commit_cache)

    def test_shallow_repository_is_rejected(self) -> None:
        probe = audit.GitProbe(ROOT)
        shallow = mock.Mock(returncode=0, stdout="true\n")
        with mock.patch.object(probe, "_run", return_value=shallow):
            with self.assertRaisesRegex(audit.AuditError, "shallow"):
                probe.require_full_history()

    def test_missing_git_executable_fails_closed(self) -> None:
        with mock.patch.object(audit.shutil, "which", return_value=None):
            with self.assertRaisesRegex(audit.AuditError, "git executable"):
                audit.GitProbe(ROOT)

    def test_corrupt_commit_object_raises_instead_of_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            (root / "f").write_text("x\n", encoding="utf-8")
            sha = _commit_all(root, "corrupt commit")
            obj = root / ".git" / "objects" / sha[:2] / sha[2:]
            obj.chmod(0o644)
            obj.write_bytes(b"corrupt")
            probe = audit.GitProbe(root)
            with self.assertRaises(audit.AuditError):
                probe.commit_info(sha)
            self.assertNotIn(sha, probe._commit_cache)

    def test_corrupt_blob_object_raises_instead_of_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            (root / "blob.txt").write_text("payload\n", encoding="utf-8")
            sha = _commit_all(root, "corrupt blob")
            blob = _git(root, "rev-parse", f"{sha}:blob.txt")
            obj = root / ".git" / "objects" / blob[:2] / blob[2:]
            obj.chmod(0o644)
            obj.write_bytes(b"corrupt")
            probe = audit.GitProbe(root)
            with self.assertRaises(audit.AuditError):
                probe.show_file(sha, "blob.txt")


class DerivationTests(unittest.TestCase):
    def test_existing_and_missing_commit_derivation(self) -> None:
        probe = audit.GitProbe(ROOT)
        head = _git(ROOT, "rev-parse", "HEAD")
        present, timestamp = probe.commit_info(head)
        self.assertTrue(present)
        self.assertIsNotNone(timestamp)
        raw_ct = _git(ROOT, "show", "-s", "--format=%ct", head)
        self.assertEqual(
            timestamp,
            audit.datetime.fromtimestamp(int(raw_ct), tz=audit.UTC).isoformat(),
        )
        missing_sha = "f" * 40
        while probe.commit_info(missing_sha)[0]:
            missing_sha = hashlib.sha256(missing_sha.encode()).hexdigest()
        self.assertEqual(probe.commit_info(missing_sha), (False, None))
        self.assertEqual(probe.commit_info("not-a-sha"), (False, None))
        missing_runs = [
            run
            for artifact in audit_payload()["artifacts"]
            for run in artifact["runs"]
            if not run["git_commit_present"]
        ]
        self.assertEqual(len(missing_runs), 1)
        self.assertIsNone(missing_runs[0]["git_commit_timestamp"])

    def test_ranking_v1_derivation_matches_provenance_at_head(self) -> None:
        head = _git(ROOT, "rev-parse", "HEAD")
        derived = audit.derive_corpus_identity(
            "gold_v1", head, audit.GitProbe(ROOT)
        )
        expected_hash, expected_manifest = audit.checker.provenance.corpus_identity(
            "gold_v1"
        )
        self.assertEqual(derived["status"], "derived")
        self.assertEqual(derived["corpus_hash"], expected_hash)
        self.assertEqual(derived["corpus_manifest"], expected_manifest)

    def test_hnsw_derivation_from_historical_git_objects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo(root)
            (root / "README.md").write_text("fixture\n", encoding="utf-8")
            first = _commit_all(root, "empty tree without corpus files")

            memory = root / "benchmarks" / "memory"
            memory.mkdir(parents=True)
            (memory / "synth.py").write_text("DIM = 7\n", encoding="utf-8")
            (memory / "corpus.py").write_text("# corpus v1\n", encoding="utf-8")
            incomplete = _commit_all(root, "missing ACTIVE_DIMS")

            synth_bytes = b"DIM = 1024\nACTIVE_DIMS = 64\n"
            corpus_bytes = b"# corpus v2\n"
            (memory / "synth.py").write_bytes(synth_bytes)
            (memory / "corpus.py").write_bytes(corpus_bytes)
            complete = _commit_all(root, "complete corpus")

            probe = audit.GitProbe(root)
            missing = audit.derive_corpus_identity("hnsw", first, probe)
            self.assertEqual(missing["status"], "unavailable")
            self.assertIn("benchmarks/memory/synth.py", missing["reason"])

            bad_constant = audit.derive_corpus_identity("hnsw", incomplete, probe)
            self.assertEqual(bad_constant["status"], "unavailable")
            self.assertIn("ACTIVE_DIMS", bad_constant["reason"])

            derived = audit.derive_corpus_identity("hnsw", complete, probe)
            synth_sha = hashlib.sha256(synth_bytes).hexdigest()
            corpus_sha = hashlib.sha256(corpus_bytes).hexdigest()
            params = "dim=1024,active=64"
            expected_manifest = (
                f"pgvector|synth.py={synth_sha}|corpus.py={corpus_sha}|{params}"
            )
            expected_hash = hashlib.sha256(
                f"pgvector|{synth_sha}|{corpus_sha}|{params}".encode("ascii")
            ).hexdigest()
            self.assertEqual(derived["status"], "derived")
            self.assertEqual(derived["reason"], None)
            self.assertEqual(derived["corpus_manifest"], expected_manifest)
            self.assertEqual(derived["corpus_hash"], expected_hash)

            unknown_sha = "a" * 40
            while probe.commit_info(unknown_sha)[0]:
                unknown_sha = hashlib.sha256(unknown_sha.encode()).hexdigest()
            absent = audit.derive_corpus_identity("hnsw", unknown_sha, probe)
            self.assertEqual(absent["status"], "unavailable")
            self.assertIn("not present in the repository", absent["reason"])

    def test_corpus_less_kind_never_invents_identity(self) -> None:
        derived = audit.derive_corpus_identity(
            None, "0" * 40, audit.GitProbe(ROOT)
        )
        self.assertEqual(derived["status"], "unavailable")
        self.assertEqual(derived["corpus_hash"], None)
        self.assertEqual(derived["corpus_manifest"], None)
        self.assertEqual(
            derived["reason"], "artifact kind has no registered corpus identity"
        )


if __name__ == "__main__":
    unittest.main()
