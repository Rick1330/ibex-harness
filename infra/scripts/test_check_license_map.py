#!/usr/bin/env python3
"""Regression tests for infra/scripts/check-license-map.py.

The checker decides whether CI passes on a licensing boundary, so the boundary must fail when
it is wrong. Each case here is a way the map can be wrong that would otherwise pass silently.
"""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_license_map", HERE / "check-license-map.py")
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("cannot load check-license-map.py")
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

RULES = [
    {"glob": "vendor/**", "license": "MIT"},
    {"glob": "**", "license": "Apache-2.0"},
]


class ClassifyTest(unittest.TestCase):
    def test_first_match_wins(self) -> None:
        hits, unmatched = mod.classify(["vendor/a.c", "src/b.c"], RULES)
        self.assertEqual(hits, [1, 1])
        self.assertEqual(unmatched, [])

    def test_unmatched_file_is_reported(self) -> None:
        hits, unmatched = mod.classify(["src/b.c"], RULES[:1])
        self.assertEqual(hits, [0])
        self.assertEqual(unmatched, ["src/b.c"])

    def test_catch_all_covers_everything(self) -> None:
        _, unmatched = mod.classify(["a", "b/c", "d/e/f"], RULES)
        self.assertEqual(unmatched, [])

    def test_every_rule_is_checked_not_just_the_first(self) -> None:
        hits, _ = mod.classify(["vendor/a.c"], RULES)
        self.assertEqual(hits[1], 0, "a path must not count for a rule it never reached")


class DeadRulesTest(unittest.TestCase):
    def test_rule_matching_nothing_is_dead(self) -> None:
        self.assertEqual(mod.dead_globs(RULES, [0, 3]), ["vendor/**"])

    def test_rule_matching_something_is_alive(self) -> None:
        self.assertEqual(mod.dead_globs(RULES, [1, 3]), [])


class MainTest(unittest.TestCase):
    def _run(self, rules_text: str, files: list[str]) -> tuple[int, str]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "engineering").mkdir()
        (root / "engineering" / "spdx-license-map.toml").write_text(rules_text)
        for name in files:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")

        original = mod.tracked_files
        mod.tracked_files = lambda _root: sorted(files)
        self.addCleanup(setattr, mod, "tracked_files", original)

        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = mod.main(root)
        return code, err.getvalue()

    def test_clean_map_passes(self) -> None:
        code, _ = self._run(
            '[[rule]]\nglob = "**"\nlicense = "Apache-2.0"\n', ["a.py", "b/c.py"]
        )
        self.assertEqual(code, 0)

    def test_uncovered_file_fails_and_names_the_file(self) -> None:
        code, err = self._run(
            '[[rule]]\nglob = "vendor/**"\nlicense = "MIT"\n', ["vendor/a.c", "src/b.c"]
        )
        self.assertEqual(code, 1)
        self.assertIn("src/b.c", err)

    def test_dead_rule_fails_and_names_the_glob(self) -> None:
        code, err = self._run(
            '[[rule]]\nglob = "vendor/**"\nlicense = "MIT"\n'
            '[[rule]]\nglob = "**"\nlicense = "Apache-2.0"\n',
            ["src/b.c"],
        )
        self.assertEqual(code, 1)
        self.assertIn("vendor/**", err)

    def test_map_without_rules_fails_closed(self) -> None:
        with self.assertRaises(SystemExit):
            mod.load_rules(Path(self._write_empty()))

    def _map_file(self, text: str) -> str:
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as handle:
            handle.write(text)
            name = handle.name
        self.addCleanup(Path(name).unlink)
        return name

    def test_rule_without_license_fails_closed(self) -> None:
        name = self._map_file('[[rule]]\nglob = "**"\n')
        with self.assertRaises(SystemExit):
            mod.load_rules(Path(name))

    def _write_empty(self) -> str:
        return self._map_file("version = 1\n")


class RootOnlyTest(unittest.TestCase):
    def test_root_rule_does_not_match_a_nested_path(self) -> None:
        rule = {"glob": "*", "root_only": True, "license": "Apache-2.0"}
        self.assertTrue(mod.rule_matches(rule, "README.md"))
        self.assertFalse(
            mod.rule_matches(rule, "unclassified/thing.py"),
            "a root-only rule must not absorb an unclassified directory",
        )


class RealMapTest(unittest.TestCase):
    def test_an_unclassified_directory_is_unmatched(self) -> None:
        """The committed map must reject a path no rule classifies."""
        rules = mod.load_rules(HERE.parents[1] / mod.MAP_RELATIVE)
        hits, unmatched = mod.classify(["unclassified/thing.py"], rules)
        self.assertEqual(unmatched, ["unclassified/thing.py"])
        self.assertEqual(sum(hits), 0)

    def test_the_committed_map_covers_the_repository(self) -> None:
        """The repository's own map must pass, or the guard is decorative."""
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(mod.main(), 0)


if __name__ == "__main__":
    sys.exit(unittest.main(verbosity=2))
