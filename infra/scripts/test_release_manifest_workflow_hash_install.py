#!/usr/bin/env python3
"""Guard hash-locked release-manifest workflow installs (SonarCloud S8544)."""

# ``uv run --with-requirements`` resolves the pinned requirements file without
# enforcing its hashes, so the workflows must install into an ephemeral
# runner-temp venv with ``uv pip install --require-hashes`` and invoke the
# scripts with that venv's Python.

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = "infra/scripts/release-manifest-test-requirements.txt"
CI_WORKFLOW = ".github/workflows/ci.yml"
RELEASE_WORKFLOW = ".github/workflows/release-docker.yml"
WORKFLOWS = (CI_WORKFLOW, RELEASE_WORKFLOW)


def _normalized(relative: str) -> str:
    text = (ROOT / relative).read_text(encoding="utf-8")
    text = re.sub(r"\\\n[ \t]*", " ", text)
    return re.sub(r"[ \t]+", " ", text)


def _logical_requirements(text: str) -> list[str]:
    logical: list[str] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            current.append(line[:-1].strip())
            continue
        current.append(line)
        logical.append(" ".join(current))
        current = []
    if current:
        logical.append(" ".join(current))
    return logical


def _require(condition: object, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _require_matches(pattern: str, text: str, message: str) -> None:
    _require(re.search(pattern, text) is not None, message)


class ReleaseManifestWorkflowHashInstallTests(unittest.TestCase):
    def test_requirements_are_exact_pinned_and_hash_bearing(self) -> None:
        logical = _logical_requirements(
            (ROOT / REQUIREMENTS).read_text(encoding="utf-8")
        )
        _require(logical, "no requirements found")
        for requirement in logical:
            with self.subTest(requirement=requirement[:60]):
                _require_matches(
                    r"^[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9_.+-]*",
                    requirement,
                    f"requirement is not exact-pinned: {requirement[:80]}",
                )
                _require_matches(
                    r"--hash=sha256:[0-9a-f]{64}",
                    requirement,
                    f"requirement has no sha256 hash: {requirement[:80]}",
                )

    def test_workflows_do_not_use_uv_run_with_requirements(self) -> None:
        for workflow in WORKFLOWS:
            with self.subTest(workflow=workflow):
                _require(
                    "--with-requirements" not in _normalized(workflow),
                    f"{workflow} still uses --with-requirements",
                )

    def test_workflows_install_hash_locked_requirements_in_runner_temp_venv(
        self,
    ) -> None:
        for workflow in WORKFLOWS:
            with self.subTest(workflow=workflow):
                text = _normalized(workflow)
                _require_matches(
                    r'venv="\$\{RUNNER_TEMP\}/[^"]+"\s+'
                    r'uv venv "\$venv" --python 3\.12',
                    text,
                    f"{workflow} does not create an ephemeral RUNNER_TEMP venv",
                )
                _require_matches(
                    r'uv pip install --python "\$venv/bin/python"\s+'
                    r"--only-binary :all: --require-hashes\s+-r "
                    + re.escape(REQUIREMENTS),
                    text,
                    f"{workflow} does not install the hash-locked requirements",
                )

    def test_release_manifest_scripts_run_with_venv_python(self) -> None:
        expected = {
            CI_WORKFLOW: (
                "infra/scripts/test_release_manifest.py",
                "infra/scripts/test_validate_release_manifest.py",
            ),
            RELEASE_WORKFLOW: ("infra/scripts/validate-release-manifest.py",),
        }
        for workflow, scripts in expected.items():
            text = _normalized(workflow)
            for script in scripts:
                with self.subTest(workflow=workflow, script=script):
                    invocation_lines = [
                        line
                        for line in text.splitlines()
                        if script in line and not line.lstrip().startswith("#")
                    ]
                    _require(
                        invocation_lines,
                        f"{script} not invoked in {workflow}",
                    )
                    for line in invocation_lines:
                        _require_matches(
                            r'"(?:\$venv|\$\{RUNNER_TEMP\}/[^"]+)/bin/python"\s+'
                            + re.escape(script)
                            + r"\b",
                            line,
                            f"{script} is not invoked with a venv Python "
                            f"in {workflow}",
                        )


if __name__ == "__main__":
    unittest.main()
