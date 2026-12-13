"""The probe's machine-facing exit code."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from support_env import b2_probe


class ExitCodeTests(unittest.TestCase):
    def test_usage_errors_return_two(self):
        self.assertEqual(b2_probe.main([]), 2)
        self.assertEqual(b2_probe.main(["one", "two"]), 2)

    def test_an_input_error_returns_two(self):
        with mock.patch.object(
            b2_probe, "load_config", side_effect=b2_probe.ProbeFailure("input", "bad input")
        ):
            self.assertEqual(b2_probe.main(["input.json"]), 2)

    def _run_with_status(self, status: str) -> int:
        with mock.patch.object(b2_probe, "load_config", return_value={}), mock.patch.object(
            b2_probe, "Probe"
        ) as probe_class:
            probe_class.return_value.run.return_value = {"runStatus": status}
            probe_class.return_value.evidence_path = Path("/tmp/evidence")
            return b2_probe.main(["input.json"])

    def test_a_complete_run_returns_zero(self):
        self.assertEqual(self._run_with_status("complete"), 0)

    def test_an_incomplete_run_returns_one(self):
        for status in ("blocked", "aborted", "partial"):
            self.assertEqual(self._run_with_status(status), 1)


if __name__ == "__main__":
    unittest.main()
