#!/usr/bin/env python3
"""Offline, read-only provenance derivation audit for the published benchmark artifacts.

The published artifacts predate the provenance contract in ``benchmarks/memory/provenance.py``:
most runs have no ``provenance`` block at all. This audit does not fabricate one. For every run
it records, deterministically:

* what the repository can derive from the run's commit (``git cat-file``/``git show``):
  whether the commit exists, its author timestamp, and -- for artifact kinds registered with a
  corpus -- the exact corpus identity (``corpus_hash`` and ``corpus_manifest``) the provenance
  contract would compute from the files at that commit;
* what is still missing for the run to become a recorded run (runner identity, clean-tree state,
  working-tree corpus status, or a registered corpus identity for corpus-less artifact kinds).

Nothing is written to the artifacts, no historic run is promoted to ``recorded``, and
``newly_recorded`` is always 0. The output is deterministic JSON: no generated timestamp, sorted
keys, fixed indentation, so re-running the script on an unchanged tree is byte-identical.

Run:

    python3 benchmarks/scripts/audit_benchmark_provenance.py
    python3 benchmarks/scripts/audit_benchmark_provenance.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any, Final

_SCRIPTS: Final = Path(__file__).resolve().parent
_BENCH: Final = _SCRIPTS.parent
_ROOT: Final = _BENCH.parent

FORMAT: Final = "benchmark-provenance-audit.v1"
SCRIPT_REL: Final = "benchmarks/scripts/audit_benchmark_provenance.py"
CHECKER_REL: Final = "benchmarks/scripts/check_reproducibility.py"
DEFAULT_OUTPUT: Final = (
    _ROOT / "engineering" / "evidence" / "benchmark-provenance-audit.v1.json"
)

HNSW_SYNTH_REL: Final = "benchmarks/memory/synth.py"
HNSW_CORPUS_REL: Final = "benchmarks/memory/corpus.py"
GOLD_FILES: Final[dict[str, str]] = {
    "gold_v1": "benchmarks/memory/ranking_quality/gold_set_v1.json",
    "gold": "benchmarks/memory/ranking_quality/gold_set_v2.json",
}
# A top-level literal integer assignment in synth.py. provenance imports synth.py and reads
# int(module.DIM) / int(module.ACTIVE_DIMS); only literal constants are matched here, and a
# non-literal or absent constant is reported as unavailable rather than guessed.
_SYNTH_CONST_RE: Final = re.compile(
    r"^(DIM|ACTIVE_DIMS)\s*=\s*(\d+)[ \t]*(?:#.*)?$", re.MULTILINE
)
_GIT_TIMEOUT_S: Final = 10.0
_RUNNER_FIELDS: Final = (
    "runner_cpu_model",
    "runner_cpu_count",
    "runner_ram_mib",
)
# Run-time state that cannot be reconstructed from repository history.
_UNDERIVABLE_FIELDS: Final = ("dirty", "corpus_status")
_CORPUS_FIELDS: Final = ("corpus_hash", "corpus_manifest")
_NO_CORPUS_REASON: Final = "artifact kind has no registered corpus identity"


class AuditError(RuntimeError):
    """The audit could not complete truthfully (git failure, shallow clone, bad input)."""


def _load_checker() -> ModuleType:
    """Load check_reproducibility.py by path, reusing its map and constants read-only.

    Loaded under a private module name without registering it in ``sys.modules`` so this audit
    neither mutates global state nor duplicates the artifact-kind registry.
    """
    source = _ROOT / CHECKER_REL
    spec = importlib.util.spec_from_file_location(
        "_ibex_bench_check_reproducibility_audit", source
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load reproducibility checker: {source}")
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves its module through sys.modules while the class body is built, so the
    # module is registered only for the duration of exec_module and removed afterwards.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


checker = _load_checker()


class GitProbe:
    """Cached read-only git queries against one repository."""

    def __init__(self, root: Path = _ROOT) -> None:
        self.root = Path(root)
        git = shutil.which("git")
        if git is None:
            raise AuditError(
                "git executable not found on PATH; install git and run with full history"
            )
        self._git = git
        self._commit_cache: dict[str, tuple[bool, str | None]] = {}
        self._corpus_cache: dict[tuple[str, str], dict[str, Any]] = {}

    def _run(
        self, args: Sequence[str], *, text: bool
    ) -> subprocess.CompletedProcess[Any]:
        try:
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit -- fixed argv, resolved git path, no shell, no user input
            return subprocess.run(  # nosec B603 B607 - fixed argv, no shell, repo-controlled args
                [self._git, *args],
                cwd=self.root,
                capture_output=True,
                text=text,
                timeout=_GIT_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise AuditError(f"git command failed: {exc}") from exc

    def require_full_history(self) -> None:
        """Fail closed on a shallow clone, where historical objects are absent."""
        result = self._run(["rev-parse", "--is-shallow-repository"], text=True)
        if result.returncode != 0:
            raise AuditError(
                f"cannot determine whether the repository is shallow (git exited {result.returncode})"
            )
        if result.stdout.strip() == "true":
            raise AuditError(
                "repository is shallow; fetch full history before running the audit"
            )

    def _object_exists(self, spec: str) -> bool:
        """True if ``spec`` names an object; False only on git's missing-object exit 1.

        Exit 128 (or any other failure) is an operational/corruption error, never absence.
        """
        result = self._run(["cat-file", "-e", spec], text=True)
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
        raise AuditError(
            f"git cat-file -e failed for {spec} (exit {result.returncode}): "
            f"{result.stderr.strip() or 'no detail'}"
        )

    def _commit_presence(self, sha: str) -> tuple[bool, str | None]:
        if not self._object_exists(sha):
            return False, None
        kind = self._run(["cat-file", "-t", sha], text=True)
        if kind.returncode != 0:
            raise AuditError(
                f"git cat-file -t failed for {sha} (exit {kind.returncode}): "
                f"{kind.stderr.strip() or 'no detail'}"
            )
        if kind.stdout.strip() != "commit":
            return False, None
        stamp = self._run(["show", "-s", "--format=%ct", sha], text=True)
        if stamp.returncode != 0 or not stamp.stdout.strip().isdigit():
            raise AuditError(
                f"git show failed for commit {sha} (exit {stamp.returncode}): "
                f"{stamp.stderr.strip() or 'no timestamp'}"
            )
        iso = datetime.fromtimestamp(int(stamp.stdout.strip()), tz=UTC).isoformat()
        return True, iso

    def commit_info(self, sha: str) -> tuple[bool, str | None]:
        """Return ``(present, iso_utc_timestamp)`` for ``sha`` as a commit."""
        if not isinstance(sha, str) or not checker.SHA_RE.fullmatch(sha):
            return False, None
        if sha in self._commit_cache:
            return self._commit_cache[sha]
        result = self._commit_presence(sha)
        self._commit_cache[sha] = result
        return result

    def _path_at_commit(self, sha: str, relpath: str) -> bool:
        """True if ``relpath`` exists in commit ``sha``'s tree; tree corruption raises."""
        result = self._run(["ls-tree", "-z", sha, "--", relpath], text=False)
        if result.returncode != 0:
            raise AuditError(
                f"git ls-tree failed for commit {sha} (exit {result.returncode}): "
                f"{result.stderr.decode('utf-8', errors='replace').strip() or 'no detail'}"
            )
        return bool(result.stdout.strip())

    def show_file(self, sha: str, relpath: str) -> tuple[bytes | None, str | None]:
        """Return the exact bytes of ``relpath`` at commit ``sha``, or ``(None, reason)``."""
        if not self._path_at_commit(sha, relpath):
            return None, f"{relpath} is not present at commit {sha}"
        result = self._run(["show", f"{sha}:{relpath}"], text=False)
        if result.returncode != 0:
            raise AuditError(
                f"git show failed for {relpath} at commit {sha} (exit {result.returncode}): "
                f"{result.stderr.decode('utf-8', errors='replace').strip() or 'no detail'}"
            )
        return result.stdout, None

    def corpus_cache(self, kind: str, sha: str) -> dict[str, Any] | None:
        return self._corpus_cache.get((kind, sha))

    def cache_corpus(self, kind: str, sha: str, value: dict[str, Any]) -> None:
        self._corpus_cache[(kind, sha)] = value


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "corpus_hash": None,
        "corpus_manifest": None,
        "reason": reason,
    }


