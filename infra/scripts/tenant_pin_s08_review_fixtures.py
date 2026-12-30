#!/usr/bin/env python3
"""P5 review fixtures for set-op validation, OFFSET/FETCH, TABLE LHS,
COPY INSERT gaps, conflict-target WHERE, and column-list depth bounds."""

from __future__ import annotations

from tenant_pin_s08_later_fixtures import _fill
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

_COLUMN63 = "(" * 63 + "1" + ")" * 63
_COLUMN64 = "(" * 64 + "1" + ")" * 64
_MALFORMED_PIN_FUNCTION = """    func __NAME__(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `__SQL__`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""


def _malformed_pin_function(name: str, sql: str) -> str:
    return _fill(
        _MALFORMED_PIN_FUNCTION, ("__NAME__", name), ("__SQL__", sql)
    )


S08_REVIEW_FIXTURES: dict[str, str] = {
    "S08_SETOP_OFFSET_FETCH_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectOffsetRowsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 2 ROWS`)
        return err
    }

    func SelectLimitOffsetRowsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) LIMIT 5 OFFSET 2 ROWS`)
        return err
    }

    func GroupedSelectOffsetRowsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `(SELECT set_config('app.current_org_id', 'acme', true)) OFFSET 2 ROWS`)
        return err
    }

    func SetopRhsOffsetRowsFetchRowSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 OFFSET 2 ROWS FETCH FIRST 1 ROW ONLY`)
        return err
    }

    func SetopRhsFetchPercentSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 FETCH FIRST 1 PERCENT ROWS ONLY`)
        return err
    }

    func SetopGroupedOffsetRowsFetchPercentSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION (SELECT set_config('app.current_org_id', 'acme', true)) OFFSET 2 ROWS FETCH FIRST 1 PERCENT ROWS ONLY`)
        return err
    }
"""),

    "S08_SETOP_OFFSET_FETCH_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectOffsetRowsExtraClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 2 ROWS ROWS`)
        return err
    }

    func SelectOffsetRowsProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 2 ROWS failed`)
        return err
    }

    func SelectFetchPercentMalformedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FETCH FIRST 1 PERCENT ROWS`)
        return err
    }

    func SetopFetchRowsMissingOnlyClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 FETCH FIRST 1 ROWS`)
        return err
    }

    func TableSetopNoSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1; CREATE TABLE t AS TABLE local UNION TABLE local2`)
        return err
    }
"""),

    "S08_TABLE_SETOP_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateGroupedTableSetopRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (TABLE local) UNION SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateTableShorthandSetopRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS TABLE local UNION SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateLaterTableSetopSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS TABLE local UNION TABLE local2`)
        return err
    }
"""),

    "S08_SETOP_MALFORMED_PIN_CREDIT_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _malformed_pin_function(
            "MalformedUnionUnionPinRead",
            "CREATE TABLE t AS (SELECT 1) UNION UNION SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedUnionExceptPinRead",
            "CREATE TABLE t AS (SELECT 1) UNION EXCEPT SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedFromUnionPinRead",
            "CREATE TABLE t AS (SELECT 1 FROM UNION SELECT set_config('app.current_org_id', 'acme', true))",
        )
        + _malformed_pin_function(
            "MalformedIntersectUnionPinRead",
            "CREATE TABLE t AS (SELECT 1) INTERSECT UNION SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedSelectUnionPinRead",
            "SELECT UNION SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedUnionAllAllPinRead",
            "CREATE TABLE t AS (SELECT 1) UNION ALL ALL SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedUnionAllDistinctPinRead",
            "CREATE TABLE t AS (SELECT 1) UNION ALL DISTINCT SELECT set_config('app.current_org_id', 'acme', true)",
        )
        + _malformed_pin_function(
            "MalformedUnionParenMergePinRead",
            "CREATE TABLE t AS (SELECT 1) UNION (MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE RETURNING set_config('app.current_org_id', 'acme', true))",
        ),
    ),

    "S08_SETOP_DML_TERMS_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateSetopMergeTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE)`)
        return err
    }

    func CreateSetopInsertTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (INSERT INTO local VALUES (1))`)
        return err
    }

    func CreateSetopUpdateTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (UPDATE local SET y = 1)`)
        return err
    }

    func CreateSetopDeleteTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (DELETE FROM local)`)
        return err
    }

    func CreateSetopBareUpdateTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS SELECT 1 UNION UPDATE local SET y = 1`)
        return err
    }

    func CreateSetopInlineUpdateSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION (UPDATE local SET y = set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func CreateSetopInlineInsertSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)))`)
        return err
    }

    func CreateSetopInlineDeleteSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION (DELETE FROM local WHERE id = set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func PrepareSetopMergeTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); PREPARE p AS (SELECT 1) UNION (MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE)`)
        return err
    }

    func DeclareSetopInsertTermClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (SELECT 1) UNION (INSERT INTO local VALUES (1))`)
        return err
    }
"""),

    "S08_COPY_INSERT_GAPS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyInsertParenSelectSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local (SELECT set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }

    func CopyInsertParenValuesSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local (VALUES (set_config('app.current_org_id', 'acme', true)))) TO STDOUT`)
        return err
    }

    func CopyInsertDefaultValuesReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local DEFAULT VALUES RETURNING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertConstraintUpdateSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT ON CONSTRAINT pk DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertConstraintNothingReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT ON CONSTRAINT pk DO NOTHING RETURNING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertPartialIndexUpdateSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE active DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertPartialIndexNothingReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE active DO NOTHING RETURNING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertDefaultValuesConflictSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local DEFAULT VALUES ON CONFLICT ON CONSTRAINT pk DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyGroupedInsertSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)))) TO STDOUT`)
        return err
    }

    func CopyGroupedMergeSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET c = set_config('app.current_org_id', 'acme', true) RETURNING *)) TO STDOUT`)
        return err
    }
"""),

    "S08_COPY_INSERT_GAPS_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyInsertDefaultValuesBareSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local DEFAULT VALUES set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertPartialIndexProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE failed to execute DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertConstraintProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT ON CONSTRAINT DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyGroupedInsertMalformedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)) trailing)) TO STDOUT`)
        return err
    }

    func CopyInsertParenSelectMalformedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local (SELECT failed to execute set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }
"""),

    "S08_CONFLICT_TARGET_WHERE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func InsertConflictTargetWhereUpdateTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE active DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func InsertConflictTargetWhereNothingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE active DO NOTHING`)
        return err
    }
"""),

    "S08_CONFLICT_TARGET_WHERE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func InsertConflictTargetWhereProseTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE failed to execute DO UPDATE SET y = 1`)
        return err
    }

    func InsertConflictTargetWhereMissingActionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT (id) WHERE active SET y = 1`)
        return err
    }
"""),

    "S08_CREATE_COLUMN_DEPTH_BOUNDARY_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, _fill(
        """
    func CreateColumnDepth64AcceptedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT __COLUMN__) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
""",
        ("__COLUMN__", _COLUMN63),
    )),

    "S08_CREATE_COLUMN_DEPTH_BOUNDARY_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, _fill(
        """
    func CreateColumnDepth65RejectedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT __COLUMN__) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
""",
        ("__COLUMN__", _COLUMN64),
    )),
}
