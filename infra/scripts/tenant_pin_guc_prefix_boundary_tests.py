#!/usr/bin/env python3
"""GUC-write prefix and tail boundary regression tests."""

from __future__ import annotations


from tenant_pin_fixture_case import FixtureCase, WRITE_MESSAGE
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard


class TenantPinGucPrefixBoundaryTests(FixtureCase):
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

    def test_guc_prose_prefix_only_is_clean(self) -> None:
        self.assert_fixture("GUC_PROSE_PREFIX_ONLY_CLEAN", 0)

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

    func PinnedControl(ctx context.Context, tx *sql.Tx) error {{
        _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`)
        return err
    }}
""",
        )
        result = run_guard(source, timeout=10)
        self.assertNotIn("Traceback", result.stderr, report(result))
        self.assertEqual(result.returncode, 0, report(result))