def _derived(corpus_hash: str, corpus_manifest: str) -> dict[str, Any]:
    return {
        "status": "derived",
        "corpus_hash": corpus_hash,
        "corpus_manifest": corpus_manifest,
        "reason": None,
    }


def _parse_synth_constants(source: bytes) -> dict[str, int]:
    """Parse top-level literal integer DIM/ACTIVE_DIMS assignments from synth.py bytes."""
    text = source.decode("utf-8", errors="replace")
    values: dict[str, int] = {}
    for name, raw in _SYNTH_CONST_RE.findall(text):
        values[name] = int(raw)
    return values


def _derive_hnsw(sha: str, probe: GitProbe) -> dict[str, Any]:
    synth_bytes, reason = probe.show_file(sha, HNSW_SYNTH_REL)
    if synth_bytes is None:
        return _unavailable(reason or f"{HNSW_SYNTH_REL} is not present at commit {sha}")
    corpus_bytes, reason = probe.show_file(sha, HNSW_CORPUS_REL)
    if corpus_bytes is None:
        return _unavailable(reason or f"{HNSW_CORPUS_REL} is not present at commit {sha}")
    constants = _parse_synth_constants(synth_bytes)
    missing = [name for name in ("DIM", "ACTIVE_DIMS") if name not in constants]
    if missing:
        return _unavailable(
            f"{HNSW_SYNTH_REL} at commit {sha} has no literal integer constant(s):"
            f" {', '.join(missing)}"
        )
    synth_sha = hashlib.sha256(synth_bytes).hexdigest()
    corpus_sha = hashlib.sha256(corpus_bytes).hexdigest()
    params = f"dim={constants['DIM']},active={constants['ACTIVE_DIMS']}"
    manifest = (
        f"pgvector|synth.py={synth_sha}|corpus.py={corpus_sha}|{params}"
    )
    digest = hashlib.sha256(
        f"pgvector|{synth_sha}|{corpus_sha}|{params}".encode("ascii")
    ).hexdigest()
    return _derived(digest, manifest)


