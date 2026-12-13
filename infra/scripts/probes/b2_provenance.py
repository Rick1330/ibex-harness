"""Source provenance for a probe run, read from real Git.

The probe records which commit it ran from and whether the probe's own source
paths carried uncommitted work. It shells out to fixed, read-only ``git``
commands and nothing else; it has no verb that changes the repository. A clean
result is claimed only when HEAD is readable and all of staged, unstaged and
untracked-probe-path changes are empty. Any Git error yields ``unknown``, never a
clean claim.
"""

from __future__ import annotations

import hashlib
import subprocess  # nosec B404 - fixed argv (git rev-parse/diff/ls-files), no shell, no user input
from pathlib import Path
from typing import Any, Callable

import b2_constants as const

GIT_TIMEOUT_SECONDS = 10.0
MAX_GIT_OUTPUT_BYTES = 1 << 20


class _GitError(Exception):
    """A read-only Git query did not complete."""


def _run_git(
    root: Path,
    args: list[str],
    *,
    git_binary: str,
    runner: Callable[..., Any],
) -> str:
    argv = [git_binary, "-C", str(root), *args]
    try:
        completed = runner(
            argv,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise _GitError(type(exc).__name__) from exc
    if completed.returncode != 0:
        raise _GitError(f"exit {completed.returncode}")
    output = completed.stdout or ""
    if len(output.encode("utf-8")) > MAX_GIT_OUTPUT_BYTES:
        raise _GitError("output exceeded the size cap")
    return output


def _split_paths(output: str) -> list[str]:
    return sorted(part for part in output.split("\0") if part)


def _path_set_digest(groups: dict[str, list[str]]) -> str:
    """Digest the changed path set, not the file contents.

    Two trees with the same changed paths but different bytes share this digest,
    so it is labelled a path-set digest wherever it is recorded. Hashing contents
    would claim a content fingerprint this function does not compute.
    """
    digest = hashlib.sha256()
    for label in ("staged", "unstaged", "untracked"):
        digest.update(label.encode("utf-8"))
        for path in groups[label]:
            digest.update(b"\0")
            digest.update(path.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def source_identity(
    repo_root: Path = const.REPO_ROOT,
    *,
    git_binary: str = "git",
    runner: Callable[..., Any] = subprocess.run,
    probe_paths: tuple[str, ...] = const.PROVENANCE_PATHS,
) -> dict[str, Any]:
    """Return commit, dirty flag and a digest of the changed path set."""
    try:
        commit = _run_git(repo_root, ["rev-parse", "HEAD"], git_binary=git_binary, runner=runner).strip()
    except _GitError as exc:
        return {
            "commit": None,
            "dirty": None,
            "dirty_path_digest": None,
            "dirty_basis": f"unknown: {exc}",
        }
    if not commit:
        return {
            "commit": None,
            "dirty": None,
            "dirty_path_digest": None,
            "dirty_basis": "unknown: HEAD is empty",
        }
    try:
        groups = {
            "staged": _split_paths(
                _run_git(repo_root, ["diff", "--cached", "--name-only", "-z"], git_binary=git_binary, runner=runner)
            ),
            "unstaged": _split_paths(
                _run_git(repo_root, ["diff", "--name-only", "-z"], git_binary=git_binary, runner=runner)
            ),
            "untracked": _split_paths(
                _run_git(
                    repo_root,
                    ["ls-files", "--others", "--exclude-standard", "-z", "--", *probe_paths],
                    git_binary=git_binary,
                    runner=runner,
                )
            ),
        }
    except _GitError as exc:
        return {
            "commit": commit,
            "dirty": None,
            "dirty_path_digest": None,
            "dirty_basis": f"unknown: {exc}",
        }
    if not any(groups.values()):
        return {
            "commit": commit,
            "dirty": False,
            "dirty_path_digest": None,
            "dirty_basis": "git_worktree_clean",
        }
    return {
        "commit": commit,
        "dirty": True,
        "dirty_path_digest": _path_set_digest(groups),
        "dirty_basis": "git_worktree_dirty",
    }
