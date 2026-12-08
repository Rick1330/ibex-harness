"""Every negative the probe must refuse, plus the cross-tenant leak scan."""

from __future__ import annotations

import unittest

from harness import ProbeCase
from support import AGENT_B, ORG_B, PAT_A, PAT_B


class NegativeTests(ProbeCase):
    def test_unauthenticated_write_must_be_401(self):
        self.backend.write_without_token_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["legs"]["write"]["status"], "fail")
        self.assertIn("unauthenticated write returned 200", evidence["legs"]["write"]["message"])

    def test_memory_adapter_transport_error_fails(self):
        self.backend.executor_garbage = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["legs"]["write"]["status"], "fail")
        self.assertIn("JSON envelope", evidence["legs"]["write"]["message"])

    def test_org_mismatch_search_must_be_403(self):
        self.backend.search_org_mismatch_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["search"]["status"], "fail")
        self.assertIn("org-mismatch search returned 200", evidence["legs"]["search"]["message"])

    def test_control_search_without_header_must_find_the_memory(self):
        self.backend.search_without_header_status = 404
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["search"]["status"], "fail")
        self.assertIn("returned 404", evidence["legs"]["search"]["message"])

    def test_unauthenticated_chat_must_be_401(self):
        self.backend.unauth_chat_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["auth"]["status"], "fail")
        self.assertIn("unauthenticated chat returned 200", evidence["legs"]["auth"]["message"])

    def test_cross_org_agent_must_be_403(self):
        self.backend.cross_org_chat_status = 200
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["auth"]["status"], "fail")
        self.assertIn("cross-org agent chat returned 200", evidence["legs"]["auth"]["message"])

    # -- leak adversarial ----------------------------------------------

    def _leak_case(self, payload: dict[str, object]):
        self.backend.foreign_404_payload = payload
        evidence, _ = self.run_probe()
        return evidence["legs"]["console"]

    def test_nested_url_leak_fails(self):
        leg = self._leak_case({"error": {"code": "NOT_FOUND"}, "data": {"url": f"/x/{AGENT_B}"}})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    def test_nested_message_leak_fails(self):
        leg = self._leak_case({"error": {"code": "NOT_FOUND", "message": f"looked up {ORG_B}"}})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    def test_alternate_value_under_url_leaks(self):
        leg = self._leak_case({"url": f"https://evil.example/{AGENT_B}"})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    def test_repeated_copies_leak(self):
        leg = self._leak_case({"url": f"/api/operator/memories/{AGENT_B}", "extra": [AGENT_B]})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    # -- credential boundary -------------------------------------------

    def test_credentials_never_reach_argv_or_evidence(self):
        evidence, executor = self.run_probe()
        for argv in executor.calls:
            joined = " ".join(argv)
            self.assertNotIn(PAT_A, joined)
            self.assertNotIn(PAT_B, joined)
        raw = self.evidence_text(evidence)
        for secret in (PAT_A, PAT_B, "blue ceramic mugs", "red stapler", "ibex_session"):
            self.assertNotIn(secret, raw)
        self.assertNotIn(PAT_A, evidence["command"])


if __name__ == "__main__":
    unittest.main()
