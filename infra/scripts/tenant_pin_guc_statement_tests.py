#!/usr/bin/env python3
"""GUC statement-starter and standalone SET regression tests."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinGucStatementTests(FixtureCase):
    def test_guc_statement_starters_and_quoted_values_are_writes(self) -> None:
        functions = (
            "WriteCreateAsSelectShape",
            "WriteCreateTempAsSelectShape",
            "WriteCreateUnloggedAsSelectShape",
            "WriteCreateIfNotExistsSelectShape",
            "WriteCopyQueryStdoutShape",
            "WriteCopyQueryFileShape",
            "WriteCopyQueryProgramShape",
            "WritePrepareSelectShape",
            "WritePrepareTypesSelectShape",
            "WriteDeclareCursorShape",
            "WriteDeclareScrollCursorShape",
            "WriteTripleParenShape",
            "WriteQuotedBraceValueShape",
            "WriteQuotedPercentValueShape",
            "WriteQuotedEstringPercentValueShape",
            "WriteQuotedDollarValueShape",
            "WriteQuotedEscapedQuoteValueShape",
            "WriteQuotedIdentifierBraceShape",
            "WriteQuotedValueCommentMarkerShape",
            "WriteCopyOptionsShape",
            "WriteCopyOptionsHeaderShape",
            "WriteCopyLegacyOptionsShape",
            "WriteCopyTrailingSemicolonShape",
            "WriteCopyLaterStatementShape",
            "WriteCopyLaterResetShape",
            "WriteCopyDoubleParenShape",
            "WriteCopyCteAliasShape",
            "WriteCreateParenSelectShape",
            "WriteCreateDoubleParenSelectShape",
            "WritePrepareParenSelectShape",
            "WriteDeclareParenCursorShape",
            "WriteCopyEstringDelimiterOptionsShape",
            "WriteCopyEstringDelimiterLegacyShape",
            "WriteEstringProjectionTailShape",
        )
        result = self.assert_fixture(
            "GUC_STATEMENT_STARTER_SHAPES_UNPINNED",
            1,
            functions=functions,
            messages=(WRITE_MESSAGE,),
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )

    def test_guc_statement_starter_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture("GUC_STATEMENT_STARTER_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_standalone_set_value_shapes_are_writes(self) -> None:
        functions = (
            "WriteStandaloneSetBareErrorShape",
            "WriteStandaloneSetLocalBareErrorShape",
            "WriteStandaloneSetSessionBareErrorShape",
            "WriteStandaloneSetDefaultShape",
            "WriteStandaloneSetNumberShape",
            "WriteStandaloneSetSignedNumberShape",
            "WriteStandaloneSetBindShape",
            "WriteStandaloneSetQuotedBraceShape",
            "WriteStandaloneSetQuotedPercentShape",
        )
        result = self.assert_fixture(
            "GUC_STANDALONE_SET_VALUE_SHAPES_UNPINNED",
            1,
            functions=functions,
            messages=(WRITE_MESSAGE,),
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )

    def test_guc_standalone_set_value_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture("GUC_STANDALONE_SET_VALUE_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
