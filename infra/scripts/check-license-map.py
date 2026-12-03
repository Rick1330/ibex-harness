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
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "engineering" / "spdx-license-map.toml"

# Paths that are not distributed and therefore carry no licence claim of their own.
EXCLUDED_PREFIXES = ("test-results/", "node_modules/")
EXCLUDED_SUFFIXES = (".pyc",)


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    files = [p.decode() for p in out.split(b"\0") if p]
    keep = []
    for path in files:
        if path.startswith(EXCLUDED_PREFIXES):
            continue
        if path.endswith(EXCLUDED_SUFFIXES):
            continue
        if "/node_modules/" in path or path.endswith("/node_modules"):
            continue
        keep.append(path)
    return keep


def load_rules() -> list[dict[str, str]]:
    data = tomllib.loads(MAP.read_text(encoding="utf-8"))
    rules = data.get("rule") or []
    if not rules:
        raise SystemExit(f"{MAP.relative_to(ROOT)}: no [[rule]] entries")
    for index, rule in enumerate(rules):
        for key in ("glob", "license"):
            if not rule.get(key):
                raise SystemExit(f"{MAP.relative_to(ROOT)}: rule {index} is missing '{key}'")
    return rules


def main() -> int:
    rules = load_rules()
    files = tracked_files()

    hits = [0] * len(rules)
    unmatched: list[str] = []
    for path in files:
        for index, rule in enumerate(rules):
            if fnmatch.fnmatchcase(path, rule["glob"]):
                hits[index] += 1
                break
        else:
            unmatched.append(path)

    dead = [rules[i]["glob"] for i, count in enumerate(hits) if count == 0]

    if unmatched:
        print(f"{len(unmatched)} tracked file(s) match no licence rule:", file=sys.stderr)
        for path in unmatched[:40]:
            print(f"  {path}", file=sys.stderr)
        if len(unmatched) > 40:
            print(f"  ... and {len(unmatched) - 40} more", file=sys.stderr)

    if dead:
        print("licence rule(s) match no tracked file:", file=sys.stderr)
        for glob in dead:
            print(f"  {glob}", file=sys.stderr)

    if unmatched or dead:
        return 1

    print("licence map: every tracked file is covered and every rule matches")
    for index, rule in enumerate(rules):
        print(f"  {rule['license']:<14} {rule['glob']:<42} {hits[index]} file(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
