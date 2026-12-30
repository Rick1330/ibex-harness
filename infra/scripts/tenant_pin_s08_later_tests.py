#!/usr/bin/env python3
"""S08 later-grammar regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinS08LaterTests(FixtureCase):
    def _assert_write_functions(
        self, fixture: str, functions: tuple[str, ...]
    ) -> None:
        result = self.assert_fixture(
            fixture, 1, functions=functions, messages=(WRITE_MESSAGE,)
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )

    def test_s08_merge_action_where_shapes_are_writes(self) -> None:
        self._assert_write_functions(
            "S08_MERGE_ACTION_WHERE_UNPINNED",
            (
                "MergeUpdateActionWhereSetConfig",
                "MergeUpdateActionWherePredicateSetConfig",
                "MergeDeleteActionWhereLaterSetConfig",
                "MergeUpdateActionWhereReturningSetConfig",
                "ExplainMergeActionWhereSetConfig",
                "WithMergeActionWhereSetConfig",
                "PrepareMergeActionWhereSetConfig",
            ),
        )

    def test_s08_merge_action_where_controls(self) -> None:
        prose = self.assert_fixture("S08_MERGE_ACTION_WHERE_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, prose.stderr)
        pinned = self.assert_fixture("S08_MERGE_ACTION_WHERE_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, pinned.stderr)

    def test_s08_setop_tail_shapes_are_writes(self) -> None:
        self._assert_write_functions(
            "S08_SETOP_TAIL_UNPINNED",
            (
                "CreateParenSetopRhsSetConfig",
                "CreateParenSetopAllRhsSetConfig",
                "CreateParenSetopExceptRhsSetConfig",
                "CreateParenSetopFetchTailSetConfig",
                "CreateParenSetopLaterSetConfig",
                "CreateParenSetopLaterFetchTail",
                "CreateParenSetopLaterGroupedRhs",
                "DeclareParenSetopLaterSetConfig",
                "DeclareParenSetopRhsSetConfig",
                "PrepareParenSetopLaterSetConfig",
            ),
        )

    def test_s08_setop_tail_controls(self) -> None:
        prose = self.assert_fixture("S08_SETOP_TAIL_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, prose.stderr)
        pinned = self.assert_fixture("S08_SETOP_TAIL_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, pinned.stderr)

    def test_s08_copy_insert_shapes_are_writes(self) -> None:
        self._assert_write_functions(
            "S08_COPY_INSERT_UNPINNED",
            (
                "CopyInsertValuesSetConfig",
                "CopyInsertReturningSetConfig",
                "CopyInsertSelectSetConfig",
                "CopyInsertColumnsSetConfig",
                "CopyInsertConflictUpdateSetConfig",
                "CopyInsertConflictNothingReturningSetConfig",
                "CopyInsertOptionsSetConfig",
            ),
        )

    def test_s08_copy_insert_controls(self) -> None:
        prose = self.assert_fixture("S08_COPY_INSERT_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, prose.stderr)
        pinned = self.assert_fixture("S08_COPY_INSERT_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, pinned.stderr)

    def test_s08_create_nested_column_shapes_are_writes(self) -> None:
        self._assert_write_functions(
            "S08_CREATE_NESTED_COLUMN_UNPINNED",
            (
                "CreateNestedDefaultCheckColumnSetConfig",
                "CreateNestedTripleColumnSetConfig",
                "CreateLaterNestedColumnSetConfig",
            ),
        )

    def test_s08_create_nested_column_controls(self) -> None:
        prose = self.assert_fixture("S08_CREATE_NESTED_COLUMN_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, prose.stderr)
        pinned = self.assert_fixture("S08_CREATE_NESTED_COLUMN_PINNED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, pinned.stderr)

    def test_s08_later_grammar_deep_inputs_do_not_crash(self) -> None:
        functions = (
            "DeepCopyInsertValuesSetConfig",
            "DeepSetopDepth16SetConfig",
            "DeepSetopDepth17SetConfig",
            "DeepSetopTerms32SetConfig",
            "DeepSetopTerms33SetConfig",
            "DeepSetopRhs200SetConfig",
            "DeepSetopParens1200SetConfig",
        )
        deep = self.assert_fixture(
            "S08_LATER_GRAMMAR_DEEP_UNPINNED",
            1,
            functions=functions,
            messages=(WRITE_MESSAGE,),
        )
        self.assertNotIn("Traceback", deep.stderr)
        self.assertNotIn("RecursionError", deep.stderr)
        self.assertEqual(
            deep.stderr.count(WRITE_MESSAGE), len(functions), report(deep)
        )
        clean = self.assert_fixture("S08_LATER_GRAMMAR_DEEP_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, clean.stderr)
        self.assertNotIn("Traceback", clean.stderr)
        self.assertNotIn("RecursionError", clean.stderr)

    def test_s08_deep_setop_pin_credit_is_bounded(self) -> None:
        certified = self.assert_fixture(
            "S08_LATER_GRAMMAR_DEEP_PIN_CREDIT_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, certified.stderr)
        self.assertNotIn(READ_MESSAGE, certified.stderr)
        self.assertNotIn("Traceback", certified.stderr)
        uncertified = self.assert_fixture(
            "S08_LATER_GRAMMAR_DEEP_PIN_CREDIT_UNPINNED",
            1,
            functions=(
                "DeepDepth17UncertifiedPinRead",
                "DeepTerms33UncertifiedPinRead",
            ),
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )
        self.assertEqual(
            uncertified.stderr.count(READ_MESSAGE), 2, report(uncertified)
        )
        self.assertEqual(
            uncertified.stderr.count(WRITE_MESSAGE), 2, report(uncertified)
        )
        self.assertNotIn("Traceback", uncertified.stderr)
        self.assertNotIn("RecursionError", uncertified.stderr)
