#!/usr/bin/env python3
"""Later-statement regression fixtures for ``check-tenant-pin.py`` tests."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, TENANT_IMPORTS, go

def _fill(template: str, *replacements: tuple[str, str]) -> str:
    """Substitute fixture placeholders on a variable (not a formatted SQL literal)."""
    result = template
    for old, new in replacements:
        result = result.replace(old, new)
    return result


_DEEP_PARENS = "(" * 1200 + "true" + ")" * 1200
_MANY_ROWS = (
    "(set_config('app.current_org_id', 'acme', true)), "
    + ", ".join(["(1)"] * 1499)
)
_MANY_CTES = ", ".join(f"c{i} AS (SELECT {i})" for i in range(1000))
_MANY_CTES_TAIL = ", ".join(f"c{i} AS (SELECT {i})" for i in range(1, 1000))
_DEEP_1500 = "(" * 1500 + "true" + ")" * 1500
_DEEP_MALFORMED_READ_BODY = _fill(
    """
    func DeepMalformedPinRead(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `MERGE INTO local USING (SELECT __DEEP_1500__) s BROKEN ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
""",
    ("__DEEP_1500__", _DEEP_1500),
)
_DEEP_MALFORMED_WRITE_BODY = _fill(
    """
    func DeepMalformedWrite(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON set_config('app.current_org_id', 'acme', true) = 'acme' WHEN MATCHED THEN UPDATE SET y = __DEEP_1500__`)
        return err
    }
""",
    ("__DEEP_1500__", _DEEP_1500),
)
_DEEP_MALFORMED_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    _DEEP_MALFORMED_READ_BODY + _DEEP_MALFORMED_WRITE_BODY,
)
_DEEP_MERGE_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    _fill(
        """
    func MergeDeepParenStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON __DEEP_PARENS__ WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func MergeManyRowsStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN NOT MATCHED THEN INSERT (y) VALUES __MANY_ROWS__`)
        return err
    }
""",
        ("__DEEP_PARENS__", _DEEP_PARENS),
        ("__MANY_ROWS__", _MANY_ROWS),
    ),
)
_DEEP_CTE_UNPINNED_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    _fill(
        """
    func WithDeepCteSelectSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH __MANY_CTES__ SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
""",
        ("__MANY_CTES__", _MANY_CTES),
    ),
)
_DEEP_CTE_PINNED_FIXTURE = go(
    GO_PACKAGE,
    TENANT_IMPORTS,
    _fill(
        """
    func PinnedWithDeepCteSelectSetConfig(
        ctx context.Context, tx *sql.Tx, orgID uuid.UUID,
    ) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx,
            `WITH __MANY_CTES__ SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
