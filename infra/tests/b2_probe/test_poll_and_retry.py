"""Trace polling, the 503 retry window, and request-id attribution failures."""

from __future__ import annotations

import unittest
import uuid

from harness import ProbeCase
from support_env import AGENT_B


class PollAndRetryTests(ProbeCase):
    def test_missing_run_times_out_as_a_failure_not_zero(self):
        self.backend.trace_never_found = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("poll window", evidence["legs"]["chat"]["message"])
        self.assertGreaterEqual(self.backend.trace_list_calls, 1)

    def test_trace_list_503_retries_then_fails_not_zero(self):
        self.backend.trace_always_503 = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "partial")
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("503", evidence["legs"]["chat"]["message"])
        self.assertGreaterEqual(self.backend.trace_list_calls, 2)

    def test_positive_chat_without_a_candidate_fails(self):
        self.backend.omit_positive_candidate = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("included, ranked", evidence["legs"]["chat"]["message"])

    def test_skip_with_a_candidate_row_fails(self):
        self.backend.skip_candidates = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("carried candidates", evidence["legs"]["skip"]["message"])

    def test_skip_candidate_on_the_second_poll_fails(self):
        self.backend.skip_candidate_second_poll = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("carried candidates", evidence["legs"]["skip"]["message"])

    def test_skip_with_an_injected_header_fails(self):
        self.backend.skip_forbidden_headers = {"X-IBEX-Memories-Injected"}
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("X-IBEX-Memories-Injected", evidence["legs"]["skip"]["message"])

    def test_skip_with_a_context_tokens_header_fails(self):
        self.backend.skip_forbidden_headers = {"X-IBEX-Context-Tokens"}
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("X-IBEX-Context-Tokens", evidence["legs"]["skip"]["message"])

    def test_skip_with_a_fallback_header_fails(self):
        self.backend.skip_forbidden_headers = {"X-IBEX-Context-Fallback"}
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("X-IBEX-Context-Fallback", evidence["legs"]["skip"]["message"])

    def test_trace_detail_503_is_a_failure_not_zero(self):
        self.backend.detail_always_503 = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("503", evidence["legs"]["chat"]["message"])
        self.assertNotEqual(evidence["legs"]["chat"].get("candidates"), 0)

    def test_memory_child_failure_is_a_failure_not_zero(self):
        self.backend.executor_exit_code = 2
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "aborted")
        self.assertEqual(evidence["legs"]["write"]["status"], "fail")
        self.assertIn("exited 2", evidence["legs"]["write"]["message"])

    def test_chat_request_echo_mismatch_fails(self):
        self.backend.request_echo_override = str(uuid.uuid4())
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("echo the request id", evidence["legs"]["chat"]["message"])

    def test_skip_request_echo_mismatch_fails(self):
        self.backend.request_echo_override = str(uuid.uuid4())
        self.backend.request_echo_scope = "skip"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "pass")
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("echo the request id", evidence["legs"]["skip"]["message"])

    def test_wrong_list_request_id_is_not_a_match(self):
        self.backend.list_request_override = str(uuid.uuid4())
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("poll window", evidence["legs"]["chat"]["message"])

    def test_missing_list_request_id_fails_schema(self):
        self.backend.list_request_override = ""
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("request_id", evidence["legs"]["chat"]["message"])

    def test_foreign_404_payload_with_a_tenant_identifier_fails(self):
        self.backend.foreign_404_payload = {
            "error": {"code": "NOT_FOUND", "message": "Memory not found"},
            "agent_id": AGENT_B,
        }
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["console"]["status"], "fail")
        self.assertIn("leaked a foreign identifier", evidence["legs"]["console"]["message"])

    def test_trace_list_503_once_then_succeeds(self):
        self.backend.trace_503_once = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["chat"]["status"], "pass")
        self.assertGreaterEqual(evidence["legs"]["chat"]["trace_retries_503"], 1)
        self.assertGreaterEqual(evidence["legs"]["chat"]["trace_attempts"], 2)


if __name__ == "__main__":
    unittest.main()
