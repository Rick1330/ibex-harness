#!/usr/bin/env python3
"""GUC-write and tail-parser regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard


class TenantPinGucTests(FixtureCase):
    def test_pin_words_in_const_values_are_not_a_pin(self) -> None:
        self.assert_fixture(
            "CONST_PIN_BYPASS_UNPINNED", 1,
            functions=(
                "ReadSneakyConst",
                "WriteSneakyOrgValue",
                "WriteSneakyRoleValue",
                "ReadAfterRoleResetConst",
                "ReadAfterConcatRoleConst",
                "ReadBesideIndexedFormatShape",
                "ReadBesideNulShape",
                "ReadSharedLineConstShape",
                "ReadInlineGroupedConstShape",
                "ReadAfterPackageVarReassignShape",
            ),
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )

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

    def test_operator_tails_with_trailing_prose_are_not_guc_writes(self) -> None:
        result = self.assert_fixture("GUC_PROSE_TAILS_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_nested_statement_prose_is_not_a_guc_write(self) -> None:
        result = self.assert_fixture("GUC_NESTED_STATEMENT_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_pinned_guc_write_spellings_and_comment_values_pass(self) -> None:
        self.assert_fixture("GUC_WRITE_PINNED_SHAPES_CLEAN", 0)

    def test_qualified_clause_names_do_not_hide_joins(self) -> None:
        self.assert_fixture(
            "QUALIFIED_CLAUSE_JOIN_UNPINNED", 1,
            functions=(
                "ReadQualifiedClauseJoinShape",
                "ReadQualifiedOnClauseJoinShape",
                "ReadQualifiedSchemaJoinShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_deeply_nested_tail_write_fails_closed(self) -> None:
        tails = (
            "SELECT set_config('app.current_org_id', 'acme', true) + "
            + "(" * 1500 + "1" + ")" * 1500,
            "SELECT set_config('app.current_org_id', 'acme', true) || "
            + "(" * 1500 + "''" + ")" * 1500,
        )
        body = "\n".join(
            f"""
    func DeepTailShape{index}(ctx context.Context, db *sql.DB) error {{
        _, err := db.ExecContext(ctx, `{sql}`)
        return err
    }}
"""
            for index, sql in enumerate(tails)
        )
        source = go(GO_PACKAGE, SQL_IMPORTS, body)
        result = run_guard(source, timeout=10)
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("DeepTailShape0", result.stderr)
        self.assertIn("DeepTailShape1", result.stderr)
        self.assertIn(WRITE_MESSAGE, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_exhausted_tail_is_write_evidence_but_not_pin_evidence(self) -> None:
        role_sql = "SET LOCAL ROLE ibex_app"
        read_sql = "SELECT id FROM ibex_core.agents"
        sql = (
            "SELECT set_config('app.current_org_id', 'acme', true) || "
            + "(" * 1500 + "''" + ")" * 1500
            + " was ignored"
        )
        source = go(GO_PACKAGE, SQL_IMPORTS, f"""
    func ExhaustedTailPinBypass(ctx context.Context, tx *sql.Tx) error {{
        if _, err := tx.ExecContext(ctx, `{role_sql}`); err != nil {{
            return err
        }}
        if _, err := tx.ExecContext(ctx, `{sql}`); err != nil {{
            return err
        }}
        _, err := tx.QueryContext(ctx, `{read_sql}`)
        return err
    }}
""")
        result = run_guard(source, timeout=10)
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(READ_MESSAGE, result.stderr)
        self.assertIn(WRITE_MESSAGE, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_comma_literal_statement_does_not_backtrack_catastrophically(self) -> None:
        sql = (
            "SELECT " + ", ".join(["'a'"] * 500)
            + ", set_config('app.current_org_id', 'acme', true) was ignored"
        )
        source = go(GO_PACKAGE, SQL_IMPORTS, f"""
    func CommaLiteralShape(ctx context.Context, db *sql.DB) error {{
        msg := `{sql}`
        _ = msg
        return nil
    }}