""",
        ("__MANY_CTES__", _MANY_CTES),
    ),
)
_DEEP_CTE_MERGE_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    _fill(
        """
    func WithDeepCteMergeSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH c0 AS (MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)), __MANY_CTES_TAIL__ SELECT * FROM c0`)
        return err
    }
""",
        ("__MANY_CTES_TAIL__", _MANY_CTES_TAIL),
    ),
)

LATER_STATEMENT_FIXTURES: dict[str, str] = {
    "GUC_LATER_STATEMENT_REVIEW_VALID_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteExplainTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN SELECT 1`)
        return err
    }

    func WriteAnalyzeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); ANALYZE t (a)`)
        return err
    }

    func WriteInsertReturningTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) RETURNING id`)
        return err
    }

    func WriteInsertConflictTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT DO NOTHING`)
        return err
    }

    func WriteDeleteUsingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local USING local2 WHERE true`)
        return err
    }

    func WriteWithUpdateTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (SELECT 1) UPDATE local SET x = 1`)
        return err
    }

    func WriteSetSessionRoleTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET SESSION ROLE foo`)
        return err
    }

    func WriteSetSessionTimeZoneTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET SESSION TIME ZONE 'UTC'`)
        return err
    }

    func WriteSetSearchPathTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET search_path TO public`)
        return err
    }

    func WriteSetNegativeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET x = -1`)
        return err
    }

    func WriteLockNowaitTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); LOCK local IN SHARE MODE NOWAIT`)
        return err
    }

    func WriteCopyColumnsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); COPY local (a) FROM STDIN`)
        return err
    }

    func WriteCommitWorkChainTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); COMMIT WORK AND CHAIN`)
        return err
    }

    func WriteDoLanguageTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DO LANGUAGE 'plpgsql' $$x$$`)
        return err
    }

    func WriteBeginModesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); BEGIN ISOLATION LEVEL READ COMMITTED, READ ONLY`)
        return err
    }

    func WriteDeleteUsingJoinTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local USING local2 JOIN local3 ON local2.id = local3.id WHERE local.id = local2.id`)
        return err
    }

    func WriteDeleteUsingSubqueryTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local USING (SELECT id FROM local2) s WHERE local.id = s.id`)
        return err
    }

    func WriteInsertSelectConflictTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local SELECT 1 ON CONFLICT DO NOTHING`)
        return err
    }

    func WriteInsertParenSelectTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local (SELECT 1)`)
        return err
    }

    func WriteSetMultiValueTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET search_path TO public, pg_catalog`)
        return err
    }

    func WriteSetMultiAssignTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET search_path = ibex_core, pg_temp`)
        return err
    }

    func WriteSetConstraintsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET CONSTRAINTS ALL DEFERRED`)
        return err
    }

    func WriteSetSnapshotTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TRANSACTION SNAPSHOT 'x'`)
        return err
    }

    func WriteCopyFromStdinTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); COPY local FROM STDIN`)
        return err
    }

    func WriteDeleteUsingGroupTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local USING (ONLY local2 JOIN local3 ON true) WHERE local.id = local2.id`)
        return err
    }

    func WriteInsertParenValuesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local (VALUES (1))`)
        return err
    }

    func WriteInsertParenTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local (TABLE local2)`)
        return err
    }

    func WriteInsertConstraintConflictTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT ON CONSTRAINT local_pkey DO NOTHING`)
        return err
    }

    func WriteInsertReturningAliasTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) RETURNING id AS new_id`)
        return err
    }

    func WriteUpdateReturningAliasTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); UPDATE local SET x = 1 RETURNING id AS new_id`)
        return err
    }

    func WriteSetClientMessagesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET client_min_messages TO warning`)
        return err
    }

    func WriteSetNamesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET NAMES 'UTF8'`)
        return err
    }

    func WriteStartTransactionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); START TRANSACTION`)
        return err
    }

    func WriteEndTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); END`)
        return err
    }

    func WriteAbortTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); ABORT`)
        return err
    }

    func WriteResetSessionAuthTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET SESSION AUTHORIZATION`)
        return err
    }

    func WritePrepareTypesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); PREPARE p (int[]) AS SELECT $1`)
        return err
    }

    func WriteReturningQualifiedStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) RETURNING local.*`)
        return err
    }

    func WriteUpdateQualifiedStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); UPDATE local SET x = 1 RETURNING local.*`)
        return err
    }

    func WriteDeleteQualifiedStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local RETURNING local.*`)
        return err
    }

    func WriteInsertSelectStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local SELECT local2.* FROM local2`)
        return err
    }
