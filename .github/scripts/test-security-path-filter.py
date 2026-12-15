#!/usr/bin/env python3
"""Exercise security-policy routing through the committed action's actual shell.

PyYAML is already hash-locked for repository guard tests. The directory-wide
pattern is an explicit contract, so these tests do not emulate picomatch with
Python's different glob semantics.
"""

from __future__ import annotations

import copy
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def read_yaml(relative: str) -> dict:
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


def effective_step(action: dict) -> dict:
    return next(
        step for step in action["runs"]["steps"] if step.get("id") == "effective"
    )


def run_flags(action: dict, active: tuple[str, ...] = (), force: bool = False) -> dict:
    """Bind raw action outputs and execute the real effective-step Bash."""
    step = effective_step(action)
    env = {
        "PATH": os.defpath,
        "EVENT_NAME": "pull_request",
        "FORCE_FULL": str(force).lower(),
    }
    for name, expression in step["env"].items():
        if name.startswith("FILTER_"):
            match = re.fullmatch(
                r"\$\{\{ steps\.filter\.outputs\.(\w+) \}\}", expression
            )
            if match is None:
                raise AssertionError(f"Unsupported raw filter binding: {name}")
            env[name] = str(match.group(1) in active).lower()
    with tempfile.TemporaryDirectory(prefix="security-routing-") as temporary:
        output = Path(temporary) / "outputs"
        output.touch()
        env["GITHUB_OUTPUT"] = str(output)
        subprocess.run(
            ["bash", "--noprofile", "--norc", "-c", step["run"]],
            env=env,
            cwd=temporary,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return dict(line.split("=", 1) for line in output.read_text().splitlines())


class SecurityPolicyRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filters = read_yaml(".github/path-filters.yml")
        self.action = read_yaml(".github/actions/detect-changes/action.yml")

    def assert_policy_route(self, filters: dict, action: dict) -> None:
        self.assertIn(".semgrep/**", filters.get("security", []))
        self.assertEqual(
            action["outputs"]["security"]["value"],
            "${{ steps.filter.outputs.security }}",
        )
        self.assertEqual(
            effective_step(action)["env"].get("FILTER_SECURITY"),
            "${{ steps.filter.outputs.security }}",
        )
        self.assertEqual(
            action["outputs"]["run_security"]["value"],
            "${{ steps.effective.outputs.run_security }}",
        )
        self.assertEqual(run_flags(action, ("security",))["run_security"], "true")

    def test_security_directory_activates_the_scan(self) -> None:
        self.assert_policy_route(self.filters, self.action)

    def test_policy_only_does_not_activate_unrelated_builds(self) -> None:
        flags = run_flags(self.action, ("security",))
        self.assertEqual(flags.pop("run_security"), "true")
        self.assertTrue(flags)
        self.assertEqual(set(flags.values()), {"false"})

    def test_unrelated_change_keeps_all_areas_inactive(self) -> None:
        self.assertEqual(set(run_flags(self.action).values()), {"false"})

    def test_existing_inputs_still_activate_security(self) -> None:
        for area in ("go", "python", "site", "console", "docker", "deps", "workflows"):
            with self.subTest(area=area):
                self.assertEqual(
                    run_flags(self.action, (area,))["run_security"], "true"
                )

    def test_force_full_still_activates_every_area(self) -> None:
        self.assertEqual(set(run_flags(self.action, force=True).values()), {"true"})

    def test_missing_directory_filter_is_detected(self) -> None:
        filters = copy.deepcopy(self.filters)
        filters.pop("security", None)
        with self.assertRaises(AssertionError):
            self.assert_policy_route(filters, self.action)

    def test_missing_environment_binding_is_detected(self) -> None:
        action = copy.deepcopy(self.action)
        effective_step(action)["env"].pop("FILTER_SECURITY", None)
        with self.assertRaises(AssertionError):
            self.assert_policy_route(self.filters, action)

    def test_lost_security_flag_is_detected(self) -> None:
        action = copy.deepcopy(self.action)
        effective_step(action)["run"] += (
            '\necho "run_security=false" >> "$GITHUB_OUTPUT"\n'
        )
        with self.assertRaises(AssertionError):
            self.assert_policy_route(self.filters, action)

    def test_wrong_action_output_is_detected(self) -> None:
        action = copy.deepcopy(self.action)
        action["outputs"]["run_security"]["value"] = "false"
        with self.assertRaises(AssertionError):
            self.assert_policy_route(self.filters, action)

    def test_semgrep_job_and_aggregate_consume_security_output(self) -> None:
        jobs = read_yaml(".github/workflows/semgrep.yml")["jobs"]
        self.assertEqual(
            jobs["changes"]["outputs"]["run_security"],
            "${{ steps.detect.outputs.run_security }}",
        )
        activation = "needs.changes.outputs.run_security == 'true'"
        self.assertIn(activation, jobs["semgrep"]["if"])
        aggregate = jobs["ci-gate-semgrep"]
        self.assertEqual(aggregate["if"], "always()")
        evaluation = next(step for step in aggregate["steps"] if "env" in step)
        self.assertIn(activation, evaluation["env"]["AREA_ACTIVE"])


if __name__ == "__main__":
    unittest.main()
