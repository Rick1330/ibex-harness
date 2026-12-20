#!/usr/bin/env python3
"""Fail when the contributor Go pin differs from the version go.mod selects.

`make check-tools` compares the installed Go with ``GO_VERSION`` in
``infra/tool-versions.conf``, while CI and the go command take Go from the root
``go.mod``. This guard compares the two. It reads only those two files, is
stdlib-only and offline.

* ``go.mod``: the ``toolchain`` line when there is one, else the ``go`` line. A
  form that Go and setup-go would resolve to different versions is a failure:
  ``go 1.N`` alone, a ``toolchain`` older than the ``go`` line, a custom
  toolchain name, or spacing that setup-go does not match. So is a pre-release,
  because ``check-tools`` reads only the digits and dots of the installed version.
* ``infra/tool-versions.conf``: ``dev-tool.sh`` sources this file, so every line
  must be blank, a comment or one plain ``KEY=value``, with no key repeated.
  Shell that this guard would have to interpret is a failure.

Exit 1 on drift or an unreadable version, 2 when the root cannot be read, 0
otherwise.

Usage:
    python3 infra/scripts/check-go-toolchain-pin.py
    python3 infra/scripts/check-go-toolchain-pin.py --root /tmp/fixture
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GO_MOD = "go.mod"
CONF = "infra/tool-versions.conf"
KEY = "GO_VERSION"

NUMBER = r"(?:0|[1-9][0-9]*)"
COMMENT = r"[ \t]*(?://.*)?"
DIRECTIVES = {
    "go": re.compile(rf"go (1\.{NUMBER}(?:\.{NUMBER})?){COMMENT}"),
    "toolchain": re.compile(rf"toolchain go(1\.{NUMBER}\.{NUMBER}){COMMENT}"),
}
ASSIGNMENT = re.compile(r"([A-Z][A-Z0-9_]*)=([0-9A-Za-z._/:@+-]+)")


class UnreadablePin(Exception):
    """A version that cannot be read unambiguously; the message names the file."""


def _read_lines(root: Path, rel: str) -> list[tuple[str, str]]:
    """Return ``(location, line)`` pairs, split only where Go and bash split."""
    try:
        text = (root / rel).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise UnreadablePin(f"{rel}: cannot read the file: {error}") from error
    lines = [(f"{rel}:{n}", line) for n, line in enumerate(text.split("\n"), 1)]
    for where, line in lines:
        # Go, setup-go and bash disagree on a carriage return or Unicode space.
        if not line.replace("\t", "").isprintable():
            raise UnreadablePin(f"{where}: contains a non-printing character")
    return lines


def _directive(lines: list[tuple[str, str]], name: str) -> str | None:
    found = [(where, line) for where, line in lines if line.split()[:1] == [name]]
    if not found:
        return None
    where, line = found[-1]
    if len(found) > 1:
        raise UnreadablePin(f"{where}: more than one {name} line")
    match = DIRECTIVES[name].fullmatch(line)
    if match is None:
        raise UnreadablePin(f"{where}: cannot read one Go release from {line!r}")
    return match.group(1)


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def go_mod_version(root: Path) -> str:
    """Return the version Go and setup-go both select from the root go.mod."""
    lines = _read_lines(root, GO_MOD)
    go = _directive(lines, "go")
    toolchain = _directive(lines, "toolchain")
    if toolchain is None:
        if go is None or go.count(".") < 2:
            raise UnreadablePin(
                f"{GO_MOD}: needs a toolchain line or a go line with a patch release"
            )
        return go
    if go is not None and _numbers(toolchain) < _numbers(go):
        raise UnreadablePin(
            f"{GO_MOD}: toolchain go{toolchain} is older than the go line ({go})"
        )
    return toolchain


def conf_version(root: Path) -> str:
    """Return the GO_VERSION that dev-tool.sh gets by sourcing the manifest."""
    values: dict[str, str] = {}
    for where, line in _read_lines(root, CONF):
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        match = ASSIGNMENT.fullmatch(line)
        if match is None:
            raise UnreadablePin(f"{where}: not one plain KEY=value line: {line!r}")
        key, value = match.groups()
        if key in values:
            raise UnreadablePin(f"{where}: {key} is assigned twice")
        values[key] = value
    if KEY not in values:
        raise UnreadablePin(f"{CONF}: {KEY} is missing")
    return values[KEY]


def check_root(root: Path) -> list[str]:
    """Return the drift, or the first unreadable version, under ``root``."""
    try:
        wanted, pinned = go_mod_version(root), conf_version(root)
    except UnreadablePin as error:
        return [str(error)]
    if pinned == wanted:
        return []
    return [
        f"{CONF} pins {KEY}={pinned}, but {GO_MOD} selects Go {wanted}; "
        f"set {KEY}={wanted} in {CONF}"
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"go-toolchain-pin guard: root is not a directory: {root}", file=sys.stderr)
        return 2
    problems = check_root(root)
    if problems:
        for problem in problems:
            print(f"go-toolchain-pin drift: {problem}", file=sys.stderr)
        return 1
    print(f"go-toolchain-pin guard: {CONF} and {GO_MOD} agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