""")
        result = run_guard(source, timeout=5)
        self.assertEqual(result.returncode, 0, report(result))

    def test_guc_prose_before_call_is_not_pin_credit(self) -> None:
        result = self.assert_fixture(
            "GUC_PROSE_PREFIX_UNPINNED", 1,
            functions=(
                "ProseBeforeSetConfig",
                "ProseBeforeSetConfigFrom",
                "ProseBeforeSetConfigCase",
                "ProseBeforeSetConfigCaseWord",
                "ProseBeforeSetConfigCaseElse",
                "ProseBeforeSetConfigWhereNot",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_valid_clause_prefixes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_PREFIX_SQL_SHAPES_UNPINNED", 1,
            functions=("WriteOrderByPrefix", "WriteJoinOnPrefix", "WriteDistinctOnPrefix"),
            messages=(WRITE_MESSAGE,),
        )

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

    def test_guc_boolean_predicate_prefixes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_PREFIX_BOOLEAN_UNPINNED", 1,
            functions=("WriteWhereAndPrefix", "WriteWhereNotPrefix"),
            messages=(WRITE_MESSAGE,),
        )
        self.assert_fixture("GUC_PREFIX_BOOLEAN_PINNED_CLEAN", 0)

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

    def test_guc_operator_prose_after_alias_or_clause_is_not_evidence(self) -> None:
        result = self.assert_fixture(
            "GUC_TAIL_OPERATOR_PROSE_UNPINNED", 1,
            functions=(
                "TailAliasAndProse",
                "TailFromAndProse",
                "TailLimitAndProse",
                "TailAsAndProse",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_guc_review_regression_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_REVIEW_REGRESSIONS_UNPINNED", 1,
            functions=(
                "WriteIsNullPrefix",
                "WriteLikePrefix",
                "WriteBetweenPrefix",
                "WriteInPrefix",
                "WriteOrderCollateTail",
                "WriteOrderUsingTail",
                "WriteGroupingSetsTail",
                "WriteCastTail",
                "WriteBindParamTail",
                "WriteCommaAliasTail",
                "WriteParenCastTail",
                "WriteParenOperatorTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_valid_clause_prefixes_before_call_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_VALID_PREFIX_SHAPES_UNPINNED", 1,
            functions=(
                "WriteWindowPrefix",
                "WriteGroupingSetsPrefix",
                "WriteIsDistinctPrefix",
                "WriteTableSamplePrefix",
                "WriteCollatePrefix",
                "WriteBareAliasPrefix",
                "WriteMultiBareAliasPrefix",
                "WriteTableAliasPrefix",
                "WriteWindowAliasPrefix",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_tail_semicolon_and_bare_alias_shapes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_TAIL_ALIAS_AND_SEMICOLON_UNPINNED", 1,
            functions=(
                "WriteSemicolonTail",
                "WriteSemicolonMultiTail",
                "WriteSemicolonUpdateTail",
                "WriteCommaBareAliasTail",
                "WriteCommaBareAliasMultiTail",
                "WriteCommaBareAliasBetweenTail",
            ),
            messages=(WRITE_MESSAGE,),
        )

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

    def test_deep_case_prefix_does_not_crash_the_guard(self) -> None:
        nested = "(" * 1500 + "1" + ")" * 1500
        source = go(
            GO_PACKAGE,
            SQL_IMPORTS,
            f"""
    func DeepCasePrefix(ctx context.Context, db *sql.DB) error {{
        _, err := db.ExecContext(ctx, `SELECT CASE {nested} WHEN set_config('app.current_org_id', 'acme', true) THEN 1 END`)
        return err
    }}
""",
        )
        result = run_guard(source, timeout=10)
        self.assertNotIn("Traceback", result.stderr, report(result))
        self.assertEqual(result.returncode, 0, report(result))

    def test_guc_prose_prefix_only_is_clean(self) -> None:
        self.assert_fixture("GUC_PROSE_PREFIX_ONLY_CLEAN", 0)
