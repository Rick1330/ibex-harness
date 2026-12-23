#!/usr/bin/env python3
"""Pin, shadowing, and parser regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import GO_PACKAGE, go, report, run_guard

FUNC_LITERAL = "<func literal>"


class TenantPinParserRegressionTests(FixtureCase):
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
        result = self.assert_fixture(
            "PARAM_SHADOW_PIN_BYPASS_UNPINNED", 1,
            functions=(
                "ParamPgtenantShadow",
                "ParamWrapperShadow",
                "GroupedVarPgtenantShadow",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 4, report(result))
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_package_qualified_parameter_type_is_not_a_shadow(self) -> None:
        self.assert_fixture("PARAM_SHADOW_CLEAN", 0)

    def test_method_parameter_shadows_do_not_pin_or_trust_callbacks(self) -> None:
        result = self.assert_fixture(
            "METHOD_PARAM_SHADOW_PIN_BYPASS_UNPINNED", 1,
            functions=(
                "MethodPgtenantShadow",
                "MethodOrgRLSShadow",
                "MethodOrgScopeShadow",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 4, report(result))
        self.assertEqual(result.stderr.count(FUNC_LITERAL), 1, report(result))

    def test_method_receiver_normalization_keeps_real_pins_trusted(self) -> None:
        result = self.assert_fixture("METHOD_PARAM_SHADOW_CLEAN", 0)
        self.assertNotIn(READ_MESSAGE, result.stderr)
