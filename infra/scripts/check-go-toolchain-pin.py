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
from typing import TypeVar

T = TypeVar("T")
ROOT = Path(__file__).resolve().parents[2]
GO_MOD = "go.mod"
CONF = "infra/tool-versions.conf"
KEY = "GO_VERSION"

NUMBER = r"(?:0|[1-9][0-9]*)"
GO = "go "
TOOLCHAIN = "toolchain go"
VERSION = rf"1\.{NUMBER}(?:\.{NUMBER})?"
# go.mod: one plain go or toolchain line, or a line whose first word is neither.
DIRECTIVE = rf"(?P<key>{GO}|{TOOLCHAIN})(?P<value>{VERSION})[ \t]*(?://.*)?"
OTHER_LINE = r"(?![ \t]*(?:go|toolchain)(?:[ \t]|$)).*"
GO_MOD_LINE = re.compile(f"{DIRECTIVE}|{OTHER_LINE}")
# The manifest: one plain KEY=value, a comment or a blank line, and nothing else.
CONF_LINE = re.compile(
    r"(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>[0-9A-Za-z._/:@+-]+)"
    r"|[ \t]*(?:#.*)?"
)


class UnreadablePin(Exception):
    """A version that cannot be read unambiguously; the message names the file."""


def _require(value: T | None, problem: str) -> T:
    """Return ``value``, or raise ``problem`` when it is absent or false."""
    if not value:
        raise UnreadablePin(problem)
    return value


def _read_values(root: Path, rel: str, allowed: re.Pattern[str]) -> dict[str, str]:
    """Return each key's value; every line must be ``allowed`` and no key repeated."""
    try:
        text = (root / rel).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise UnreadablePin(f"{rel}: cannot read the file: {error}") from error
    values: dict[str, str] = {}
    for number, line in enumerate(text.split("\n"), 1):
        where = f"{rel}:{number}"
        # Go, setup-go and bash disagree on a carriage return or Unicode space.
        printable = line.replace("\t", "").isprintable()
        _require(printable, f"{where}: contains a non-printing character")
        match = _require(
            allowed.fullmatch(line), f"{where}: cannot read one plain value from {line!r}"
        )
        key, value = match.group("key", "value")
        _require(key not in values, f"{where}: repeats an earlier key: {line!r}")
        if key:
            values[key] = value
    return values


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def go_mod_version(root: Path) -> str:
    """Return the version Go and setup-go both select from the root go.mod."""
    versions = _read_values(root, GO_MOD, GO_MOD_LINE)
    selected = versions.get(TOOLCHAIN, versions.get(GO, ""))
    _require(
        selected.count(".") == 2,
        f"{GO_MOD}: the toolchain line, or else the go line, must name a patch release",
    )
    _require(
        _numbers(selected) >= _numbers(versions.get(GO, selected)),
        f"{GO_MOD}: toolchain go{selected} is older than the go line",
    )
    return selected


def conf_version(root: Path) -> str:
    """Return the GO_VERSION that dev-tool.sh gets by sourcing the manifest."""
    values = _read_values(root, CONF, CONF_LINE)
    return _require(values.get(KEY), f"{CONF}: {KEY} is missing")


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