def _derive_gold(kind: str, sha: str, probe: GitProbe) -> dict[str, Any]:
    relpath = GOLD_FILES.get(kind)
    if relpath is None:
        return _unavailable(f"unknown corpus kind {kind!r}")
    data, reason = probe.show_file(sha, relpath)
    if data is None:
        return _unavailable(reason or f"{relpath} is not present at commit {sha}")
    digest = hashlib.sha256(data).hexdigest()
    return _derived(digest, f"{Path(relpath).name}={digest}")


def _derive_at_commit(
    corpus_kind: str, sha: str, probe: GitProbe
) -> dict[str, Any]:
    """Derive the identity for a known corpus kind at a commit that exists."""
    present, _timestamp = probe.commit_info(sha)
    if not present:
        return _unavailable(f"commit {sha} is not present in the repository")
    if corpus_kind == "hnsw":
        return _derive_hnsw(sha, probe)
    if corpus_kind in GOLD_FILES:
        return _derive_gold(corpus_kind, sha, probe)
    return _unavailable(f"unknown corpus kind {corpus_kind!r}")


def derive_corpus_identity(
    corpus_kind: str | None, sha: str, probe: GitProbe
) -> dict[str, Any]:
    """Derive a run's corpus identity from the files at ``sha``, or say why it cannot."""
    if corpus_kind is None:
        return _unavailable(_NO_CORPUS_REASON)
    if not isinstance(sha, str) or not checker.SHA_RE.fullmatch(sha):
        return _unavailable(f"sha {sha!r} is not 40 lowercase hex characters")
    cached = probe.corpus_cache(corpus_kind, sha)
    if cached is not None:
        return dict(cached)
    value = _derive_at_commit(corpus_kind, sha, probe)
    probe.cache_corpus(corpus_kind, sha, value)
    return dict(value)


