#!/usr/bin/env python3
"""GUC-write tail-shape and prose regression tests."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE


class TenantPinGucTailTests(FixtureCase):
    def test_operator_tails_with_trailing_prose_are_not_guc_writes(self) -> None:
        result = self.assert_fixture("GUC_PROSE_TAILS_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_nested_statement_prose_is_not_a_guc_write(self) -> None:
        result = self.assert_fixture("GUC_NESTED_STATEMENT_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_tail_prose_is_not_pin_or_write_evidence(self) -> None:
        result = self.assert_fixture(
            "GUC_TAIL_PROSE_UNPINNED", 1,
            functions=(
                "TailSemicolonProse",
                "TailClauseProse",
                "TailParenProse",
                "TailWhereProse",
                "TailWhereShortProse",
                "TailOrderAliasProse",
                "TailWindowFrameProse",
                "TailCommaAliasProse",
                "TailSemicolonInvalidUpdateProse",
                "TailSemicolonInvalidDeleteProse",
                "TailSemicolonUpdateSetProse",
                "TailSemicolonCopyProse",
                "TailSemicolonDeleteFromProse",
                "TailSemicolonCommitProse",
                "TailSemicolonValuesProse",
                "TailSemicolonCallProse",
                "TailSemicolonDoProse",
                "TailSemicolonSetProse",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_valid_tail_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_TAIL_VALID_SHAPES_UNPINNED", 1,
            functions=(
                "WriteOrderDescTail",
                "WriteOrderNullsTail",
                "WriteGroupHavingTail",
                "WriteForUpdateTail",
                "WriteWindowTail",
                "WriteSubqueryFromTail",
                "WriteExistsTail",
                "WriteInSubqueryTail",
                "WriteReturningStarTail",
                "WriteOnlyTail",
                "WriteTimezoneCastTail",
                "WriteMultiClauseTail",
                "WriteWindowOrderTail",
                "WriteWindowPartitionTail",
                "WriteOrderMultiTail",
                "WriteOrderNullsMultiTail",
                "WriteWhereUnaryNotTail",
                "WriteWhereNotExistsTail",
                "WriteWhereAndNotTail",
                "WriteCteFromTail",
                "WriteCteInTail",
                "WriteTimestampModifierTail",
                "WriteDoublePrecisionTail",
                "WriteWindowRowsFrameTail",
                "WriteWindowRangeFrameTail",
                "WriteWindowGroupsFrameTail",
            ),
            messages=(WRITE_MESSAGE,),
        )
