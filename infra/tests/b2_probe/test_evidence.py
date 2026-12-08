"""Identity preflight, evidence rendering, and the declared image inventory."""

from __future__ import annotations

import unittest

from harness import ProbeCase
from support import ORG_B, b2_probe


class EvidenceTests(ProbeCase):
    def test_identity_mismatch_aborts_before_any_leg(self):
        self.backend.login_org_override = ORG_B
        evidence, executor = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "identity")
        self.assertEqual(evidence["legs"], {})
        self.assertEqual(executor.calls, [])
        self.assertEqual(self.backend.trace_list_calls, 0)

    def test_evidence_records_run_md_and_elapsed(self):
        evidence, _ = self.run_probe()
        directory = next((self.tmp / "evidence").iterdir())
        self.assertTrue((directory / "run.json").is_file())
        markdown = (directory / "run.md").read_text(encoding="utf-8")
        self.assertIn("status: **complete**", markdown)
        self.assertIn("| write | pass |", markdown)
        self.assertGreaterEqual(evidence["elapsed_seconds"], 0)
        self.assertEqual(evidence["schema"], b2_probe.SCHEMA)

    def test_declared_inventory_is_recorded_with_its_digest(self):
        inventory = self.tmp / "images.json"
        inventory.write_text('{"services": [{"name": "memory"}]}', encoding="utf-8")
        evidence, _ = self.run_probe(inventory_file=str(inventory))
        self.assertEqual(evidence["image_inventory"]["status"], "declared")
        self.assertEqual(
            evidence["image_inventory"]["sha256"],
            __import__("hashlib").sha256(inventory.read_bytes()).hexdigest(),
        )
        self.assertEqual(evidence["image_inventory"]["contents"], {"services": [{"name": "memory"}]})
        self.assertIn("not observed", evidence["image_inventory"]["provenance"])
        self.assertEqual(evidence["runStatus"], "complete")

    def test_unreadable_inventory_aborts_before_any_leg(self):
        evidence, executor = self.run_probe(inventory_file=str(self.tmp / "absent.json"))
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "input")
        self.assertEqual(executor.calls, [])


if __name__ == "__main__":
    unittest.main()