def _recorded(run: Any) -> bool:
    if not isinstance(run, dict):
        return False
    prov = run.get("provenance")
    return isinstance(prov, dict) and prov.get("status") == "recorded"


def _string_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _corpus_missing(corpus_kind: str | None, derived: dict[str, Any]) -> list[str]:
    if corpus_kind is None:
        return ["registered_corpus_identity"]
    if derived["status"] == "derived":
        return []
    missing = [*_CORPUS_FIELDS]
    if corpus_kind in GOLD_FILES:
        missing.append("gold_set_hash")
    return missing


def _missing_for_recorded(
    corpus_kind: str | None, recorded: bool, derived: dict[str, Any], run_url: str | None
) -> list[str]:
    """Required provenance fields not derivable from the repository for this run."""
    missing = [] if recorded else [*_RUNNER_FIELDS, *_UNDERIVABLE_FIELDS]
    if not run_url:
        missing = [*missing, "run_url"]
    if recorded:
        return missing
    return [*missing, *_corpus_missing(corpus_kind, derived)]


def _run_entry(
    index: int,
    run: Any,
    corpus_kind: str | None,
    probe: GitProbe,
) -> dict[str, Any]:
    sha = _string_or_none(run.get("sha")) if isinstance(run, dict) else None
    short_sha = _string_or_none(run.get("short_sha")) if isinstance(run, dict) else None
    recorded = _recorded(run)
    run_url = _string_or_none(run.get("run_url")) if isinstance(run, dict) else None
    timestamp = None
    if isinstance(run, dict):
        timestamp = _string_or_none(run.get("run_timestamp"))
        if timestamp is None:
            timestamp = _string_or_none(run.get("timestamp"))
    present, commit_timestamp = probe.commit_info(sha) if sha is not None else (False, None)
    derived = derive_corpus_identity(corpus_kind, sha or "", probe)
    return {
        "index": index,
        "sha": sha,
        "short_sha": short_sha,
        "recorded": recorded,
        "run_url": run_url,
        "run_timestamp": timestamp,
        "git_commit_present": present,
        "git_commit_timestamp": commit_timestamp if present else None,
        "derived_corpus_identity": derived,
        "missing_for_recorded": _missing_for_recorded(
            corpus_kind, recorded, derived, run_url
        ),
    }


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _read_artifact(path: Path) -> tuple[bytes, list[Any]]:
    try:
        data = path.read_bytes()
        payload = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise AuditError(f"{path}: cannot read artifact JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise AuditError(f"{path}: artifact root must be a JSON object")
    runs_raw = payload.get("runs")
    if not isinstance(runs_raw, list):
        raise AuditError(f"{path}: artifact runs must be a JSON array")
    return data, runs_raw


def _artifact_entry(path: Path, probe: GitProbe, root: Path) -> dict[str, Any]:
    kind = checker.ARTIFACT_KINDS.get(path.name)
    if kind is None:
        raise ValueError(f"unknown artifact kind for {path}")
    data, runs_raw = _read_artifact(path)
    corpus_kind = kind.corpus
    runs = [
        _run_entry(index, run, corpus_kind, probe)
        for index, run in enumerate(runs_raw)
    ]
    recorded_count = sum(1 for run in runs if run["recorded"])
    return {
        "path": _relative(path, root),
        "sha256": hashlib.sha256(data).hexdigest(),
        "run_count": len(runs),
        "recorded_count": recorded_count,
        "unrecorded_count": len(runs) - recorded_count,
        "corpus_kind": corpus_kind,
        "runs": runs,
    }


def _summary(artifacts: list[dict[str, Any]]) -> dict[str, int]:
    runs = [run for artifact in artifacts for run in artifact["runs"]]
    run_count = len(runs)
    recorded_count = sum(1 for run in runs if run["recorded"])
    derivable_commit_count = sum(1 for run in runs if run["git_commit_present"])
    corpus_registered = sum(
        1
        for artifact in artifacts
        if artifact["corpus_kind"] is not None
        for _run in artifact["runs"]
    )
    derivable_corpus = sum(
        1
        for run in runs
        if run["derived_corpus_identity"]["status"] == "derived"
    )
    return {
        "artifact_count": len(artifacts),
        "run_count": run_count,
        "recorded_count": recorded_count,
        "unrecorded_count": run_count - recorded_count,
        # This audit is a read-only derivation record: it never changes a run's status.
        "newly_recorded": 0,
        "derivable_commit_count": derivable_commit_count,
        "missing_commit_count": run_count - derivable_commit_count,
        "corpus_registered_run_count": corpus_registered,
        "corpus_less_run_count": run_count - corpus_registered,
        "derivable_corpus_identity_count": derivable_corpus,
        "unavailable_corpus_identity_count": corpus_registered - derivable_corpus,
    }


def build_audit(
    paths: Sequence[Path] | None = None,
    *,
    probe: GitProbe | None = None,
    root: Path = _ROOT,
) -> dict[str, Any]:
    """Build the deterministic audit payload for the published artifacts."""
    selected = list(paths) if paths is not None else checker.default_paths()
    git = probe if probe is not None else GitProbe(root)
    git.require_full_history()
    artifacts = [
        _artifact_entry(path, git, root)
        for path in sorted(selected, key=lambda p: _relative(p, root))
    ]
    return {
        "format": FORMAT,
        "source_of_truth": SCRIPT_REL,
        "checker": CHECKER_REL,
        "summary": _summary(artifacts),
        "artifacts": artifacts,
    }


def render_audit(payload: dict[str, Any]) -> str:
    """Canonical JSON text: sorted keys, fixed indent, trailing newline, no timestamp."""
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Derive and record what benchmark provenance the repository can prove offline."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=(
            "path of the evidence JSON to write or check "
            f"(default: {_relative(DEFAULT_OUTPUT, _ROOT)})"
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the generated audit with the existing evidence file and fail if stale",
    )
    return parser.parse_args(argv)


