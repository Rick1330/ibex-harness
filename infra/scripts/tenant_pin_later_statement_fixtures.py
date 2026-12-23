#!/usr/bin/env python3
"""Later-statement regression fixtures for ``check-tenant-pin.py`` tests."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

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

    "GUC_LATER_STATEMENT_UNSUPPORTED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func UnsupportedMergeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func UnsupportedExplainOptionsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE, BUFFERS) SELECT 1`)
        return err
    }

    func UnsupportedInsertConflictWhereTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT DO UPDATE SET x = 1 WHERE y = 2`)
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
