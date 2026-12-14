"""Input-file parsing: the file is the only channel for a credential path."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from support_env import AGENT_A, AGENT_B, ORG_A, ORG_B, PAT_A, PAT_B, b2_probe


class ConfigTests(unittest.TestCase):
    """The input file is the only credential channel; pin its contract."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="b2-config-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pat_a = self.tmp / "a.pat"
        self.pat_b = self.tmp / "b.pat"
        self.pat_a.write_text(f"  {PAT_A}\n", encoding="utf-8")
        self.pat_b.write_text(PAT_B, encoding="utf-8")
        self.ca = self.tmp / "ca.crt"
        self.ca.write_text("test-ca", encoding="utf-8")

    def write_input(self, **overrides: object) -> str:
        payload: dict[str, object] = {
            "edge_origin": "https://localhost:443",
            "ca_file": str(self.ca),
            "orgs": {
                "a": {"pat_file": str(self.pat_a), "org_id": ORG_A, "agent_id": AGENT_A},
                "b": {"pat_file": str(self.pat_b), "org_id": ORG_B, "agent_id": AGENT_B},
            },
        }
        payload.update(overrides)
        path = self.tmp / "input.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def test_loads_credentials_only_from_the_named_files(self):
        config = b2_probe.load_config(self.write_input())
        self.assertEqual(config["orgs"]["a"].pat, PAT_A)
        self.assertEqual(config["orgs"]["b"].pat, PAT_B)
        self.assertEqual(config["timeout_seconds"], b2_probe.DEFAULT_TIMEOUT_SECONDS)
        self.assertEqual(config["poll_seconds"], b2_probe.DEFAULT_POLL_SECONDS)
        self.assertIsNone(config["inventory_file"])

    def test_missing_required_field_is_an_input_error(self):
        path = self.write_input()
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        del payload["orgs"]["b"]["agent_id"]
        Path(path).write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(path)
        self.assertEqual(caught.exception.step, "input")
        self.assertIn("orgs.b.agent_id", caught.exception.message)

    def test_non_uuid_org_id_is_refused(self):
        path = self.write_input()
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        payload["orgs"]["a"]["org_id"] = "not-a-uuid"
        Path(path).write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(path)

    def test_empty_pat_file_is_refused(self):
        self.pat_b.write_text("   \n", encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("empty", caught.exception.message)

    def test_absent_pat_file_is_refused_without_echoing_the_path_contents(self):
        self.pat_b.unlink()
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("org b", caught.exception.message)

    def test_non_positive_timeout_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(timeout_seconds=0))

    def test_non_finite_numeric_and_boolean_timeouts_are_refused(self):
        for value in (float("nan"), float("inf"), True, "20", None):
            with self.subTest(value=value):
                with self.assertRaises(b2_probe.ProbeFailure):
                    b2_probe.load_config(self.write_input(timeout_seconds=value))

    def test_oversize_timeouts_and_polls_are_refused(self):
        for field in ("timeout_seconds", "poll_seconds"):
            with self.subTest(field=field):
                with self.assertRaises(b2_probe.ProbeFailure) as caught:
                    b2_probe.load_config(self.write_input(**{field: 10**9}))
                self.assertIn("at most", caught.exception.message)

    def test_non_finite_poll_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(poll_seconds=float("inf")))

    def test_two_tenants_must_be_distinct_organizations(self):
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input(orgs={
                "a": {"pat_file": str(self.pat_a), "org_id": ORG_A, "agent_id": AGENT_A},
                "b": {"pat_file": str(self.pat_b), "org_id": ORG_A, "agent_id": AGENT_B},
            }))
        self.assertIn("distinct", caught.exception.message)

    def test_oversize_input_file_is_refused(self):
        path = Path(self.write_input())
        path.write_text(" " * (b2_probe.const.MAX_CONFIG_BYTES + 1), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(str(path))
        self.assertIn("size cap", caught.exception.message)

    def test_oversize_pat_file_is_refused(self):
        self.pat_b.write_text("x" * (b2_probe.const.MAX_SECRET_BYTES + 1), encoding="utf-8")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("size cap", caught.exception.message)

    def test_non_https_edge_origin_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input(edge_origin="http://localhost:443"))
        self.assertIn("https", caught.exception.message)

    def test_malformed_edge_origin_is_an_input_error(self):
        path = self.write_input(edge_origin="https://[")
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(path)
        self.assertIn("https", caught.exception.message)

    def test_an_overflowing_timeout_is_an_input_error(self):
        path = self.write_input(timeout_seconds=10**400)
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(path)
        self.assertIn("finite", caught.exception.message)

    def test_edge_origin_with_user_information_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(edge_origin="https://user:pw@localhost:443"))

    def test_missing_ca_file_is_refused_before_any_request(self):
        self.ca.unlink()
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_probe.load_config(self.write_input())
        self.assertIn("ca_file", caught.exception.message)

    def test_production_edge_transport_requires_https_and_a_readable_ca(self):
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("http://localhost:443", str(self.ca), 1.0)
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("https://localhost:443", str(self.tmp / "absent.crt"), 1.0)
        with self.assertRaises(ValueError):
            b2_probe.EdgeTransport("https://user:pw@localhost:443", str(self.ca), 1.0)

    def test_non_string_inventory_file_is_refused(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_probe.load_config(self.write_input(inventory_file=7))


if __name__ == "__main__":
    unittest.main()
