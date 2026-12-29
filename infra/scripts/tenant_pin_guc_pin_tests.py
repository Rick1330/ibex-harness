#!/usr/bin/env python3
"""GUC-write pin-credit regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_testkit import report


class TenantPinGucPinTests(FixtureCase):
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

    def test_quoted_format_pin_prose_does_not_grant_pin_credit(self) -> None:
        functions = (
            "ReadAfterQuotedPercentSPinProse",
            "ReadAfterQuotedPercentDPinProse",
            "ReadAfterQuotedBracePinProse",
        )
        result = self.assert_fixture(
            "PIN_QUOTED_FORMAT_PROSE_UNPINNED",
            1,
            functions=functions,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(
            result.stderr.count(READ_MESSAGE), len(functions), report(result)
        )
