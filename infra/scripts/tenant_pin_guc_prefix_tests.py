#!/usr/bin/env python3
"""GUC-write clause-prefix and operator-prose regression tests."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE


class TenantPinGucPrefixTests(FixtureCase):
    def test_guc_valid_clause_prefixes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_PREFIX_SQL_SHAPES_UNPINNED", 1,
            functions=("WriteOrderByPrefix", "WriteJoinOnPrefix", "WriteDistinctOnPrefix"),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_boolean_predicate_prefixes_are_writes(self) -> None:
        self.assert_fixture(
            "GUC_PREFIX_BOOLEAN_UNPINNED", 1,
            functions=("WriteWhereAndPrefix", "WriteWhereNotPrefix"),
            messages=(WRITE_MESSAGE,),
        )
        self.assert_fixture("GUC_PREFIX_BOOLEAN_PINNED_CLEAN", 0)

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
