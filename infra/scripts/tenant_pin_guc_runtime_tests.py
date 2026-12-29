#!/usr/bin/env python3
"""GUC-write guard runtime and performance regression tests."""

from __future__ import annotations

import time

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE, WRITE_MESSAGE
from tenant_pin_sqlscan import _strip_comments
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard


class TenantPinGucRuntimeTests(FixtureCase):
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

    def test_dollar_quote_scanning_scales_linearly(self) -> None:
        payload = ".$" * (512 * 1024 // 2)
        start = time.monotonic()
        stripped = _strip_comments(payload)
        elapsed = time.monotonic() - start
        self.assertEqual(stripped, payload)
        self.assertLess(elapsed, 1.5, f"dollar-quote scan took {elapsed:.3f}s")
