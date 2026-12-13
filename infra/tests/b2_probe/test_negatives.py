"""Every negative the probe must refuse, plus the cross-tenant leak scan."""

from __future__ import annotations

import unittest

from harness import ProbeCase
from support_env import AGENT_B, ORG_B, PAT_A, PAT_B, b2_probe

import b2_search


class NegativeTests(ProbeCase):
    def test_an_unrepresentable_similarity_is_rejected(self):
        with self.assertRaises(b2_probe.ProbeFailure):
            b2_search._require_number(10**400, "search", "similarity")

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

    def test_tenant_identifier_used_as_a_json_key_leaks(self):
        leg = self._leak_case({"error": {"code": "NOT_FOUND"}, ORG_B: "value"})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    def test_repeated_copies_leak(self):
        leg = self._leak_case({"url": f"/api/operator/memories/{AGENT_B}", "extra": [AGENT_B]})
        self.assertEqual(leg["status"], "fail")
        self.assertIn("leaked a foreign identifier", leg["message"])

    # -- credential boundary -------------------------------------------

    def test_cross_tenant_search_must_not_return_another_orgs_memory(self):
        # A header mismatch alone is not cross-tenant proof; the real B
        # credential searching for A's marker must not return A's memory.
        self.backend.search_cross_tenant_leak = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["console"]["status"], "fail")
        self.assertIn("org A's memory", evidence["legs"]["console"]["message"])

    def test_cross_tenant_search_control_is_recorded_on_a_healthy_run(self):
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        console = evidence["legs"]["console"]
        self.assertEqual(console["b_own_search_status"], 200)
        self.assertTrue(console["b_own_search_found"])
        self.assertEqual(console["b_cross_search_status"], 200)
        self.assertFalse(console["b_cross_search_found_a"])

    def test_valid_empty_cross_tenant_search_is_an_absence(self):
        self.backend.cross_search_empty = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["console"]["status"], "pass")
        self.assertFalse(evidence["legs"]["console"]["b_cross_search_found_a"])

    # -- malformed search envelope is never an absence -------------------

    def _malformed_cross_search_fails(self, mode: str, expected: str) -> None:
        self.backend.cross_search_body_mode = mode
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        leg = evidence["legs"]["console"]
        self.assertEqual(leg["status"], "fail")
        self.assertIn(expected, leg["message"])

    def test_html_cross_tenant_search_body_is_a_failure(self):
        self._malformed_cross_search_fails("html", "not a JSON object")

    def test_empty_object_cross_tenant_search_body_is_a_failure(self):
        self._malformed_cross_search_fails("empty-object", "no data object")

    def test_missing_results_cross_tenant_search_body_is_a_failure(self):
        self._malformed_cross_search_fails("no-results", "data.results is not a list")

    def test_non_list_results_cross_tenant_search_body_is_a_failure(self):
        self._malformed_cross_search_fails("results-not-list", "data.results is not a list")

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