"""),

    "GUC_LATER_STATEMENT_REVIEW_PROSE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TailSetTransactionProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET TRANSACTION READ failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSessionCharacteristicsProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET SESSION CHARACTERISTICS failed to apply`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailLockInProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); LOCK t IN failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailMergeProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); MERGE INTO t USING s ON failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailBeginProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); BEGIN read write transaction`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailUpdateMissingEqualsProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); UPDATE failed set x`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailDeleteWhereAliasProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DELETE FROM t AS where`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailExplainProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); EXPLAIN failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailResetSessionProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); RESET SESSION failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailResetLocalProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); RESET LOCAL failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailCopyWrongStdinProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); COPY failed TO stdin`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailCopyWrongStdoutProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); COPY failed FROM stdout`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSetConstraintsProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET CONSTRAINTS could not be deferred`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailLockNowaitProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); LOCK failed nowait`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailUsingAliasTableProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DELETE FROM local USING a table`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailDeleteAliasKeywordProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DELETE FROM local AS current_user`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSetNamesProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET NAMES failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailConstraintsNotProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET CONSTRAINTS not deferred`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailReturningStarAliasProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); INSERT INTO local VALUES (1) RETURNING * failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "GUC_LATER_STATEMENT_MERGE_AND_CTE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteMergeUpdateSetTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = 1`)
        return err
    }

    func WriteMergeUpdateSetConfigTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteMergeInsertTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN NOT MATCHED THEN INSERT (y) VALUES (1)`)
        return err
    }

    func WriteMergeInsertByTargetTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN NOT MATCHED BY TARGET THEN INSERT (y) VALUES (1)`)
        return err
    }

    func WriteMergeDeleteTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE`)
        return err
    }

    func WriteMergeBySourceDeleteTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN NOT MATCHED BY SOURCE THEN DELETE`)
        return err
    }

    func WriteMergeConditionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED AND local.y = local2.y THEN UPDATE SET y = 1`)
        return err
    }

    func WriteMergeReturningTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE RETURNING y`)
        return err
    }

    func WriteMergeUsingSubqueryTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING (SELECT 1 AS id) s ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteMergeUsingQueryAliasColumnsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING (SELECT 1 AS id) s (id) ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteWithThenMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (SELECT 1) MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteExplainMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteExplainAnalyzeMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN ANALYZE MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WritePrepareAsMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); PREPARE p AS MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func WriteWithUpdateDataModifyingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (UPDATE local SET y = 1 RETURNING y) SELECT * FROM x`)
        return err
    }

    func WriteWithInsertDataModifyingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (INSERT INTO local (y) VALUES (1) RETURNING y) SELECT * FROM x`)
        return err
    }

    func WriteWithDeleteDataModifyingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (DELETE FROM local RETURNING y) SELECT * FROM x`)
        return err
    }

    func WriteWithMergeDataModifyingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING RETURNING y) SELECT * FROM x`)
        return err
    }
"""),

    "GUC_MERGE_STARTER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func MergeUpdateSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func MergeInsertSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN NOT MATCHED THEN INSERT (y) VALUES (set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func MergeOnSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON set_config('app.current_org_id', 'acme', true) IS NOT NULL WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func MergeConditionSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED AND local.y = set_config('app.current_org_id', 'acme', true) THEN UPDATE SET y = 1`)
        return err
    }

    func ExplainMergeSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ExplainAnalyzeMergeSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN ANALYZE MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func PrepareAsMergeSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WithThenMergeSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WithCteMergeBodySetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH c AS (MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)) SELECT * FROM c`)
        return err
    }

    func WithThenUpdateSetConfigStarter(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) UPDATE local SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_MERGE_DEEP_SHAPES_UNPINNED": _DEEP_MERGE_FIXTURE,

    "GUC_WITH_DEEP_CTE_SELECT_UNPINNED": _DEEP_CTE_UNPINNED_FIXTURE,

    "GUC_WITH_DEEP_CTE_MERGE_UNPINNED": _DEEP_CTE_MERGE_FIXTURE,

    "GUC_WITH_DEEP_CTE_PINNED_CLEAN": _DEEP_CTE_PINNED_FIXTURE,

    "GUC_MERGE_DEEP_MALFORMED_UNPINNED": _DEEP_MALFORMED_FIXTURE,

    "GUC_MERGE_SHALLOW_MALFORMED_CONTROLS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ShallowMalformedPinRead(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `MERGE INTO local USING (SELECT (true)) s BROKEN ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ShallowMalformedWrite(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON set_config('app.current_org_id', 'acme', true) = 'acme' WHEN MATCHED THEN UPDATE SET y = (true)`)
        return err
    }
"""),

    "GUC_COPY_MERGE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteCopyMergeUpdateSetTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET c = set_config('app.current_org_id', 'acme', true) RETURNING *) TO STDOUT`)
        return err
    }

    func WriteCopyMergeOnSetConfigTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (MERGE INTO local USING local2 ON set_config('app.current_org_id', 'acme', true) IS NOT NULL WHEN MATCHED THEN DO NOTHING) TO STDOUT`)
        return err
    }
"""),

    "GUC_COPY_MERGE_PINNED_CLEAN": go(GO_PACKAGE, TENANT_IMPORTS, """
    func PinnedCopyMergeShape(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx,
            `COPY (MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET c = set_config('app.current_org_id', 'acme', true) RETURNING *) TO STDOUT`)
        return err
    }
"""),

    "GUC_COPY_MERGE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyMergeProseOnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (MERGE INTO local USING local2 ON failed to execute WHEN MATCHED THEN UPDATE SET c = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyMergeMalformedTargetClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (MERGE INTO failed to execute USING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertResidualClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }
"""),

    "GUC_WRAPPER_ARRAY_EXPRESSIONS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteExplainArrayExpression(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN ANALYZE SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WritePrepareArrayExpression(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteWithCteArrayExpression(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT ARRAY[1]) SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteWithLeadingArrayExpression(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainSimpleExpression(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN ANALYZE SELECT 1, set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_WRAPPER_ARRAY_EXPRESSIONS_PINNED_CLEAN": go(GO_PACKAGE, TENANT_IMPORTS, """
    func PinnedArrayExpressions(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `EXPLAIN ANALYZE SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `PREPARE p AS SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `WITH x AS (SELECT ARRAY[1]) SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx,
            `WITH x AS (SELECT 1) SELECT ARRAY[1], set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_LATER_STATEMENT_MERGE_AND_CTE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func TailMergeMissingUsingClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func TailMergeMissingOnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func TailMergeProseOnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO t USING s ON failed to execute`)
        return err
    }

    func TailMergeMissingThenClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED DO NOTHING`)
        return err
    }

    func TailMergeBadActionClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN BOGUS`)
        return err
    }

    func TailMergeTrailingJunkClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING trailing prose`)
        return err
    }

    func MergeStarterProseOnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON failed to execute WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func MergeStarterMissingThenClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func TailWithDataModifyingProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (UPDATE failed to execute) SELECT * FROM x`)
        return err
    }

    func TailWithDeleteMissingFromClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (DELETE local RETURNING y) SELECT * FROM x`)
        return err
    }

    func TailWithMergeBadActionClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (MERGE INTO local USING local2 ON true WHEN MATCHED THEN BOGUS) SELECT * FROM x`)
        return err
    }

    func ExplainMergeMalformedProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN MERGE INTO failed to execute USING set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ExplainMergeMissingUsingProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN MERGE INTO local ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func PrepareMergeMalformedProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS MERGE INTO failed to execute USING set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WithThenMergeProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) MERGE INTO t USING s ON failed to execute WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WithCteMergeBodyProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH c AS (MERGE INTO local USING local2 ON failed to execute THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true)) SELECT * FROM c`)
        return err
    }

    func MergeUsingQueryAliasMissingOnProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING (SELECT 1) s (id) ON failed to execute WHEN MATCHED THEN DO NOTHING`)
        return err
    }
