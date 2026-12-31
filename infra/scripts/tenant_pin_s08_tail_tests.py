#!/usr/bin/env python3
"""Third-pass P5 review regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinS08TailTests(FixtureCase):
    def _assert_writes(
        self, fixture: str, functions: tuple[str, ...]
    ) -> None:
        result = self.assert_fixture(
            fixture, 1, functions=functions, messages=(WRITE_MESSAGE,)
        )
        self.assertEqual(
            result.stderr.count(WRITE_MESSAGE), len(functions), report(result)
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("RecursionError", result.stderr)

    def _assert_pin_credit_boundary(
        self,
        clean_fixture: str,
        unpinned_fixture: str,
        functions: tuple[str, ...],
    ) -> None:
        certified = self.assert_fixture(clean_fixture, 0)
        self.assertNotIn(READ_MESSAGE, certified.stderr)
        self.assertNotIn(WRITE_MESSAGE, certified.stderr)
        uncertified = self.assert_fixture(
            unpinned_fixture,
            1,
            functions=functions,
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )
        self.assertEqual(
            uncertified.stderr.count(READ_MESSAGE),
            len(functions),
            report(uncertified),
        )
        self.assertEqual(
            uncertified.stderr.count(WRITE_MESSAGE),
            len(functions),
            report(uncertified),
        )

    def test_s08_merge_later_indeterminate_keeps_write_evidence(self) -> None:
        self._assert_writes(
            "S08_MERGE_LATER_INDETERMINATE_UNPINNED",
            (
                "MergeLaterCreateDepth17SetConfig",
                "MergeLaterCreateTerms33SetConfig",
                "MergeLaterCreateTrailing9SetConfig",
                "MergeLaterPrepareDepth17SetConfig",
                "MergeLaterPrepareTerms33SetConfig",
                "MergeLaterPrepareTrailing9SetConfig",
                "WithMergeLaterDepth17SetConfig",
                "ExplainMergeLaterDepth17SetConfig",
                "PrepareMergeLaterDepth17SetConfig",
            ),
        )

    _PIN_CREDIT_BOUNDARIES = (
        (
            "S08_MERGE_LATER_PIN_CREDIT_CLEAN",
            "S08_MERGE_LATER_PIN_CREDIT_UNPINNED",
            (
                "MergeLaterDepth17UncertifiedPinRead",
                "MergeLaterTerms33UncertifiedPinRead",
                "MergeLaterTrailing9UncertifiedPinRead",
            ),
        ),
        (
            "S08_COPY_BODY_PIN_CREDIT_CLEAN",
            "S08_COPY_BODY_PIN_CREDIT_UNPINNED",
            (
                "CopySeventeenGroupUncertifiedPinRead",
                "CopySeventeenGroupMergeUncertifiedPinRead",
                "CopyGroupedInsertOrderByUncertifiedPinRead",
            ),
        ),
        (
            "S08_PRIMARY_SETOP_PIN_CREDIT_CLEAN",
            "S08_PRIMARY_SETOP_PIN_CREDIT_UNPINNED",
            (
                "CreatePrimaryTerms33UncertifiedPinRead",
                "CreatePrimaryDepth17UncertifiedPinRead",
            ),
        ),
    )

    def test_s08_pin_credit_boundaries(self) -> None:
        for clean_fixture, unpinned_fixture, functions in (
            self._PIN_CREDIT_BOUNDARIES
        ):
            with self.subTest(fixture=unpinned_fixture):
                self._assert_pin_credit_boundary(
                    clean_fixture, unpinned_fixture, functions
                )

    def test_s08_merge_later_prose_is_clean(self) -> None:
        result = self.assert_fixture("S08_MERGE_LATER_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_copy_body_group_boundary_is_write_evidence(self) -> None:
        self._assert_writes(
            "S08_COPY_BODY_GROUP_BOUNDARY_UNPINNED",
            (
                "CopySixteenGroupInsertSetConfig",
                "CopySeventeenGroupInsertSetConfig",
                "CopySixteenGroupMergeSetConfig",
                "CopySeventeenGroupMergeSetConfig",
                "CopyGroupedInsertOrderBySetConfig",
                "CopyGroupedMergeOrderBySetConfig",
            ),
        )

    def test_s08_copy_body_malformed_controls_are_clean(self) -> None:
        result = self.assert_fixture("S08_COPY_BODY_MALFORMED_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_s08_primary_setop_grouped_shapes_are_writes(self) -> None:
        self._assert_writes(
            "S08_PRIMARY_SETOP_UNPINNED",
            (
                "CreatePrimaryGroupedSetopSelectSetConfig",
                "CreatePrimaryGroupedSetopTableSetConfig",
                "DeclarePrimaryGroupedSetopSetConfig",
                "ExplainPrimaryGroupedSetopSetConfig",
                "PreparePrimaryLegacySetopSetConfig",
            ),
        )

    def test_s08_primary_setop_bounds_keep_write_evidence(self) -> None:
        self._assert_writes(
            "S08_PRIMARY_SETOP_BOUNDS_UNPINNED",
            (
                "CreatePrimarySetopTerms33SetConfig",
                "CreatePrimarySetopFirstDepth17SetConfig",
                "CreatePrimarySetopRhsDepth17SetConfig",
            ),
        )

    def test_s08_primary_setop_prose_is_clean(self) -> None:
        result = self.assert_fixture("S08_PRIMARY_SETOP_PROSE_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_s08_limit_offset_fetch_expressions_are_writes(self) -> None:
        self._assert_writes(
            "S08_LIMIT_OFFSET_FETCH_EXPR_UNPINNED",
            (
                "SelectLimitExprSetConfig",
                "SelectOffsetExprSetConfig",
                "SelectOffsetExprRowsSetConfig",
                "SelectFetchExprSetConfig",
                "SetopLimitOffsetFetchExprSetConfig",
            ),
        )

    def test_s08_limit_offset_fetch_expression_prose_is_clean(self) -> None:
        result = self.assert_fixture(
            "S08_LIMIT_OFFSET_FETCH_EXPR_PROSE_CLEAN", 0
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
