"""The operator trace DTO, its publication states, and page-cursor handling."""

from __future__ import annotations

import unittest
import uuid

from harness import ProbeCase
from support import AGENT_B


class TraceContractTests(ProbeCase):
    def test_null_list_agent_is_not_a_match(self):
        self.backend.list_agent_override = "__null__"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("agent_id does not match", evidence["legs"]["chat"]["message"])

    def test_wrong_list_agent_is_not_a_match(self):
        self.backend.list_agent_override = AGENT_B
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("agent_id does not match", evidence["legs"]["chat"]["message"])

    def test_wrong_detail_agent_fails(self):
        self.backend.detail_agent_override = AGENT_B
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("agent_id does not match", evidence["legs"]["chat"]["message"])

    def test_wrong_run_id_in_detail_fails(self):
        self.backend.detail_run_override = str(uuid.uuid4())
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("run_id does not match", evidence["legs"]["chat"]["message"])

    def test_wrong_or_missing_request_id_in_detail_fails(self):
        self.backend.detail_request_override = str(uuid.uuid4())
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("request_id does not match", evidence["legs"]["chat"]["message"])

    def test_unknown_list_schema_fails(self):
        self.backend.list_schema_override = "operator.trace-list.v0"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("schema_version is not recognised", evidence["legs"]["chat"]["message"])

    def test_pending_publication_fails(self):
        self.backend.publication_state_override = "pending"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("not published", evidence["legs"]["chat"]["message"])

    def test_partial_publication_fails(self):
        self.backend.publication_state_override = "partial"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("not published", evidence["legs"]["chat"]["message"])

    def test_error_run_status_fails(self):
        self.backend.detail_status_override = "error"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("status is not ok", evidence["legs"]["chat"]["message"])

    def test_sampled_capture_cannot_prove_a_skip(self):
        self.backend.completeness_override = "sampled"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("absence cannot be proven", evidence["legs"]["skip"]["message"])

    def test_truncated_first_page_is_followed(self):
        self.backend.paginate_match = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))

    def test_truncated_without_cursor_is_inconclusive(self):
        self.backend.truncated_no_cursor = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("inconclusive", evidence["legs"]["chat"]["message"])

    def test_detail_not_object_fails(self):
        self.backend.detail_not_object = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
