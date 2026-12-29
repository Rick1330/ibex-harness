#!/usr/bin/env python3
"""GUC-write and tail-parser core regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, WRITE_MESSAGE


class TenantPinGucTests(FixtureCase):
    def test_guc_write_spellings_and_comment_values_are_detected(self) -> None:
        self.assert_fixture(
            "GUC_WRITE_SHAPES_UNPINNED", 1,
            functions=(
                "WriteUpperShape",
                "WriteSpaceShape",
                "WriteSchemaShape",
                "WriteBareShape",
                "WriteBareSchemaShape",
                "WriteCteShape",
                "WriteValuesShape",
                "WriteStringCommentShape",
                "WriteStringLineCommentShape",
                "WriteAfterEstringShape",
                "WriteAfterEstringBlockShape",
                "WriteAfterDollarBlockShape",
                "WriteAfterNestedCommentShape",
                "WriteMaterializedCteShape",
                "WriteNotMaterializedCteShape",
                "WriteQuotedCteShape",
                "WriteNumericListShape",
                "WriteCountListShape",
                "WriteDistinctShape",
                "WriteSetLocalShape",
                "WriteCastShape",
                "WriteParenExprShape",
                "WriteCoalesceShape",
                "WriteAliasNoAsShape",
                "WriteDollarIdentifierShape",
                "WriteTaggedDollarIdentifierShape",
                "WriteQuotedFunctionShape",
                "WriteQuotedFunctionSchemaShape",
                "WriteQuotedBothSchemaShape",
                "WriteQuotedSchemaShape",
                "WriteEstringGucShape",
                "WriteLowerEstringGucShape",
                "WriteUstringGucShape",
                "WriteLowerUstringGucShape",
                "WriteLeadingSemicolonSelectShape",
                "WriteLeadingSemicolonBareShape",
                "WriteLeadingSemicolonTailShape",
                "WriteAfterRejectedQuotedCandidateShape",
                "WriteUpdateNestedShape",
                "WriteInsertNestedShape",
                "WriteInsertValuesNestedShape",
                "WriteInsertSelectNestedShape",
                "WriteDeleteNestedShape",
                "WriteExplainSelectNestedShape",
                "WriteExplainAnalyzeSelectNestedShape",
                "WriteExplainVerboseSelectNestedShape",
                "WriteExplainParenNestedShape",
                "WriteParenSelectNestedShape",
                "WriteLeadingSemicolonParenShape",
                "WriteDoubleParenSelectNestedShape",
                "WriteUpdateSemicolonNestedShape",
                "WriteDeleteSemicolonNestedShape",
                "WriteInsertSemicolonNestedShape",
                "WriteExplainParenAnalyzeNestedShape",
                "WriteExplainParenBuffersNestedShape",
                "WriteExplainParenUpdateNestedShape",
                "WriteCommentLineFormatNestedShape",
                "WriteCommentLineBraceNestedShape",
                "WriteCommentBlockPercentNestedShape",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_expression_tails_are_detected(self) -> None:
        self.assert_fixture(
            "GUC_EXPRESSION_TAILS_UNPINNED", 1,
            functions=(
                "WriteConcatTailShape",
                "WriteQuotedAliasShape",
                "WriteIsNotNullShape",
                "WriteCaseTailShape",
                "WriteConstConcatTailShape",
                "WriteAliasSemicolonShape",
                "WriteAliasCommaShape",
                "WriteAliasNewlineShape",
                "WriteCteAliasShape",
                "WriteQuotedCastTailShape",
                "WriteConstQuotedCastTailShape",
                "WriteConstAliasSemicolonShape",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_text_inside_quoted_values_and_identifiers_is_not_a_write(self) -> None:
        result = self.assert_fixture("QUOTED_GUC_TEXT_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_pinned_guc_write_spellings_and_comment_values_pass(self) -> None:
        self.assert_fixture("GUC_WRITE_PINNED_SHAPES_CLEAN", 0)
