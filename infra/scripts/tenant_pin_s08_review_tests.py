#!/usr/bin/env python3
"""P5 review regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinS08ReviewTests(FixtureCase):
    def _assert_writes(
        self, fixture: str, functions: tuple[str, ...]
    ) -> None:
        result = self.assert_fixture(
            fixture, 1, functions=functions, messages=(WRITE_MESSAGE,)
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )

    def test_s08_offset_fetch_shapes_are_writes(self) -> None:
        self._assert_writes(
            "S08_SETOP_OFFSET_FETCH_UNPINNED",
            (
                "SelectOffsetRowsSetConfig",
                "SelectLimitOffsetRowsSetConfig",
                "GroupedSelectOffsetRowsSetConfig",
                "SetopRhsOffsetRowsFetchRowSetConfig",
                "SetopRhsFetchPercentSetConfig",
                "SetopGroupedOffsetRowsFetchPercentSetConfig",
            ),
        )

    def test_s08_offset_fetch_controls(self) -> None:
        result = self.assert_fixture("S08_SETOP_OFFSET_FETCH_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_table_lhs_setop_shapes_are_writes(self) -> None:
        self._assert_writes(
            "S08_TABLE_SETOP_UNPINNED",
            (
                "CreateGroupedTableSetopRhsSetConfig",
                "CreateTableShorthandSetopRhsSetConfig",
                "CreateLaterTableSetopSetConfig",
            ),
        )

    def test_s08_malformed_setop_grants_no_pin_credit(self) -> None:
        functions = (
            "MalformedUnionUnionPinRead",
            "MalformedUnionExceptPinRead",
            "MalformedFromUnionPinRead",
            "MalformedIntersectUnionPinRead",
            "MalformedSelectUnionPinRead",
            "MalformedUnionAllAllPinRead",
            "MalformedUnionAllDistinctPinRead",
            "MalformedUnionParenMergePinRead",
        )
        result = self.assert_fixture(
            "S08_SETOP_MALFORMED_PIN_CREDIT_UNPINNED",
            1,
            functions=functions,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(
            result.stderr.count(READ_MESSAGE), len(functions), report(result)
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_dml_setop_terms_are_clean(self) -> None:
        result = self.assert_fixture("S08_SETOP_DML_TERMS_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_copy_insert_gap_shapes_are_writes(self) -> None:
        self._assert_writes(
            "S08_COPY_INSERT_GAPS_UNPINNED",
            (
                "CopyInsertParenSelectSetConfig",
                "CopyInsertParenValuesSetConfig",
                "CopyInsertDefaultValuesReturningSetConfig",
                "CopyInsertConstraintUpdateSetConfig",
                "CopyInsertConstraintNothingReturningSetConfig",
                "CopyInsertPartialIndexUpdateSetConfig",
                "CopyInsertPartialIndexNothingReturningSetConfig",
                "CopyInsertDefaultValuesConflictSetConfig",
                "CopyGroupedInsertSetConfig",
                "CopyGroupedMergeSetConfig",
            ),
        )

    def test_s08_copy_insert_gap_controls(self) -> None:
        result = self.assert_fixture("S08_COPY_INSERT_GAPS_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_conflict_target_where_shapes_are_writes(self) -> None:
        self._assert_writes(
            "S08_CONFLICT_TARGET_WHERE_UNPINNED",
            (
                "InsertConflictTargetWhereUpdateTail",
                "InsertConflictTargetWhereNothingTail",
            ),
        )

    def test_s08_conflict_target_where_controls(self) -> None:
        result = self.assert_fixture(
            "S08_CONFLICT_TARGET_WHERE_PROSE_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_column_depth_boundary(self) -> None:
        self._assert_writes(
            "S08_CREATE_COLUMN_DEPTH_BOUNDARY_UNPINNED",
            ("CreateColumnDepth64AcceptedSetConfig",),
        )
        result = self.assert_fixture(
            "S08_CREATE_COLUMN_DEPTH_BOUNDARY_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("RecursionError", result.stderr)
