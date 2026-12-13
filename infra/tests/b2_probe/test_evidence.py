"""Identity preflight, evidence rendering, and the declared image inventory."""

from __future__ import annotations

import hashlib
import json
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from harness import ProbeCase
from support_env import ORG_B, b2_probe


class EvidenceTests(ProbeCase):
    def test_identity_mismatch_aborts_before_any_leg(self):
        self.backend.login_org_override = ORG_B
        evidence, executor = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "identity")
        self.assertEqual(evidence["legs"], {})
        self.assertEqual(executor.calls, [])
        self.assertEqual(self.backend.trace_list_calls, 0)

    def test_evidence_names_the_compose_project_the_adapter_selected(self):
        with mock.patch.dict(os.environ, {"COMPOSE_PROJECT_NAME": "ibex-probe-e2e"}, clear=False):
            evidence, _ = self.run_probe()
        self.assertEqual(evidence["input"]["compose_project_env"], "ibex-probe-e2e")

    def test_evidence_records_run_md_and_elapsed(self):
        evidence, _ = self.run_probe()
        directory = next((self.tmp / "evidence").iterdir())
        self.assertTrue((directory / "run.json").is_file())
        markdown = (directory / "run.md").read_text(encoding="utf-8")
        self.assertIn("status: **complete**", markdown)
        self.assertIn("| write | pass |", markdown)
        self.assertGreaterEqual(evidence["elapsed_seconds"], 0)
        self.assertEqual(evidence["schema"], b2_probe.SCHEMA)

    def test_declared_inventory_records_digest_and_item_count_only(self):
        sentinel = "credential-sentinel-7f3c"
        inventory = self.tmp / "images.json"
        inventory.write_text(
            json.dumps(
                {
                    "services": [
                        {
                            "name": sentinel,
                            "service": sentinel,
                            "image": f"https://svc:{sentinel}@registry.example/memory:local",
                            "digest": f"sha256:{sentinel}",
                            "env": {"SECRET": sentinel},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        evidence, _ = self.run_probe(inventory_file=str(inventory))
        record = evidence["image_inventory"]
        self.assertEqual(record["status"], "declared")
        self.assertEqual(record["sha256"], hashlib.sha256(inventory.read_bytes()).hexdigest())
        self.assertEqual(record["item_count"], 1)
        self.assertNotIn("images", record)
        self.assertNotIn("omitted_items", record)
        self.assertIn("not observed", record["provenance"])
        self.assertEqual(evidence["runStatus"], "complete")
        run_md = next((self.tmp / "evidence").glob("*/run.md")).read_text(encoding="utf-8")
        for output in (self.evidence_text(evidence), run_md, json.dumps(evidence)):
            self.assertNotIn(sentinel, output)

    def test_declared_inventory_count_does_not_copy_item_values(self):
        sentinel = "credential-sentinel-a1b2"
        inventory = self.tmp / "images.json"
        inventory.write_text(
            json.dumps(
                {
                    "images": [
                        {"name": "one", "image": sentinel},
                        {"name": "two", "digest": sentinel},
                    ]
                }
            ),
            encoding="utf-8",
        )
        evidence, _ = self.run_probe(inventory_file=str(inventory))
        record = evidence["image_inventory"]
        self.assertEqual(record["item_count"], 2)
        self.assertNotIn("images", record)
        self.assertNotIn(sentinel, self.evidence_text(evidence))

    def test_two_runs_cannot_overwrite_each_other(self):
        root = self.tmp / "exclusive"
        started = datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=timezone.utc)
        evidence = {
            "schema": b2_probe.SCHEMA,
            "generated_at": "2026-01-01T00:00:00+00:00",
            "command": "probe",
            "source": {"commit": "a" * 40, "dirty": False, "dirty_path_digest": None},
            "image_inventory": {"status": "not_provided"},
            "ca_sha256": None,
            "input": {},
            "identity": {},
            "legs": {},
            "runStatus": "complete",
            "failure": None,
            "elapsed_seconds": 0.1,
        }
        first = b2_probe.b2_evidence.write_evidence(root, started, evidence, "run-one")
        second = b2_probe.b2_evidence.write_evidence(root, started, evidence, "run-two")
        self.assertNotEqual(first.parent, second.parent)
        self.assertTrue(first.is_file())
        self.assertTrue(second.is_file())
        with self.assertRaises(FileExistsError):
            b2_probe.b2_evidence.write_evidence(root, started, evidence, "run-one")

    def test_unreadable_inventory_aborts_before_any_leg(self):
        evidence, executor = self.run_probe(inventory_file=str(self.tmp / "absent.json"))
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "input")
        self.assertEqual(executor.calls, [])


if __name__ == "__main__":
    unittest.main()
