#!/usr/bin/env python3
"""Pin, shadowing, and parser regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from typing import NamedTuple

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard

FUNC_LITERAL = "<func literal>"


class _ReadExpect(NamedTuple):
    reads: int
    literals: int = 0
    absent: tuple[str, ...] = ()


class TenantPinParserRegressionTests(FixtureCase):
    def _assert_read_fixture(
        self,
        fixture: str,
        functions: tuple[str, ...],
        expect: _ReadExpect,
    ):
        result = self.assert_fixture(
            fixture, 1, functions=functions, messages=(READ_MESSAGE,)
        )
        self.assertEqual(
            result.stderr.count(READ_MESSAGE), expect.reads, report(result)
        )
        self.assertEqual(
            result.stderr.count(FUNC_LITERAL), expect.literals, report(result)
        )
        for name in expect.absent:
            self.assertNotIn(name, result.stderr)
        return result

    def test_function_literals_in_expression_contexts_are_scanned(self) -> None:
        result = self.assert_fixture(
            "CONTEXT_FUNC_LITERAL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 10, report(result))

    def test_selector_and_compound_assignments_do_not_hide_reads(self) -> None:
        self.assert_fixture(
            "ASSIGNMENT_SHADOW_UNPINNED", 1,
            functions=(
                "ReadCompoundReassign",
                "ReadMultiReassign",
                "ReadSelectorAssign",
                "ReadSpacedSelectorAssign",
                "ReadSelectorLhsReassign",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_unterminated_string_with_trailing_backslash_does_not_crash(self) -> None:
        from tenant_pin_lexer import lex

        source = 'var x = "abc\\'
        masked, nocomment = lex(source)
        self.assertEqual(len(masked), len(source))
        self.assertEqual(len(nocomment), len(source))

    def test_multi_name_bindings_shadow_a_package_pin_const(self) -> None:
        self.assert_fixture(
            "MULTI_NAME_SHADOW_UNPINNED", 1,
            functions=(
                "ReadNonAsciiConst",
                "ReadGroupedMultiName",
                "ReadAssignmentMultiName",
                "ReadNonAsciiGroupedMultiName",
                "ReadTypedGroupedShape",
                "ReadTypedMultiNameShape",
                "ReadNestedStructGroupedShape",
                "ReadGroupedArrayShadowShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_package_composite_literals_are_scanned(self) -> None:
        result = self.assert_fixture(
            "PACKAGE_COMPOSITE_LITERAL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 3, report(result))

    def test_pin_trust_shadows_and_selectors_are_rejected(self) -> None:
        result = self.assert_fixture(
            "PIN_TRUST_BYPASS_UNPINNED", 1,
            functions=(
                "FakePgtenantPin",
                "FakeWrapperPin",
                "TextOnlyGucBypass",
                "DollarTextOnlyGucBypass",
                "NestedCommentPinBypass",
                "QuotedIdentifierGucBypass",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 2, report(result))

    def test_helper_shadow_checks_use_lexical_scope(self) -> None:
        result = self.assert_fixture("HELPER_SHADOW_SCOPE_CLEAN", 0)
        self.assertNotIn(FUNC_LITERAL, result.stderr)

    def test_nested_literal_sees_enclosing_function_shadow(self) -> None:
        result = self.assert_fixture(
            "NESTED_LITERAL_HELPER_SHADOW_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertIn(FUNC_LITERAL, result.stderr)

    def test_parenthesized_func_types_do_not_create_literals(self) -> None:
        self.assert_fixture("PAREN_FUNC_TYPE_CLEAN", 0)

    def test_multiline_multiplication_still_parses_a_func_literal(self) -> None:
        result = self.assert_fixture(
            "MULTILINE_MUL_FUNC_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_grouped_initializer_multiline_mul_is_scanned(self) -> None:
        result = self.assert_fixture(
            "GROUPED_INITIALIZER_MUL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_grouped_initializer_in_pinned_parent_is_scanned(self) -> None:
        result = self.assert_fixture(
            "GROUPED_INITIALIZER_PINNED_PARENT_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_top_level_func_literal_return_type_is_scanned(self) -> None:
        result = self.assert_fixture(
            "TOP_LEVEL_FUNC_LITERAL_RETURN_TYPE_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_exited_block_shadow_does_not_hide_package_const(self) -> None:
        result = self.assert_fixture(
            "EXITED_BLOCK_SHADOW_UNPINNED", 1,
            functions=("ReadAfterExitedShadowShape",),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn("ReadInsideSameBlockShadowShape", result.stderr)

    def test_non_ascii_go_function_names_are_scanned(self) -> None:
        self.assert_fixture(
            "NON_ASCII_FUNCTION_UNPINNED", 1,
            functions=("读取", "加载"),
            messages=(READ_MESSAGE,),
        )

    def test_exited_package_reassignment_does_not_restore_pin_credit(self) -> None:
        result = self.assert_fixture(
            "EXITED_PACKAGE_REASSIGN_UNPINNED", 1,
            functions=("UnpinnedAfterExitedReassign",),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn("PinnedBeforeExitedReassign", result.stderr)

    def test_raw_newline_does_not_split_grouped_initializer(self) -> None:
        result = self.assert_fixture(
            "RAW_NEWLINE_GROUPED_INITIALIZER_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_package_raw_newline_keeps_literal_context(self) -> None:
        result = self.assert_fixture(
            "RAW_NEWLINE_PACKAGE_INITIALIZER_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_grouped_pointer_type_specs_remain_clean(self) -> None:
        specs = "\n".join(
            f"    Hook{index} *func()" for index in range(1600)
        )
        source = go(
            GO_PACKAGE,
            "\ntype F struct{}\n\nvar (\n",
            specs,
            "\n)\n",
        )
        result = run_guard(source, timeout=5)
        self.assertEqual(result.returncode, 0, report(result))
        self.assertNotIn(FUNC_LITERAL, result.stderr)

    def test_parameter_and_grouped_var_shadows_do_not_pin(self) -> None:
        self._assert_read_fixture(
            "PARAM_SHADOW_PIN_BYPASS_UNPINNED",
            (
                "ParamPgtenantShadow",
                "ParamWrapperShadow",
                "GroupedVarPgtenantShadow",
            ),
            _ReadExpect(reads=4, literals=1),
        )

    def test_package_qualified_parameter_type_is_not_a_shadow(self) -> None:
        self.assert_fixture("PARAM_SHADOW_CLEAN", 0)

    def test_method_parameter_shadows_do_not_pin_or_trust_callbacks(self) -> None:
        self._assert_read_fixture(
            "METHOD_PARAM_SHADOW_PIN_BYPASS_UNPINNED",
            (
                "MethodPgtenantShadow",
                "MethodOrgRLSShadow",
                "MethodOrgScopeShadow",
            ),
            _ReadExpect(reads=4, literals=1),
        )

    def test_method_receiver_normalization_keeps_real_pins_trusted(self) -> None:
        result = self.assert_fixture("METHOD_PARAM_SHADOW_CLEAN", 0)
        self.assertNotIn(READ_MESSAGE, result.stderr)

    def test_named_result_parameters_shadow_pin_helpers_and_consts(self) -> None:
        result = self.assert_fixture(
            "NAMED_RESULT_SHADOW_BYPASS_UNPINNED", 1,
            functions=(
                "NamedResultPgtenantShadow",
                "NamedResultOrgRLSShadow",
                "NamedResultOrgScopeShadow",
                "NamedResultConstShadow",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 5, report(result))
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))
        self.assertNotIn("UnnamedResultListPinned", result.stderr)
        self.assertNotIn("NamedResultHarmlessPinned", result.stderr)

    def test_unnamed_result_types_are_not_result_shadow_names(self) -> None:
        from tenant_pin_consts import _named_result_names

        self.assertEqual(_named_result_names("(int, error)"), frozenset())
        self.assertEqual(_named_result_names(" error"), frozenset())
        self.assertEqual(_named_result_names("(error int)"), frozenset({"error"}))
        self.assertEqual(_named_result_names("(string string)"), frozenset({"string"}))
        self.assertEqual(_named_result_names("(int error)"), frozenset({"int"}))
        self.assertEqual(_named_result_names("(chan int)"), frozenset())
        self.assertEqual(_named_result_names("(x int, error)"), frozenset({"x"}))
        self.assertEqual(_named_result_names("(x int, string)"), frozenset({"x"}))
        self.assertEqual(_named_result_names("(pgtenant fakePinner)"), frozenset({"pgtenant"}))
        self.assertEqual(_named_result_names("(a, b int)"), frozenset({"a", "b"}))
        self.assertEqual(_named_result_names("(f func())"), frozenset({"f"}))
        self.assertEqual(_named_result_names("(res *pkg.Type)"), frozenset({"res"}))
        self.assertEqual(
            _named_result_names("(setOrgRLS func(context.Context) error)"),
            frozenset({"setOrgRLS"}),
        )

    def test_if_and_for_initialiser_shadow_is_scoped_to_the_statement(self) -> None:
        result = self.assert_fixture(
            "IF_FOR_INIT_SHADOW_SCOPE_UNPINNED", 1,
            functions=(
                "ReadAfterIfInitShadow",
                "ReadAfterForInitShadow",
                "ReadAfterIfElseChainShadow",
                "ReadAfterNestedIfInitShadow",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 4, report(result))
        self.assertNotIn("CleanIfInitInsideShadow", result.stderr)
        self.assertNotIn("CleanIfInitElseShadow", result.stderr)
        self.assertNotIn("CleanForInitInsideShadow", result.stderr)

    def test_multi_name_package_const_specs_resolve_matching_pairs(self) -> None:
        result = self.assert_fixture(
            "MULTI_NAME_CONST_SPEC_UNPINNED", 1,
            functions=(
                "ReadTopMultiNameConst",
                "ReadGroupedMultiNameConst",
                "ReadTypedMultiNameConst",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 3, report(result))
        self.assertNotIn("ReadMixedRhsNotResolved", result.stderr)
        self.assertNotIn("ReadMixedStringPositionNotResolved", result.stderr)
        self.assertNotIn("ReadArityMismatchNotResolved", result.stderr)
        self.assertNotIn("ReadConcatRhsNotResolved", result.stderr)

    def test_multiline_raw_const_specs_resolve_and_keep_single_line_behavior(self) -> None:
        result = self.assert_fixture(
            "MULTILINE_RAW_CONST_UNPINNED", 1,
            functions=(
                "ReadMultiLineRawConst",
                "ReadSingleLineRawConstUnchanged",
                "ReadGroupedMultiLineRawConst",
                "ReadGroupedTypedMultiLineRawConst",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 4, report(result))
        self.assertNotIn("CleanLocalGroupedRawShadow", result.stderr)

    def test_multiline_raw_pin_consts_are_not_false_reported(self) -> None:
        self.assert_fixture("MULTILINE_RAW_PIN_CONST_CLEAN", 0)

    def test_range_composite_header_shadow_scope_is_correct(self) -> None:
        self._assert_read_fixture(
            "RANGE_COMPOSITE_INIT_SHADOW_UNPINNED",
            (
                "RangeCompositePinLeak",
                "ReadAfterRangeCompositeShadow",
            ),
            _ReadExpect(
                reads=2,
                absent=(
                    "CleanRangeCompositeShadowInside",
                    "CleanRangeMapCompositeShadowInside",
                    "CleanIfCompositeInitShadowInside",
                ),
            ),
        )

    def test_enclosing_named_results_and_params_shadow_nested_literals(self) -> None:
        result = self.assert_fixture(
            "ENCLOSING_RESULT_PIN_SHADOW_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 2, report(result))
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 2, report(result))

    def test_enclosing_named_results_and_params_hide_package_const_from_literal(self) -> None:
        result = self.assert_fixture("ENCLOSING_RESULT_CONST_SHADOW_CLEAN", 0)
        self.assertNotIn(READ_MESSAGE, result.stderr)

    def test_body_semicolon_ends_if_for_header_shadow_scope(self) -> None:
        result = self.assert_fixture(
            "BODY_SEMICOLON_SHADOW_SCOPE_UNPINNED", 1,
            functions=(
                "ReadAfterIfBodySemicolon",
                "ReadAfterForBodySemicolon",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 2, report(result))
        self.assertNotIn("CleanCompositeIfHeader", result.stderr)

    def test_wrapped_multi_name_const_specs_resolve(self) -> None:
        result = self.assert_fixture(
            "WRAPPED_MULTI_NAME_CONST_UNPINNED", 1,
            functions=(
                "ReadWrappedTopMultiNameConst",
                "ReadWrappedGroupedMultiNameConst",
                "ReadWrappedGroupedTypedMultiNameConst",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 3, report(result))
        self.assert_fixture("WRAPPED_MULTI_NAME_PIN_CONST_CLEAN", 0)

    def test_else_if_own_init_binding_is_scoped_and_recorded(self) -> None:
        result = self.assert_fixture(
            "ELSE_IF_INIT_SHADOW_UNPINNED", 1,
            functions=("ReadAfterElseIfOwnInitShadow",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))
        self.assertNotIn("CleanElseIfOwnInitShadow", result.stderr)

    def test_label_case_and_newline_header_shadow_scope(self) -> None:
        self._assert_read_fixture(
            "LABEL_CASE_NEWLINE_HEADER_SHADOW_UNPINNED",
            (
                "ReadAfterLabeledFor",
                "ReadAfterCaseFor",
                "ReadAfterNewlineIf",
            ),
            _ReadExpect(
                reads=3,
                absent=(
                    "CleanLabeledForInside",
                    "CleanCaseForInside",
                    "CleanNewlineIfInside",
                ),
            ),
        )

    def test_type_conversion_brace_in_header_is_not_the_body(self) -> None:
        result = self.assert_fixture(
            "TYPE_CONVERSION_HEADER_SHADOW_UNPINNED", 1,
            functions=("ReadAfterTypeConversionInitShadow",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))
        self.assertNotIn("CleanTypeConversionInitShadow", result.stderr)

    def test_many_top_level_const_specs_parse_within_timeout(self) -> None:
        specs = "\n".join(
            f"    const c{index} = `SELECT 1`" for index in range(4000)
        )
        source = go(
            GO_PACKAGE,
            SQL_IMPORTS,
            "\n",
            specs,
            "\n    const agentsSQL = `SELECT id FROM ibex_core.agents`\n",
            "    func ReadManyConsts(ctx context.Context, db *sql.DB) error {\n",
            "        _, err := db.QueryContext(ctx, agentsSQL)\n",
            "        return err\n",
            "    }\n",
        )
        for attempt in range(2):
            with self.subTest(attempt=attempt):
                result = run_guard(source, timeout=5)
                self.assertEqual(result.returncode, 1, report(result))
                self.assertIn("ReadManyConsts", result.stderr)
