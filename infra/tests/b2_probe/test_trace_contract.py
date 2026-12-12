"""The operator trace DTO, its publication states, and page-cursor handling."""

from __future__ import annotations

import unittest
import uuid

from harness import ProbeCase
from support_env import AGENT_B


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

    def test_pending_publication_with_a_not_provided_watermark_is_accepted(self):
        # Capture and publication are separate; the supported relay is
        # default-off, so pending is a legitimate observed delivery state.
        self.backend.publication_state_override = "pending"
        self.backend.source_watermark_override = "not_provided"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["chat"]["delivery"], "pending")
        self.assertEqual(evidence["legs"]["skip"]["delivery"], "pending")
        self.assertEqual(evidence["legs"]["chat"]["source_watermark"], "not_provided")

    def test_partial_publication_does_not_gate_a_complete_capture(self):
        self.backend.publication_state_override = "partial"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["chat"]["delivery"], "partial")

    def test_skip_recheck_passes_across_pending_to_published(self):
        # The two reads see a legitimate delivery transition, not a changed
        # capture, so the recheck must compare capture and identity only.
        self.backend.skip_publication_transition = True
        evidence, _ = self.run_probe()
        self.assertEqual(self.backend.transition_states, ["pending", "published"])
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        skip = evidence["legs"]["skip"]
        self.assertEqual(skip["status"], "pass")
        self.assertEqual(skip["delivery"], "published")
        self.assertEqual(skip["source_watermark"], "outbox:1")

    def test_skip_recheck_fails_on_a_changed_capture(self):
        self.backend.skip_capture_change_on_second_read = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("same atomic capture", evidence["legs"]["skip"]["message"])

    def test_skip_recheck_fails_on_a_changed_identity(self):
        self.backend.skip_identity_change_on_second_read = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("run_id does not match", evidence["legs"]["skip"]["message"])

    def test_published_delivery_with_partial_capture_fails_the_zero(self):
        self.backend.publication_state_override = "published"
        self.backend.completeness_override = "partial"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("absence cannot be proven", evidence["legs"]["skip"]["message"])

    def test_evidence_schema_identifier_must_be_the_real_one(self):
        self.backend.evidence_schema_override = "evidence.run.v1"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("evidence.v1", evidence["legs"]["chat"]["message"])

    def test_detail_trace_id_must_bind_to_the_listed_trace(self):
        self.backend.detail_trace_override = "trace-not-the-listed-one"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("trace_id does not match", evidence["legs"]["chat"]["message"])

    def test_bad_completed_timestamps_fail(self):
        self.backend.detail_ended_override = "2025-12-31T23:59:59+00:00"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("before started_at", evidence["legs"]["chat"]["message"])

    def test_naive_timestamps_fail(self):
        self.backend.detail_started_override = "2026-01-01T00:00:00"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("timezone-aware", evidence["legs"]["chat"]["message"])

    def test_skip_with_a_context_assemble_span_fails(self):
        self.backend.skip_context_span = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("context.assemble", evidence["legs"]["skip"]["message"])

    def test_positive_without_assembly_fails(self):
        self.backend.omit_positive_assembly = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("no assembly metrics", evidence["legs"]["chat"]["message"])

    def test_positive_without_a_context_assemble_span_fails(self):
        self.backend.drop_context_span = True
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("context.assemble", evidence["legs"]["chat"]["message"])

    def test_ok_status_with_an_error_code_fails(self):
        self.backend.error_code_override = "UPSTREAM_FAILED"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["chat"]["status"], "fail")
        self.assertIn("error_code", evidence["legs"]["chat"]["message"])

    def test_non_metadata_capture_cannot_prove_the_zero(self):
        self.backend.capture_mode_override = "redacted"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("capture_mode", evidence["legs"]["skip"]["message"])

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

    def test_excluded_sample_decision_cannot_prove_a_skip(self):
        self.backend.sample_decision_override = "excluded"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("sample_decision", evidence["legs"]["skip"]["message"])

    def test_unknown_sample_decision_cannot_prove_a_skip(self):
        self.backend.sample_decision_override = "unknown"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["legs"]["skip"]["status"], "fail")
        self.assertIn("sample_decision", evidence["legs"]["skip"]["message"])

    def test_included_sample_decision_is_required_for_the_zero(self):
        self.backend.sample_decision_override = "included"
        evidence, _ = self.run_probe()
        self.assertEqual(evidence["runStatus"], "complete", evidence.get("failure"))
        self.assertEqual(evidence["legs"]["skip"]["status"], "pass")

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
