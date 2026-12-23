"""The complete positive two-tenant journey, end to end."""

from __future__ import annotations

import unittest

from harness import ProbeCase
from support_env import PAT_A, PAT_B, b2_probe


class JourneyTests(ProbeCase):
    def test_a_control_hit_that_does_not_outrank_the_paraphrase_fails(self):
        self.backend.exact_similarity = 0.70
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["search"]["status"], "fail")
        self.assertIn("did not exceed", evidence["legs"]["search"]["message"])

    def test_a_non_uuid_write_id_aborts_before_it_becomes_an_edge_path(self):
        self.backend.write_id = "../../admin"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["failure"]["step"], "write")
        self.assertEqual(self.backend.detail_calls, 0)
        self.assertNotIn("legs", evidence.get("failure", {}))

    def test_complete_two_tenant_journey(self):
        evidence, executor = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        for name in ("write", "search", "chat", "console", "skip", "auth"):
            self.assertEqual(evidence["legs"][name]["status"], "pass", (name, evidence["legs"][name]))
        self.assertEqual(evidence["legs"]["write"]["unauthenticated_status"], 401)
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_status"], 403)
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_code"], "ORG_MISMATCH")
        self.assertTrue(evidence["legs"]["search"]["without_header_found"])
        self.assertEqual(evidence["legs"]["chat"]["final_rank"], 1)
        self.assertIn("proxy.chat", evidence["legs"]["chat"]["spans"])
        self.assertIn("context.assemble", evidence["legs"]["chat"]["spans"])
        self.assertIn("proxy.chat", evidence["legs"]["skip"]["spans"])
        self.assertNotIn("context.assemble", evidence["legs"]["skip"]["spans"])
        self.assertEqual(evidence["legs"]["chat"]["delivery"], "published")
        self.assertEqual(evidence["legs"]["chat"]["freshness"], "fresh")
        self.assertEqual(evidence["legs"]["console"]["foreign_status"], 404)
        self.assertTrue(evidence["legs"]["skip"]["rechecked_empty"])
        self.assertGreaterEqual(evidence["legs"]["chat"]["memories_injected"], 1)
        self.assertEqual(
            executor.calls,
            [["bash", str(b2_probe.DEV_TOOL), "v1", "memory-http"]] * len(executor.calls),
        )
        self.assertTrue(executor.calls)
        raw = self.evidence_text(evidence)
        self.assertNotIn(PAT_A, raw)
        self.assertNotIn(PAT_B, raw)
        self.assertNotIn("blue ceramic mugs", raw)
        self.assertNotIn("red stapler", raw)
        self.assertNotIn(PAT_A, evidence["command"])
        self.assertTrue((self.tmp / "evidence").is_dir())

    def test_legacy_detail_org_mismatch_response_is_accepted(self):
        self.backend.search_org_mismatch_legacy_detail = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["search"]["status"], "pass")
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_status"], 403)
        self.assertEqual(evidence["legs"]["search"]["org_mismatch_code"], "ORG_MISMATCH")


if __name__ == "__main__":
    unittest.main()
