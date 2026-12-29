#!/usr/bin/env python3
"""Later-statement regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE


class TenantPinLaterTests(FixtureCase):
    def test_guc_later_statement_valid_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_LATER_STATEMENT_SHAPES_UNPINNED", 1,
            functions=(
                "WriteParenSemicolonTail",
                "WriteCallTail",
                "WriteSetRoleTail",
                "WriteSetTimeZoneTail",
                "WriteSetTransactionTail",
                "WriteResetTimeZoneTail",
                "WriteLockTail",
                "WriteTruncateCascadeTail",
                "WritePrepareTransactionTail",
                "WriteTableStarTail",
                "WriteInsertTail",
                "WriteDeleteTail",
                "WriteWithTail",
                "WriteValuesTail",
                "WriteCopyTail",
                "WriteDoTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_later_statement_review_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_LATER_STATEMENT_REVIEW_VALID_UNPINNED", 1,
            functions=(
                "WriteExplainTail",
                "WriteAnalyzeTail",
                "WriteInsertReturningTail",
                "WriteInsertConflictTail",
                "WriteDeleteUsingTail",
                "WriteWithUpdateTail",
                "WriteSetSessionRoleTail",
                "WriteSetSessionTimeZoneTail",
                "WriteSetSearchPathTail",
                "WriteSetNegativeTail",
                "WriteLockNowaitTail",
                "WriteCopyColumnsTail",
                "WriteCommitWorkChainTail",
                "WriteDoLanguageTail",
                "WriteBeginModesTail",
                "WriteDeleteUsingJoinTail",
                "WriteDeleteUsingSubqueryTail",
                "WriteInsertSelectConflictTail",
                "WriteInsertParenSelectTail",
                "WriteSetMultiValueTail",
                "WriteSetMultiAssignTail",
                "WriteSetConstraintsTail",
                "WriteSetSnapshotTail",
                "WriteCopyFromStdinTail",
                "WriteDeleteUsingGroupTail",
                "WriteInsertParenValuesTail",
                "WriteInsertParenTableTail",
                "WriteInsertConstraintConflictTail",
                "WriteInsertReturningAliasTail",
                "WriteUpdateReturningAliasTail",
                "WriteSetClientMessagesTail",
                "WriteSetNamesTail",
                "WriteStartTransactionTail",
                "WriteEndTail",
                "WriteAbortTail",
                "WriteResetSessionAuthTail",
                "WritePrepareTypesTail",
                "WriteReturningQualifiedStarTail",
                "WriteUpdateQualifiedStarTail",
                "WriteDeleteQualifiedStarTail",
                "WriteInsertSelectStarTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_later_statement_review_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture(
            "GUC_LATER_STATEMENT_REVIEW_PROSE_UNPINNED", 1,
            functions=(
                "TailSetTransactionProse",
                "TailSessionCharacteristicsProse",
                "TailLockInProse",
                "TailMergeProse",
                "TailBeginProse",
                "TailUpdateMissingEqualsProse",
                "TailDeleteWhereAliasProse",
                "TailExplainProse",
                "TailResetSessionProse",
                "TailResetLocalProse",
                "TailCopyWrongStdinProse",
                "TailCopyWrongStdoutProse",
                "TailSetConstraintsProse",
                "TailLockNowaitProse",
                "TailUsingAliasTableProse",
                "TailDeleteAliasKeywordProse",
                "TailSetNamesProse",
                "TailConstraintsNotProse",
                "TailReturningStarAliasProse",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_later_statement_merge_and_cte_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_LATER_STATEMENT_MERGE_AND_CTE_UNPINNED", 1,
            functions=(
                "WriteMergeTail",
                "WriteMergeUpdateSetTail",
                "WriteMergeUpdateSetConfigTail",
                "WriteMergeInsertTail",
                "WriteMergeInsertByTargetTail",
                "WriteMergeDeleteTail",
                "WriteMergeBySourceDeleteTail",
                "WriteMergeConditionTail",
                "WriteMergeReturningTail",
                "WriteMergeUsingSubqueryTail",
                "WriteMergeUsingQueryAliasColumnsTail",
                "WriteWithThenMergeTail",
                "WriteExplainMergeTail",
                "WriteExplainAnalyzeMergeTail",
                "WritePrepareAsMergeTail",
                "WriteWithUpdateDataModifyingTail",
                "WriteWithInsertDataModifyingTail",
                "WriteWithDeleteDataModifyingTail",
                "WriteWithMergeDataModifyingTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_merge_starter_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_MERGE_STARTER_UNPINNED", 1,
            functions=(
                "MergeUpdateSetConfigStarter",
                "MergeInsertSetConfigStarter",
                "MergeOnSetConfigStarter",
                "MergeConditionSetConfigStarter",
                "ExplainMergeSetConfigStarter",
                "ExplainAnalyzeMergeSetConfigStarter",
                "PrepareAsMergeSetConfigStarter",
                "WithThenMergeSetConfigStarter",
                "WithCteMergeBodySetConfigStarter",
                "WithThenUpdateSetConfigStarter",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_merge_deep_shapes_do_not_crash(self) -> None:
        result = self.assert_fixture(
            "GUC_MERGE_DEEP_SHAPES_UNPINNED", 1,
            functions=("MergeDeepParenStarter", "MergeManyRowsStarter"),
            messages=(WRITE_MESSAGE,),
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("RecursionError", result.stderr)
        self.assertEqual(result.stderr.count(WRITE_MESSAGE), 2)

    def test_guc_with_deep_cte_shapes_do_not_crash(self) -> None:
        unpinned = self.assert_fixture(
            "GUC_WITH_DEEP_CTE_SELECT_UNPINNED", 1,
            functions=("WithDeepCteSelectSetConfig",),
            messages=(WRITE_MESSAGE,),
        )
        self.assertNotIn("Traceback", unpinned.stderr)
        self.assertNotIn("RecursionError", unpinned.stderr)
        merge_body = self.assert_fixture(
            "GUC_WITH_DEEP_CTE_MERGE_UNPINNED", 1,
            functions=("WithDeepCteMergeSetConfig",),
            messages=(WRITE_MESSAGE,),
        )
        self.assertNotIn("Traceback", merge_body.stderr)
        self.assertNotIn("RecursionError", merge_body.stderr)
        pinned = self.assert_fixture("GUC_WITH_DEEP_CTE_PINNED_CLEAN", 0)
        self.assertNotIn("Traceback", pinned.stderr)
        self.assertNotIn("RecursionError", pinned.stderr)

    def test_guc_later_statement_merge_and_cte_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture(
            "GUC_LATER_STATEMENT_MERGE_AND_CTE_PROSE_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_copy_merge_shapes_are_writes(self) -> None:
        result = self.assert_fixture(
            "GUC_COPY_MERGE_UNPINNED", 1,
            functions=("WriteCopyMergeUpdateSetTail", "WriteCopyMergeOnSetConfigTail"),
            messages=(WRITE_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(WRITE_MESSAGE), 2)

    def test_guc_copy_merge_pinned_and_prose_controls(self) -> None:
        clean = self.assert_fixture("GUC_COPY_MERGE_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, clean.stderr)
        prose = self.assert_fixture("GUC_COPY_MERGE_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, prose.stderr)

    def test_guc_wrapper_array_expressions_are_writes(self) -> None:
        result = self.assert_fixture(
            "GUC_WRAPPER_ARRAY_EXPRESSIONS_UNPINNED", 1,
            functions=(
                "WriteExplainArrayExpression",
                "WritePrepareArrayExpression",
                "WriteWithCteArrayExpression",
                "WriteWithLeadingArrayExpression",
                "WriteExplainSimpleExpression",
            ),
            messages=(WRITE_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(WRITE_MESSAGE), 5)
        pinned = self.assert_fixture("GUC_WRAPPER_ARRAY_EXPRESSIONS_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, pinned.stderr)

    def test_guc_merge_deep_malformed_shapes_and_controls(self) -> None:
        deep = self.assert_fixture(
            "GUC_MERGE_DEEP_MALFORMED_UNPINNED", 1,
            functions=("DeepMalformedPinRead", "DeepMalformedWrite"),
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )
        self.assertNotIn("Traceback", deep.stderr)
        self.assertNotIn("RecursionError", deep.stderr)
        shallow = self.assert_fixture(
            "GUC_MERGE_SHALLOW_MALFORMED_CONTROLS_UNPINNED", 1,
            functions=("ShallowMalformedPinRead", "ShallowMalformedWrite"),
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )
        self.assertIn("ShallowMalformedPinRead reads or writes", shallow.stderr)
        self.assertNotIn("ShallowMalformedPinRead writes app.current_org_id", shallow.stderr)
        self.assertNotIn("Traceback", shallow.stderr)

    def test_guc_later_statement_create_declare_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_LATER_STATEMENT_CREATE_DECLARE_UNPINNED", 1,
            functions=(
                "WriteCreateAsSelectTail",
                "WriteCreateAsParenSelectTail",
                "WriteCreateAsTableTail",
                "WriteDeclareCursorTail",
                "WriteDeclareCursorParenTail",
                "WriteDeclareHoldTableTail",
                "WriteCreateAsGroupedTableTail",
                "WriteCreateAsDoubleGroupedTableTail",
                "WriteCreateAsGroupedValuesTail",
                "WriteDeclareGroupedTableTail",
                "WriteDeclareGroupedValuesTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_later_statement_create_declare_prose_is_not_evidence(self) -> None:
        result = self.assert_fixture(
            "GUC_LATER_STATEMENT_CREATE_DECLARE_PROSE_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
