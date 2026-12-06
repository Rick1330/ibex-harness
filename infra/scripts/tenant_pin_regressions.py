#!/usr/bin/env python3
"""Rule-level regression tests for ``check-tenant-pin.py``.

Split from ``test_check_tenant_pin.py`` along the module boundary: the harness
lives in ``tenant_pin_testkit.py``, the original suite stays in the entrypoint,
and the pin-rule cases added in the S08 review live here. The entrypoint imports
``PinRuleRegressionTests``, so ``python3 infra/scripts/test_check_tenant_pin.py``
still runs every test.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tenant_pin_testkit import (
    GO_PACKAGE,
    SQL_IMPORTS,
    TENANT_IMPORTS,
    go,
    report,
    run_guard,
    run_guard_with_missing,
)

# 200 chained block comments: the shape that drove the old leading-comment
# pattern into exponential backtracking. Kept as a separate ``go`` part so the
# fixture holds no SQL literal assembled by an f-string or ``+``.
_CHAINED_COMMENTS = "/* x */" * 200

FIXTURES: dict[str, str] = {
# Finding 1 (pin literal regression): a ``$N`` bind with a type cast is a real
# GUC write, so the "GUC without a role pin" rule must see it. Rejecting the
# cast made the write disappear and the unpinned function pass.
    "CAST_GUC_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SetOrgCast(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1::text, true)`, orgID)
        return err
    }
"""),

# Control for the cast literal: ibex_app plus a cast GUC write is a full pin,
# so the tenant read behind it passes.
    "CAST_ROLE_PIN_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAsAppCast(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1::text, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 1 (prose): a log line naming set_config with a cast and a Go format
