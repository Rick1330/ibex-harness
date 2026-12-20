#!/usr/bin/env python3
"""Verify that engineering/spdx-license-map.toml covers every tracked file.

Two failure modes matter. A tracked file that matches no rule is material whose licence the
repository cannot state. A rule that matches nothing is a stale claim that will silently stop
protecting anything after a rename. Both fail this check.

Ordered, first match wins. Globs are shell-style and matched against the repository-relative
path.
"""

from __future__ import annotations

import fnmatch
import shutil

# subprocess is used once below with a fixed argv, an absolute executable and no shell.
import subprocess  # nosec B404
import sys
from pathlib import Path

import tomllib

MAP_RELATIVE = Path("engineering") / "spdx-license-map.toml"

# Paths that are not distributed and therefore carry no licence claim of their own.
EXCLUDED_PREFIXES = ("test-results/", "node_modules/")
EXCLUDED_SUFFIXES = (".pyc",)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def is_excluded(path: str) -> bool:
    if path.startswith(EXCLUDED_PREFIXES):
        return True
    if path.endswith(EXCLUDED_SUFFIXES):
        return True
    return "/node_modules/" in path or path.endswith("/node_modules")


def tracked_files(root: Path) -> list[str]:
    # The executable is resolved to an absolute path so the call cannot pick up a different
    # `git` from PATH, and the argument vector is fixed: no shell, no interpolation, no input
    # from the filesystem being checked.
    git = shutil.which("git")
    if git is None:
        raise SystemExit("git not found; cannot enumerate tracked files")
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit -- fixed argv, resolved executable, no shell
    out = subprocess.run(  # nosec B603
        [git, "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return [p.decode() for p in out.split(b"\0") if p and not is_excluded(p.decode())]


def load_rules(map_path: Path) -> list[dict[str, str]]:
    data = tomllib.loads(map_path.read_text(encoding="utf-8"))
    rules = data.get("rule") or []
    if not rules:
        raise SystemExit(f"{map_path}: no [[rule]] entries")
    for index, rule in enumerate(rules):
        for key in ("glob", "license"):
            if not rule.get(key):
                raise SystemExit(f"{map_path}: rule {index} is missing '{key}'")
    return rules


def rule_matches(rule: dict[str, str], path: str) -> bool:
    """A rule matches by glob, and a `root_only` rule only against paths with no separator.

    `fnmatch` lets `*` cross `/`, so a glob alone cannot express "repository root files";
    without this, a catch-all-shaped rule would match every unclassified path and the
    uncovered-file failure could never fire.
    """
    if rule.get("root_only") and "/" in path:
        return False
    return fnmatch.fnmatchcase(path, rule["glob"])


def classify(paths: list[str], rules: list[dict[str, str]]) -> tuple[list[int], list[str]]:
    """Return per-rule match counts and the paths no rule matched."""
    hits = [0] * len(rules)
    unmatched: list[str] = []
    for path in paths:
        for index, rule in enumerate(rules):
            if rule_matches(rule, path):
                hits[index] += 1
                break
        else:
            unmatched.append(path)
    return hits, unmatched


def dead_globs(rules: list[dict[str, str]], hits: list[int]) -> list[str]:
    return [rule["glob"] for rule, count in zip(rules, hits, strict=True) if count == 0]


def _print_unmatched(unmatched: list[str], limit: int) -> None:
    print(f"{len(unmatched)} tracked file(s) match no licence rule:", file=sys.stderr)
    for path in unmatched[:limit]:
        print(f"  {path}", file=sys.stderr)
    remaining = len(unmatched) - limit
    if remaining > 0:
        print(f"  ... and {remaining} more", file=sys.stderr)


def _print_dead(dead: list[str]) -> None:
    print("licence rule(s) match no tracked file:", file=sys.stderr)
    for glob in dead:
        print(f"  {glob}", file=sys.stderr)


def report(unmatched: list[str], dead: list[str], limit: int = 40) -> None:
    if unmatched:
        _print_unmatched(unmatched, limit)
    if dead:
        _print_dead(dead)


def summarise(rules: list[dict[str, str]], hits: list[int]) -> None:
    print("licence map: every tracked file is covered and every rule matches")
    for rule, count in zip(rules, hits, strict=True):
        print(f"  {rule['license']:<14} {rule['glob']:<42} {count} file(s)")


def main(root: Path | None = None) -> int:
    root = root or repo_root()
    rules = load_rules(root / MAP_RELATIVE)
    hits, unmatched = classify(tracked_files(root), rules)
    dead = dead_globs(rules, hits)

    if unmatched or dead:
        report(unmatched, dead)
        return 1

    summarise(rules, hits)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
