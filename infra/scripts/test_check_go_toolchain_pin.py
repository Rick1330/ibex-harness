#!/usr/bin/env python3
"""Tests for infra/scripts/check-go-toolchain-pin.py."""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-go-toolchain-pin.py")
SPEC = importlib.util.spec_from_file_location("check_go_toolchain_pin", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load check-go-toolchain-pin.py")
check_go_toolchain_pin = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check_go_toolchain_pin
SPEC.loader.exec_module(check_go_toolchain_pin)

GO_MOD = "go.mod"
CONF = "infra/tool-versions.conf"


class GoToolchainPinGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "infra").mkdir()
        self.go_mod("go 1.90.3\n")
        self.conf("GO_VERSION=1.90.3\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def go_mod(self, directives: str) -> None:
        text = f"module example.test/fixture\n\n{directives}\nrequire go.example.test/x v1.0.0\n"
        (self.root / GO_MOD).write_bytes(text.encode())

    def conf(self, text: str) -> None:
        (self.root / CONF).write_bytes(text.encode())

    def problems(self) -> list[str]:
        return check_go_toolchain_pin.check_root(self.root)

    def assert_one_problem(self, *parts: str) -> None:
        found = self.problems()
        self.assertEqual(len(found), 1, found)
        for part in parts:
            self.assertIn(part, found[0])

    def test_only_the_exact_version_agrees(self) -> None:
        self.assertEqual(self.problems(), [])
        for pinned in ("1.90.2", "1.90", "1.90.30", "1.90.3-custom"):
            with self.subTest(pinned=pinned):
                self.conf(f"GO_VERSION={pinned}\n")
                self.assert_one_problem(
                    f"GO_VERSION={pinned},",
                    "selects Go 1.90.3;",
                    f"set GO_VERSION=1.90.3 in {CONF}",
                )

    def test_other_keys_may_hold_an_image_reference(self) -> None:
        self.conf("IMAGE=registry.test:5000/tool@sha256:0a+1\nGO_VERSION=1.90.3\n")
        self.assertEqual(self.problems(), [])
        self.conf("IMAGE=registry.test:5000/tool@sha256:0a+1\nGO_VERSION=1.90.2\n")
        self.assert_one_problem("GO_VERSION=1.90.2,", "selects Go 1.90.3;")

    def test_toolchain_line_wins_over_the_go_line(self) -> None:
        for go_line in ("go 1.90.3\n", "go 1.90\n", "go 1.91.0\n", ""):
            with self.subTest(go_line=go_line):
                self.go_mod(f"{go_line}toolchain go1.91.0\n")
                self.conf("GO_VERSION=1.90.3\n")
                self.assert_one_problem("GO_VERSION=1.90.3,", "selects Go 1.91.0;")
                self.conf("GO_VERSION=1.91.0\n")
                self.assertEqual(self.problems(), [])

    def test_comments_do_not_supply_or_hide_a_version(self) -> None:
        self.go_mod(
            "// toolchain go1.80.0\n"
            "go 1.90.3 // toolchain go1.80.0\n"
            "toolchain go1.90.3 // go 1.80.0\n"
        )
        self.conf("# GO_VERSION=1.80.0 \u2014 old\n\n  # note\nGO_VERSION=1.90.3\nNODE_MAJOR=80")
        self.assertEqual(self.problems(), [])
        self.conf("# GO_VERSION=1.90.3\nGO_VERSION=1.80.0\n")
        self.assert_one_problem("GO_VERSION=1.80.0,", "selects Go 1.90.3;")

    def test_go_mod_without_one_readable_release_fails(self) -> None:
        for directives in (
            "",
            "go 1.90\n",
            "go 1.90.3\ngo 1.90.3\n",
            "go 1.90.3\ntoolchain go1.90.3\ntoolchain go1.90.3\n",
            "go 1.90.3\ntoolchain go1.90.2\n",
            "go 1.100.0\ntoolchain go1.91.0\n",
            "go 1.90.3\ntoolchain go1.91\n",
            "go 1.90.3\ntoolchain go1.91rc1\n",
            "go 1.90.3\ntoolchain go1.90.3-custom\n",
            "go 1.90.3\ntoolchain go1.90.3-// note\n",
            "go 1.90.3\n\ttoolchain go1.91.0\n",
            "go 1.90.3\n toolchain go1.91.0\n",
            "go 1.90.3\n \t \ttoolchain go1.91.0\n",
            "go 1.90.3\ntoolchain  go1.91.0\n",
            "go 1.91rc1\n",
            "go 1.90.03\n",
            "go\t1.90.3\n",
            "go 1.91rc1\ntoolchain go1.90.3\n",
            "go\t1.91.0\ntoolchain go1.90.3\n",
            "go 1.90.3\ntoolchain\tgo1.91.0\n",
            "go 1.90.3\r\n",
            "go 1.90.3 //\rtoolchain go1.91.0\n",
            "go 1.90.3 //\u2028toolchain go1.91.0\n",
        ):
            with self.subTest(directives=directives):
                self.go_mod(directives)
                self.assert_one_problem(f"{GO_MOD}:")

    def test_conf_without_one_plain_assignment_fails(self) -> None:
        for text in (
            "",
            "GO_VERSION=\n",
            "GO_VERSION=1.90.3\nGO_VERSION=1.90.3\n",
            "GO_VERSION=1.90.3\nNODE_MAJOR=90\nNODE_MAJOR=90\n",
            "GO_VERSION=1.90.3\nsource other.conf\n",
            "GO_VERSION=1.90.3\nNODE_MAJOR=90; GO_VERSION=1.80.0\n",
            "GO_VERSION=1.90.3 true\n",
            "  GO_VERSION=1.90.3\n",
            "GO_VERSION=1.90.3\n\tGO_VERSION=1.91.0\n",
            'GO_VERSION="1.90.3"\n',
            "GO_VERSION=1.90.3\r\n",
            "GO_VERSION=1.90.3\n\u00a0\n",
        ):
            with self.subTest(text=text):
                self.conf(text)
                self.assert_one_problem(f"{CONF}:")

    def test_missing_or_undecodable_file_fails(self) -> None:
        for rel in (GO_MOD, CONF):
            with self.subTest(rel=rel):
                path = self.root / rel
                original = path.read_bytes()
                path.write_bytes(original + b"\xff\n")
                self.assert_one_problem(f"{rel}: cannot read the file")
                path.unlink()
                self.assert_one_problem(f"{rel}: cannot read the file")
                path.write_bytes(original)

    def test_cli_returns_one_on_drift_and_zero_when_clean(self) -> None:
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            self.assertEqual(check_go_toolchain_pin.main(["--root", str(self.root)]), 0)
            self.conf("GO_VERSION=1.90.2\n")
            self.assertEqual(check_go_toolchain_pin.main(["--root", str(self.root)]), 1)
        self.assertIn("GO_VERSION=1.90.2", stderr.getvalue())
        self.assertIn("1.90.3", stderr.getvalue())

    def test_cli_missing_root_returns_two(self) -> None:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                check_go_toolchain_pin.main(["--root", str(self.root / "missing")]), 2
            )


if __name__ == "__main__":
    unittest.main()
