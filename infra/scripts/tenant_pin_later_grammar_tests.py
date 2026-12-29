#!/usr/bin/env python3
"""Bounded later-statement grammar regression tests."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinLaterGrammarTests(FixtureCase):
    def test_guc_later_small_grammar_shapes_are_writes(self) -> None:
        functions = (
            "WriteResetLocalParameterTail",
            "WriteResetSessionParameterTail",
            "WriteResetLocalQualifiedParameterTail",
            "WriteSetTimeZoneIntervalTail",
            "WriteSetTimeZoneNegativeTail",
            "WriteSetTimeZoneNumberTail",
            "WriteSetUnqualifiedToTail",
            "WriteSetUnqualifiedStringToTail",
            "WriteExplainOptionsSelectTail",
            "WriteExplainOptionValueTail",
            "WriteAnalyzeMultiTargetTail",
            "WriteAnalyzeMultiTargetColumnsTail",
            "WriteInsertConflictUpdateWhereTail",
            "WriteInsertConflictUpdateWhereReturningTail",
            "WriteSetTimeZoneIntervalFieldTail",
            "WriteSetTimeZoneIntervalPairTail",
            "WriteSetTimeZoneSignedIntervalTail",
            "WriteExplainSerializeBinaryTail",
            "WriteExplainBooleanValuesTail",
            "WriteSetClientMessagesErrorTail",
            "WriteSetLogMinMessagesErrorTail",
            "WriteSetSearchPathErrorTail",
            "WriteSetEstringValueTail",
        )
        result = self.assert_fixture(
            "GUC_LATER_SMALL_GRAMMAR_SHAPES_UNPINNED",
            1,
            functions=functions,
            messages=(WRITE_MESSAGE,),
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )

    def test_guc_later_small_grammar_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture("GUC_LATER_SMALL_GRAMMAR_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_known_limit_shapes_remain_clean(self) -> None:
        result = self.assert_fixture("GUC_KNOWN_LIMIT_SHAPES_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
