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

    def test_guc_later_statement_unsupported_shapes_are_not_credited(self) -> None:
        # Documented false-negative boundary in check-tenant-pin.py known limits.
        self.assert_fixture("GUC_LATER_STATEMENT_UNSUPPORTED_CLEAN", 0)