# verb is prose, not a GUC write. The unpinned read beside it is still
# reported, but the log line must not add a "writes app.current_org_id" problem.
    "CAST_PROSE_LOG_BESIDE_READ": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogsCastThenReads(ctx context.Context, db *sql.DB) error {
        log.Printf("set_config('app.current_org_id', $1::text, %s)", "true")
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 2: a discarded function value is not a call. ``_ = pgtenant.PinOrg``
# does not pin, so the tenant read is unpinned.
    "DISCARDED_PIN_VALUE": go(GO_PACKAGE, TENANT_IMPORTS, """
    func ReadWithoutPin(ctx context.Context, tx *sql.Tx) error {
        _ = pgtenant.PinOrg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 3: a declaration-shaped line inside a string literal is not a
# declaration. The fake ``pinText`` const must not resolve, so the real read
# stays unpinned.
    "FAKE_CONST_IN_STRING": go(GO_PACKAGE, SQL_IMPORTS, """
    var banner = "" + `
    var pinText = "SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)"
    `

    func ReadAgents(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, pinText)
        if err != nil {
            return err
        }
        _, err = db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 4: an exported method delegates through a receiver method call
# (``s.readAgents``) to a helper that reads through the same transaction. The
# method call is a caller edge, so the helper cannot inherit the no-caller
# exemption and its unpinned read is reported.
    "METHOD_CALLER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct {
        tx *sql.Tx
    }

    func (s *txStore) ReadAgents(ctx context.Context) error {
        return s.readAgents(ctx)
    }

    func (s *txStore) readAgents(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 5: a name declared inside a struct or interface type in a grouped
# ``var (...)`` is not a binding. ``pinSQL`` there names a struct field and an
# interface method, not a local, so the package const must still resolve and the
# function stays pinned.
    "GROUPED_STRUCT_FIELD_NOT_A_SHADOW": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadPastStructField(ctx context.Context, tx *sql.Tx) error {
        var (
            scan = struct {
                pinSQL string
            }{}
            hook interface {
                pinSQL() string
            }
        )
        _ = scan
        _ = hook
        if _, err := tx.ExecContext(ctx, pinSQL); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Control for the struct-field case: a genuine binding at the group's top level
# still shadows the package const, even with a same-named struct field above it.
    "GROUPED_STRUCT_FIELD_WITH_REAL_BINDING": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadWithStructFieldAndBinding(ctx context.Context, tx *sql.Tx) error {
        var (
            scan = struct {
                pinSQL string
            }{}
            pinSQL = `SELECT id FROM ibex_core.agents`
        )
        _ = scan
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }
"""),

# Finding 6: a GUC write carries its own evidence. The ``AS org_id`` column
# alias only stops the literal from matching the full pin-statement grammar; it
# does not stop the call from writing the GUC, so the unpinned write is flagged.
    "ALIASED_GUC_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SetOrgWithAlias(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true) AS org_id`, orgID)
        return err
    }
"""),

# Control for the split detection: role plus GUC still pin, here with the GUC
# supplied by a package const resolved into the Exec argument.
    "ROLE_AND_CONST_GUC_PAIR": go(GO_PACKAGE, SQL_IMPORTS, """
    const orgGUC = `SELECT set_config('app.current_org_id', $1, true)`

    func ReadAsApp(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, orgGUC, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# A log line that names the GUC call inside prose is not a GUC write. The
# substring ``set_config('app.current_org_id'`` appears, but the literal does not
# start with a ``set_config`` call, so the function executes no SQL and passes.
    "LOG_LINE_MENTIONING_SET_CONFIG": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogRunFailure(ctx context.Context, db *sql.DB) error {
        log.Print("failed to run set_config('app.current_org_id', $1, true)")
        return nil
    }
"""),

# Control for the log-line fix: a genuine ``set_config`` call is still a GUC
# write even when it carries no role pin, so the unpinned write is flagged.
    "REAL_SET_CONFIG_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SetOrgDirect(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""),

# Review finding: a package const whose value is a commented-out pin call is not
# a pin. The const is resolved as the SQL argument, and the guard used to append
# its comment text to the pin evidence. The read beside it stays unpinned.
    "COMMENTED_PIN_ORG_CONST": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `/* replaces pgtenant.PinOrg(ctx, tx, orgID) */`

    func ReadWithCommentedPin(ctx context.Context, db *sql.DB) error {
        if _, err := db.QueryContext(ctx, pinSQL); err != nil {
            return err
        }
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Review finding: a commented-out role pin does not pair with a real GUC write.
# The ``set_config`` call is live, so the unpinned write is still flagged.
    "COMMENTED_ROLE_WITH_REAL_GUC": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadWithCommentedRole(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx,
            `/* SET LOCAL ROLE ibex_app */ SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Control: a leading comment before a genuine role pin is still a pin. The
# statement survives comment stripping, so role plus GUC still passes.
    "LEADING_COMMENT_BEFORE_REAL_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAsAppWithPrefix(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `/* prefix */ SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Review finding: the leading-comment regex backtracked over every grouping of
# adjacent block comments. This literal chains 200 of them before a non-statement
# read, the shape that drove the old pattern into exponential backtracking.
    "CHAINED_BLOCK_COMMENTS_READ": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        """
    func ReadAfterCommentChain(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `""",
        _CHAINED_COMMENTS,
        """ SELECT id FROM ibex_core.agents`)
        return err
    }
""",
    ),
}


class PinRuleRegressionTests(unittest.TestCase):
    """The S08 pin-rule findings; each test asserts the guard's verdict."""

    def test_a_cast_bind_guc_write_without_a_pin_is_flagged(self) -> None:
        result = run_guard(FIXTURES["CAST_GUC_WITHOUT_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("writes app.current_org_id", result.stderr)

    def test_a_cast_bind_guc_write_behind_a_role_pin_passes(self) -> None:
        result = run_guard(FIXTURES["CAST_ROLE_PIN_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_prose_cast_log_line_is_not_a_guc_write(self) -> None:
        result = run_guard(FIXTURES["CAST_PROSE_LOG_BESIDE_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("reads or writes ibex_core.agents", result.stderr)
        self.assertNotIn("writes app.current_org_id", result.stderr)

    def test_a_discarded_pin_function_value_does_not_pin(self) -> None:
        result = run_guard(FIXTURES["DISCARDED_PIN_VALUE"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithoutPin", result.stderr)

    def test_a_declaration_inside_a_string_is_not_a_const(self) -> None:
        result = run_guard(FIXTURES["FAKE_CONST_IN_STRING"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadAgents", result.stderr)
        self.assertIn("reads or writes ibex_core.agents", result.stderr)

    def test_a_receiver_method_call_is_a_caller_edge(self) -> None:
        result = run_guard(FIXTURES["METHOD_CALLER_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("readAgents", result.stderr)

    def test_a_missing_file_does_not_stop_scanning_the_surviving_file(self) -> None:
        result = run_guard_with_missing(FIXTURES["DISCARDED_PIN_VALUE"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertNotIn("Traceback", result.stderr, report(result))
        self.assertIn("gone.go", result.stderr, report(result))
        self.assertIn("ReadWithoutPin", result.stderr, report(result))
        self.assertIn("reads or writes ibex_core.agents", result.stderr, report(result))

    def test_a_caller_git_index_does_not_capture_the_scratch_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            decoy = Path(directory)
            (decoy / "index").write_bytes(b"not a git index")
            captured = {
                "GIT_INDEX_FILE": str(decoy / "index"),
                "GIT_DIR": str(decoy / "decoy.git"),
                "GIT_WORK_TREE": str(decoy),
            }
            with mock.patch.dict(os.environ, captured):
                result = run_guard(FIXTURES["CAST_ROLE_PIN_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_grouped_struct_field_does_not_shadow_a_package_const(self) -> None:
        result = run_guard(FIXTURES["GROUPED_STRUCT_FIELD_NOT_A_SHADOW"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_genuine_grouped_binding_still_shadows_a_package_const(self) -> None:
        result = run_guard(FIXTURES["GROUPED_STRUCT_FIELD_WITH_REAL_BINDING"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithStructFieldAndBinding", result.stderr)

    def test_an_aliased_guc_write_without_a_role_pin_is_flagged(self) -> None:
        result = run_guard(FIXTURES["ALIASED_GUC_WITHOUT_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("writes app.current_org_id", result.stderr)

    def test_a_role_and_guc_pair_still_passes(self) -> None:
        result = run_guard(FIXTURES["ROLE_AND_CONST_GUC_PAIR"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_log_line_mentioning_set_config_is_not_a_guc_write(self) -> None:
        result = run_guard(FIXTURES["LOG_LINE_MENTIONING_SET_CONFIG"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_real_set_config_call_is_still_a_guc_write(self) -> None:
        direct = run_guard(FIXTURES["REAL_SET_CONFIG_WITHOUT_PIN"])
        self.assertEqual(direct.returncode, 1, report(direct))
        self.assertIn("writes app.current_org_id", direct.stderr)

        aliased = run_guard(FIXTURES["ALIASED_GUC_WITHOUT_PIN"])
        self.assertEqual(aliased.returncode, 1, report(aliased))
        self.assertIn("writes app.current_org_id", aliased.stderr)

        control = run_guard(FIXTURES["ROLE_AND_CONST_GUC_PAIR"])
        self.assertEqual(control.returncode, 0, report(control))

    def test_a_commented_pin_call_in_a_const_is_not_a_pin(self) -> None:
        result = run_guard(FIXTURES["COMMENTED_PIN_ORG_CONST"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithCommentedPin", result.stderr)
        self.assertIn("reads or writes ibex_core.agents", result.stderr)

    def test_a_commented_role_pin_does_not_hide_a_real_guc_write(self) -> None:
        result = run_guard(FIXTURES["COMMENTED_ROLE_WITH_REAL_GUC"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithCommentedRole", result.stderr)
        self.assertIn("writes app.current_org_id", result.stderr)

    def test_a_leading_comment_before_a_real_pin_still_passes(self) -> None:
        result = run_guard(FIXTURES["LEADING_COMMENT_BEFORE_REAL_PIN"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_chain_of_block_comments_does_not_stall_the_guard(self) -> None:
        result = run_guard(FIXTURES["CHAINED_BLOCK_COMMENTS_READ"], timeout=10)
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadAfterCommentChain", result.stderr)
