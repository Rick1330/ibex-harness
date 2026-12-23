"""Unit tests for infra/scripts/lib/journey_rules.py.

These execute the helpers with controlled inputs and assert the decision, not the
source text. Each case corresponds to a review finding on the C2b journey.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

_MODULE = pathlib.Path(__file__).resolve().parents[3] / "infra/scripts/lib/journey_rules.py"
_spec = importlib.util.spec_from_file_location("journey_rules", _MODULE)
assert _spec is not None
assert _spec.loader is not None
rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rules)


class ClassifyProvenanceTest(unittest.TestCase):
    """A_CIY / A_MEw: a partial build must not bind the whole set to this run."""

    def test_full_build_binds(self) -> None:
        self.assertEqual(rules.classify_provenance("built-missing", 3, ["a", "b", "c"]), "built-this-run")

    def test_partial_build_is_unknown(self) -> None:
        self.assertEqual(rules.classify_provenance("built-missing", 3, ["a"]), "unknown")

    def test_reused_set_is_unknown(self) -> None:
        self.assertEqual(rules.classify_provenance("reused", 3, []), "unknown")

    def test_forced_build_binds(self) -> None:
        self.assertEqual(rules.classify_provenance("forced", 3, ["a", "b", "c"]), "built-this-run")

    def test_empty_plan_is_unknown(self) -> None:
        self.assertEqual(rules.classify_provenance("built-missing", 0, []), "unknown")


class ParseHttpMetaTest(unittest.TestCase):
    """A_ME0: an empty content type must not shift the byte count into it."""

    def test_present_content_type(self) -> None:
        got = rules.parse_http_meta("200|application/json|42")
        self.assertEqual(got, {"status": "200", "content_type": "application/json", "bytes": "42"})

    def test_empty_content_type_keeps_fields(self) -> None:
        got = rules.parse_http_meta("204||42")
        self.assertEqual(got["status"], "204")
        self.assertEqual(got["content_type"], "")
        self.assertEqual(got["bytes"], "42")

    def test_missing_line_is_zero_status(self) -> None:
        self.assertEqual(rules.parse_http_meta("")["status"], "000")

    def test_short_line_is_zero_status(self) -> None:
        for line in ("200", "200|"):
            with self.subTest(line=line):
                self.assertEqual(
                    rules.parse_http_meta(line),
                    {"status": "000", "content_type": "", "bytes": ""},
                )

    def test_malformed_extra_fields_are_zero_status(self) -> None:
        self.assertEqual(
            rules.parse_http_meta("200|application/json|42|extra"),
            {"status": "000", "content_type": "", "bytes": ""},
        )

    def test_tab_separated_line_is_zero_status(self) -> None:
        self.assertEqual(
            rules.parse_http_meta("200\tapplication/json\t42"),
            {"status": "000", "content_type": "", "bytes": ""},
        )

    def test_empty_content_type_with_empty_status_keeps_fields(self) -> None:
        got = rules.parse_http_meta("||42")
        self.assertEqual(got, {"status": "000", "content_type": "", "bytes": "42"})


class ScopeEstablishesTest(unittest.TestCase):
    """A_MEd: scope must follow the legs that actually completed."""

    def test_no_legs_claims_only_the_base(self) -> None:
        got = rules.scope_establishes({})
        self.assertEqual(got, [])

    def test_completed_leg_includes_base_claims(self) -> None:
        got = rules.scope_establishes({"chat": {"status": 200}})
        self.assertIn("edge TLS termination and path routing", got)
        self.assertIn("PAT authentication and tenant scoping on the exercised routes", got)

    def test_write_and_search_leg(self) -> None:
        got = rules.scope_establishes(
            {"write": {"status": 201}, "search": {"exact": {"found": True}}}
        )
        self.assertNotIn("edge TLS termination and path routing", got)
        self.assertIn("PAT authentication and tenant scoping on the exercised routes", got)
        self.assertTrue(any("memory write and search" in item for item in got))
        self.assertFalse(any("chat transport" in item for item in got))

    def test_write_only_does_not_claim_edge_routing(self) -> None:
        got = rules.scope_establishes({"write": {"status": 201}})
        self.assertNotIn("edge TLS termination and path routing", got)
        self.assertIn("PAT authentication and tenant scoping on the exercised routes", got)

    def test_partial_write_and_failed_search_keeps_pat_not_edge(self) -> None:
        got = rules.scope_establishes(
            {"write": {"status": 201}, "search": {"exact": {"found": False}}}
        )
        self.assertNotIn("edge TLS termination and path routing", got)
        self.assertIn("PAT authentication and tenant scoping on the exercised routes", got)
        self.assertFalse(any("memory write and search" in item for item in got))

    def test_chat_leg(self) -> None:
        got = rules.scope_establishes({"chat": {"status": 200}})
        self.assertIn("edge TLS termination and path routing", got)
        self.assertTrue(any("chat transport" in item for item in got))

    def test_console_needs_both_statuses(self) -> None:
        partial = rules.scope_establishes({"console": {"login_status": 200}})
        self.assertNotIn("edge TLS termination and path routing", partial)
        self.assertFalse(any("console BFF" in item for item in partial))
        completed = rules.scope_establishes(
            {"console": {"login_status": 200, "detail_status": 200}}
        )
        self.assertIn("edge TLS termination and path routing", completed)
        self.assertTrue(any("console BFF" in item for item in completed))

    def test_second_org_edge_console_credits_edge_claim(self) -> None:
        completed = rules.scope_establishes(
            {"second_org": {"login_status": 200, "own_read_status": 200}}
        )
        self.assertIn("edge TLS termination and path routing", completed)
        partial = rules.scope_establishes(
            {"second_org": {"write_status": 201}}
        )
        self.assertNotIn("edge TLS termination and path routing", partial)
        self.assertIn("PAT authentication and tenant scoping on the exercised routes", partial)

    def test_negatives_are_listed_only_when_observed(self) -> None:
        got = rules.scope_establishes(
            {
                "write": {"status": 201, "negative_no_token_status": 401},
                "search": {"exact": {"found": True}, "negative_org_status": 403},
            }
        )
        line = next(item for item in got if "negative paths" in item)
        self.assertIn("401", line)
        self.assertIn("403 cross-org agent", line)
        self.assertNotIn("skip-memory", line)


class LeakScanTest(unittest.TestCase):
    """A_ME9: only the top-level request echo is exempt."""

    MEM = "9e1a7aac-5a17-4494-8097-c3f407918ae4"
    ORG = "2a236a01-5880-48d2-b055-584624ca502e"
    AGENT = "7e8f56ea-a418-4e6b-a2a7-1157d181f238"

    def identifiers(self) -> dict[str, str]:
        return {"memory_id": self.MEM, "org_id": self.ORG, "agent_id": self.AGENT}

    def test_top_level_url_echo_is_accepted(self) -> None:
        expected = f"/api/operator/memories/{self.MEM}"
        doc = {"statusCode": 404, "url": expected}
        got = rules.leak_scan(doc, self.identifiers(), expected)
        self.assertFalse(got["leak"])
        self.assertTrue(got["url_echoes_requested_id"])

    def test_full_url_ending_with_expected_path_echo_is_accepted(self) -> None:
        expected = f"/api/operator/memories/{self.MEM}"
        doc = {"statusCode": 404, "url": f"https://localhost:8443{expected}"}
        got = rules.leak_scan(doc, self.identifiers(), expected)
        self.assertFalse(got["leak"])
        self.assertTrue(got["url_echoes_requested_id"])

    def test_top_level_url_without_expected_path_is_a_leak(self) -> None:
        doc = {"statusCode": 404, "url": f"/api/operator/memories/{self.MEM}"}
        got = rules.leak_scan(doc, self.identifiers())
        self.assertTrue(got["leak"])
        self.assertIn("memory_id", got["hits"])

    def test_top_level_url_mismatch_with_expected_path_is_a_leak(self) -> None:
        doc = {"statusCode": 404, "url": f"/api/operator/memories/{self.MEM}"}
        got = rules.leak_scan(
            doc, self.identifiers(), "/api/operator/memories/other"
        )
        self.assertTrue(got["leak"])
        self.assertIn("memory_id", got["hits"])

    def test_nested_data_url_memory_id_is_a_leak(self) -> None:
        doc = {"statusCode": 404, "url": "/api/operator/memories", "data": {"url": f"/x/{self.MEM}"}}
        got = rules.leak_scan(doc, self.identifiers())
        self.assertTrue(got["leak"])
        self.assertIn("memory_id", got["hits"])

    def test_org_id_anywhere_is_a_leak_even_in_the_echo(self) -> None:
        doc = {"url": f"/api/operator/memories/{self.ORG}"}
        got = rules.leak_scan(
            doc, self.identifiers(), f"/api/operator/memories/{self.ORG}"
        )
        self.assertTrue(got["leak"])
        self.assertIn("org_id", got["hits"])

    def test_agent_id_in_a_list_is_a_leak(self) -> None:
        doc = {"items": [{"agent_id": self.AGENT}]}
        self.assertTrue(
            rules.leak_scan(
                doc, self.identifiers(), f"/api/operator/memories/{self.MEM}"
            )["leak"]
        )

    def test_identifier_in_a_json_key_is_a_leak(self) -> None:
        doc = {"data": {self.ORG: "redacted"}}
        got = rules.leak_scan(doc, self.identifiers(), f"/api/operator/memories/{self.MEM}")
        self.assertTrue(got["leak"])
        self.assertIn("org_id", got["hits"])

    def test_identifier_only_in_top_level_key_is_a_leak(self) -> None:
        doc = {self.MEM: "redacted"}
        got = rules.leak_scan(doc, self.identifiers(), f"/api/operator/memories/{self.MEM}")
        self.assertTrue(got["leak"])
        self.assertIn("memory_id", got["hits"])

    def test_nested_url_key_and_value_still_leak(self) -> None:
        expected = f"/api/operator/memories/{self.MEM}"
        doc = {"url": expected, "data": {"url": expected, self.AGENT: "x"}}
        got = rules.leak_scan(doc, self.identifiers(), expected)
        self.assertTrue(got["leak"])
        self.assertIn("memory_id", got["hits"])
        self.assertIn("agent_id", got["hits"])

    def test_empty_body_is_clean(self) -> None:
        self.assertFalse(
            rules.leak_scan(
                {}, self.identifiers(), f"/api/operator/memories/{self.MEM}"
            )["leak"]
        )


class ApplicationPlaneBytesTest(unittest.TestCase):
    """#25: a partial cgroup sample must not be summed as the full plane."""

    def test_complete_sample_excludes_tei(self) -> None:
        self.assertEqual(
            rules.application_plane_bytes({"a": 10, "b": 20, "tei": 100}, True), 30
        )

    def test_incomplete_sample_is_unknown(self) -> None:
        self.assertIsNone(rules.application_plane_bytes({"a": 10}, False))

    def test_complete_empty_sample_is_zero(self) -> None:
        self.assertEqual(rules.application_plane_bytes({}, True), 0)


if __name__ == "__main__":
    unittest.main()