def _display(path: Path) -> str:
    return _relative(path, _ROOT)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        payload = build_audit()
        rendered = render_audit(payload)
    except (AuditError, OSError, ValueError) as exc:
        print(f"audit_benchmark_provenance: {exc}", file=sys.stderr)
        return 1
    destination: Path = args.output
    if args.check:
        try:
            existing = destination.read_bytes()
        except OSError as exc:
            print(
                f"audit_benchmark_provenance: cannot read {_display(destination)}:"
                f" {exc.strerror or exc}",
                file=sys.stderr,
            )
            return 1
        if existing != rendered.encode("utf-8"):
            print(
                f"audit_benchmark_provenance: {_display(destination)} is stale;"
                " regenerate with: python3 benchmarks/scripts/audit_benchmark_provenance.py",
                file=sys.stderr,
            )
            return 1
        print(f"audit_benchmark_provenance: {_display(destination)} is up to date")
        return 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(rendered.encode("utf-8"))
    summary = payload["summary"]
    print(
        "audit_benchmark_provenance:"
        f" {summary['artifact_count']} artifact(s), {summary['run_count']} run(s),"
        f" {summary['recorded_count']} recorded, {summary['unrecorded_count']} unrecorded"
        f" (newly recorded: {summary['newly_recorded']}),"
        f" {summary['derivable_commit_count']} commit(s) present,"
        f" {summary['derivable_corpus_identity_count']} corpus identity(ies) derivable"
        f" -> {_display(destination)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