"""),

    "GUC_LATER_STATEMENT_CREATE_DECLARE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteCreateAsSelectTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS SELECT 1`)
        return err
    }

    func WriteCreateAsParenSelectTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1)`)
        return err
    }

    func WriteCreateAsTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS TABLE local`)
        return err
    }

    func WriteDeclareCursorTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR SELECT 1`)
        return err
    }

    func WriteDeclareCursorParenTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (SELECT 1)`)
        return err
    }

    func WriteDeclareHoldTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR WITH HOLD FOR TABLE local`)
        return err
    }

    func WriteCreateAsGroupedTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (TABLE local)`)
        return err
    }

    func WriteCreateAsDoubleGroupedTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS ((TABLE local))`)
        return err
    }

    func WriteCreateAsGroupedValuesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (VALUES (1))`)
        return err
    }

    func WriteDeclareGroupedTableTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (TABLE local)`)
        return err
    }

    func WriteDeclareGroupedValuesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (VALUES (1))`)
        return err
    }
"""),

    "GUC_LATER_STATEMENT_CREATE_DECLARE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateTailMissingQueryClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS failed to execute`)
        return err
    }

    func CreateTailMissingAsClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateTailMissingTargetClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE AS SELECT 1`)
        return err
    }

    func DeclareTailMissingForClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR SELECT 1`)
        return err
    }

    func DeclareTailProseQueryClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR failed to execute`)
        return err
    }

    func CreateGroupedTableProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (TABLE failed to execute)`)
        return err
    }

    func DeclareGroupedTableProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (TABLE failed to execute)`)
        return err
    }

    func CreateGroupedUnclosedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (TABLE local`)
        return err
    }

    func CreateGroupedExtraCloseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (TABLE local))`)
        return err
    }
"""),
    "GUC_LATER_STATEMENT_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteParenSemicolonTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT (set_config('app.current_org_id', 'acme', true)); SELECT 1`)
        return err
    }

    func WriteCallTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CALL public.foo()`)
        return err
    }

    func WriteSetRoleTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET ROLE foo`)
        return err
    }

    func WriteSetTimeZoneTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE 'UTC'`)
        return err
    }

    func WriteSetTransactionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TRANSACTION READ ONLY`)
        return err
    }

    func WriteResetTimeZoneTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET TIME ZONE`)
        return err
    }

    func WriteLockTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); LOCK t`)
        return err
    }

    func WriteTruncateCascadeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); TRUNCATE t CASCADE`)
        return err
    }

    func WritePrepareTransactionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); PREPARE TRANSACTION 'x'`)
        return err
    }

    func WriteTableStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); TABLE foo *`)
        return err
    }

    func WriteInsertTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1)`)
        return err
    }

    func WriteDeleteTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DELETE FROM local`)
        return err
    }

    func WriteWithTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); WITH x AS (SELECT 1) SELECT 2`)
        return err
    }

    func WriteValuesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); VALUES (1)`)
        return err
    }

    func WriteCopyTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); COPY local TO STDOUT`)
        return err
    }

    func WriteDoTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DO $$BEGIN NULL; END$$`)
        return err
    }
"""),
}
