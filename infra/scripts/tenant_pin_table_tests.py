#!/usr/bin/env python3
"""Table-reference regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE
from tenant_pin_table_fixtures import TABLE_FIXTURES
from tenant_pin_testkit import run_guard

AGENTS_TABLE = "ibex_core.agents"
BILLING_TABLE = "ibex_billing.budget_periods"


class TenantPinTableTests(FixtureCase):
    def test_qualified_table_shapes_are_tenant_references(self) -> None:
        cases = (
            ("FROM_ONLY_READ_UNPINNED", "ReadOnlyShape", AGENTS_TABLE),
            ("QUOTED_TENANT_READ_UNPINNED", "ReadQuotedShape", AGENTS_TABLE),
            ("ESCAPED_QUOTED_TENANT_READ_UNPINNED", "ReadEscapedQuotedShape", AGENTS_TABLE),
            ("BILLING_TENANT_READ_UNPINNED", "ReadBillingShape", BILLING_TABLE),
            ("BILLING_TENANT_WRITE_UNPINNED", "UpdateBillingShape", BILLING_TABLE),
            ("TRUNCATE_ONLY_WRITE_UNPINNED", "TruncateShape", AGENTS_TABLE),
            ("MULTI_TABLE_TRUNCATE_UNPINNED", "TruncateMultiShape", BILLING_TABLE),
            ("UPDATE_ONLY_WRITE_UNPINNED", "UpdateOnlyShape", AGENTS_TABLE),
            ("DELETE_FROM_ONLY_WRITE_UNPINNED", "DeleteFromOnlyShape", AGENTS_TABLE),
        )
        for fixture, function, table in cases:
            with self.subTest(fixture=fixture):
                self.assert_fixture(
                    fixture, 1,
                    functions=(function,),
                    messages=(f"reads or writes {table}",),
                )

    def test_shaped_tenant_references_behind_a_pin_pass(self) -> None:
        self.assert_fixture("SHAPED_TENANT_REFERENCES_PINNED", 0)

    def test_parenthesized_only_shapes_are_tenant_references(self) -> None:
        self.assert_fixture(
            "PAREN_ONLY_SHAPES_UNPINNED", 1,
            functions=(
                "ReadParenOnlyShape",
                "UpdateParenOnlyShape",
                "TruncateParenOnlyShape",
                "TruncateParenMixedShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_uppercase_sql_reports_canonical_lowercase_names(self) -> None:
        self.assert_fixture(
            "UPPERCASE_TENANT_READ_UNPINNED", 1,
            functions=("ReadUpperShape",),
            messages=(READ_MESSAGE,),
        )

    def test_non_tenant_schema_suffix_is_not_reported(self) -> None:
        self.assert_fixture("NON_TENANT_SCHEMA_TRUNCATE_PINNED", 0)

    def test_truncate_edge_targets_are_tenant_references(self) -> None:
        self.assert_fixture(
            "TRUNCATE_EDGE_TARGETS_UNPINNED", 1,
            functions=(
                "TruncateQuotedTargetShape",
                "TruncateHyphenSchemaShape",
                "TruncateStarShape",
                "TruncateCatalogShape",
                "TruncateParenCatalogShape",
                "TruncateQuotedTenantShape",
                "TruncateDotWhitespaceShape",
                "TruncateCatalogDotWhitespaceShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_comma_from_lists_and_catalog_qualified_names_are_tenant_references(self) -> None:
        self.assert_fixture(
            "COMMA_AND_CATALOG_SHAPES_UNPINNED", 1,
            functions=(
                "ReadCommaFromListShape",
                "ReadDeleteColumnCommaShape",
                "ReadCatalogShape",
                "ReadQuotedCatalogShape",
                "UpdateCatalogShape",
                "DeleteCatalogShape",
                "InsertCatalogShape",
                "MergeCatalogShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_nested_select_comma_from_list_is_detected(self) -> None:
        self.assert_fixture(
            "NESTED_SELECT_FROM_LIST_UNPINNED", 1,
            functions=("ReadNestedFromListShape",),
            messages=(READ_MESSAGE,),
        )

    def test_adjacent_quoted_and_only_tokens_are_tenant_references(self) -> None:
        self.assert_fixture(
            "ADJACENT_TOKEN_SHAPES_UNPINNED", 1,
            functions=(
                "ReadAdjacentQuotedShape",
                "JoinAdjacentQuotedShape",
                "ReadOnlyAdjacentShape",
                "UpdateOnlyAdjacentShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_non_from_comma_and_prose_are_not_tenant_references(self) -> None:
        self.assert_fixture("NON_FROM_COMMA_AND_PROSE_CLEAN", 0)

    def test_commented_out_and_after_comment_tenant_tables(self) -> None:
        self.assert_fixture(
            "COMMENTED_TENANT_TABLE_UNPINNED", 1,
            functions=("ReadCommentBeforeTableShape", "ReadLineCommentBeforeTableShape"),
            messages=(READ_MESSAGE,),
        )

    def test_standard_string_with_trailing_backslash_does_not_hide_read(self) -> None:
        self.assert_fixture(
            "STRING_LITERAL_ESCAPE_UNPINNED", 1,
            functions=("ReadAfterBackslashStringShape",),
            messages=(READ_MESSAGE,),
        )

    def test_e_string_literal_is_opaque(self) -> None:
        self.assert_fixture("E_STRING_LITERAL_CLEAN", 0)

    def test_dollar_quoted_strings_are_opaque(self) -> None:
        self.assert_fixture(
            "DOLLAR_QUOTED_APOSTROPHE_READ_UNPINNED", 1,
            functions=("ReadAfterDollarQuoteShape",),
            messages=(READ_MESSAGE,),
        )
        self.assert_fixture("DOLLAR_QUOTED_CONTENT_CLEAN", 0)

    def test_nested_block_comments_are_opaque(self) -> None:
        self.assert_fixture(
            "NESTED_BLOCK_COMMENT_READ_UNPINNED", 1,
            functions=("ReadAfterNestedCommentShape",),
            messages=(READ_MESSAGE,),
        )

    def test_other_table_bearing_commands_are_tenant_references(self) -> None:
        self.assert_fixture(
            "OTHER_TABLE_COMMANDS_UNPINNED", 1,
            functions=(
                "DeleteUsingShape",
                "DeleteOnlyUsingShape",
                "DeleteCommaUsingShape",
                "DeleteParenUsingShape",
                "DeleteSubqueryUsingShape",
                "MergeUsingShape",
                "CopyToShape",
                "CopyFromShape",
                "TableCommandShape",
                "LockTableShape",
                "TableUnionShape",
                "TableCteShape",
                "SemicolonTruncateShape",
                "SemicolonLockShape",
                "TableParenShape",
                "TableUnionDistinctShape",
                "TableExceptShape",
                "TableIntersectShape",
                "TableSemicolonShape",
                "TableUnionPlainShape",
                "UpdateCteShape",
                "UpdateDataModifyingCteShape",
                "ExplainUpdateShape",
                "UpdateOnlyCteShape",
                "UpdateRecursiveCteSearchShape",
                "UpdateRecursiveCteCycleShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_go_escaped_newline_does_not_hide_tenant_reference(self) -> None:
        self.assert_fixture(
            "GO_ESCAPED_NEWLINE_UNPINNED", 1,
            functions=("ReadEscapedNewlineCommentShape", "ReadEscapedNewlineBeforeFromShape"),
            messages=(READ_MESSAGE,),
        )

    def test_quoted_mixed_case_table_keeps_its_spelling(self) -> None:
        self.assert_fixture(
            "QUOTED_TABLE_CASE_UNPINNED", 1,
            functions=("ReadQuotedMixedCaseTableShape",),
            messages=("reads or writes ibex_core.Agents",),
        )

    def test_go_rune_literal_does_not_desync_sql_literals(self) -> None:
        self.assert_fixture(
            "GO_RUNE_LITERAL_UNPINNED", 1,
            functions=(
                "ReadAfterDoubleRuneShape",
                "ReadAfterBacktickRuneShape",
                "ReadAfterRuneEscapesShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_non_ascii_struct_tx_exemption(self) -> None:
        self.assert_fixture("NON_ASCII_STRUCT_TX_CLEAN", 0)

    def test_nested_parenthesized_joins_are_tenant_references(self) -> None:
        self.assert_fixture(
            "NESTED_PAREN_JOIN_UNPINNED", 1,
            functions=(
                "ReadDoubleParenJoinShape",
                "ReadTripleParenJoinShape",
                "JoinDoubleParenShape",
                "ReadParenOnlyJoinShape",
                "ReadNestedParenOnlyJoinShape",
                "DeleteParenOnlyUsingShape",
                "JoinParenOnlyShape",
                "ReadRightParenJoinShape",
                "ReadSubqueryAliasJoinShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_unicode_escaped_quoted_schema_is_tenant_reference(self) -> None:
        self.assert_fixture(
            "UNICODE_ESCAPED_IDENTIFIER_UNPINNED", 1,
            functions=(
                "ReadUnicodeIdentifierShape",
                "ReadUnicodeEscapedUnderscoreShape",
                "ReadUnicodePlusEscapedUnderscoreShape",
                "ReadUnicodeCustomEscapeShape",
                "ReadSurrogateTableEscapeShape",
                "ReadNonAsciiTableShape",
            ),
            messages=(READ_MESSAGE, "ibex_core.agents\\+00d800", "ibex_core.agentsé"),
        )

    def test_out_of_range_unicode_escape_does_not_crash(self) -> None:
        result = self.assert_fixture("MALFORMED_UNICODE_ESCAPE_CLEAN", 0)
        self.assertNotIn("Traceback", result.stderr)

    def test_table_shorthand_query_contexts_are_tenant_references(self) -> None:
        self.assert_fixture(
            "TABLE_SHORTHAND_CONTEXTS_UNPINNED", 1,
            functions=(
                "SelectFromTableShape",
                "InsertTableShape",
                "InsertColumnsTableShape",
                "ExplainTableShape",
                "CreateTableAsTableShape",
                "PrepareTableShape",
                "DeclareTableShape",
                "ExplainAnalyzeTableShape",
                "ExplainVerboseAnalyseTableShape",
                "InsertOverridingSystemTableShape",
                "InsertOverridingUserTableShape",
                "InsertOverridingColumnsTableShape",
                "WithCteInsertTableShape",
                "ExplainInsertTableShape",
                "PrepareInsertTableShape",
                "WithLeadingInsertTableShape",
                "MergeUsingTableShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_table_shorthand_non_tenant_and_prose_are_clean(self) -> None:
        result = self.assert_fixture("TABLE_SHORTHAND_CONTEXTS_CLEAN", 0)
        self.assertNotIn(READ_MESSAGE, result.stderr)

    def test_table_shorthand_deep_sequence_is_bounded(self) -> None:
        result = self.assert_fixture(
            "TABLE_SHORTHAND_DEEP_SEQUENCE_UNPINNED", 1,
            functions=("TableDeepSequenceShape",),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn("Traceback", result.stderr)

    def test_table_many_terms_single_statement_is_bounded(self) -> None:
        result = run_guard(
            TABLE_FIXTURES["TABLE_SHORTHAND_MANY_TERMS_UNPINNED"], timeout=5.0
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("TableManyTermsShape", result.stderr)
        self.assertIn(READ_MESSAGE, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_insert_wide_columns_detect_tenant_table(self) -> None:
        self.assert_fixture(
            "INSERT_WIDE_COLUMNS_UNPINNED", 1,
            functions=("InsertWide60Shape", "InsertWide61Shape", "InsertWide300Shape"),
            messages=(READ_MESSAGE,),
        )
        clean = self.assert_fixture("INSERT_WIDE_COLUMNS_CLEAN", 0)
        self.assertNotIn(READ_MESSAGE, clean.stderr)
