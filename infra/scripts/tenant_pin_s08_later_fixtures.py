#!/usr/bin/env python3
"""S08 later-grammar fixtures for MULTI action WHERE, set operators, COPY
INSERT bodies, nested CREATE column lists, and bounded deep inputs."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go


def _fill(template: str, *replacements: tuple[str, str]) -> str:
    """Substitute fixture placeholders on a variable (not a formatted literal)."""
    result = template
    for old, new in replacements:
        result = result.replace(old, new)
    return result


_DEEP_COLUMN = "(" * 80 + "1" + ")" * 80
_LATER_DEEP_TEMPLATE = (
    "SELECT set_config('app.current_org_id', 'acme', true); "
    "CREATE TABLE t AS __QUERY__"
)


def _depth_query(depth: int) -> str:
    return _fill(
        "__OPEN__SELECT 1__CLOSE__ UNION SELECT 2",
        ("__OPEN__", "(" * depth),
        ("__CLOSE__", ")" * depth),
    )


def _terms_query(count: int) -> str:
    return _fill(
        "(SELECT 1)__TAIL__",
        ("__TAIL__", " UNION SELECT 2" * (count - 1)),
    )


def _later_query_literal(query: str) -> str:
    return _fill(_LATER_DEEP_TEMPLATE, ("__QUERY__", query))


_RHS200_QUERY = _fill(
    "(SELECT 1) UNION __OPEN__SELECT 2__CLOSE__",
    ("__OPEN__", "(" * 200),
    ("__CLOSE__", ")" * 200),
)
_DEEP_NO_GUC = _fill(
    "SELECT __OPEN__1__CLOSE__",
    ("__OPEN__", "(" * 300),
    ("__CLOSE__", ")" * 300),
)
_DEEP_COPY_INSERT = _fill(
    "COPY (INSERT INTO local VALUES (__OPEN__"
    "set_config('app.current_org_id', 'acme', true)__CLOSE__)) TO STDOUT",
    ("__OPEN__", "(" * 1500),
    ("__CLOSE__", ")" * 1500),
)
_DEEP_EXEC_FUNCTION = """    func __NAME__(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `__LITERAL__`)
        return err
    }
"""
_DEEP_PIN_CREDIT_FUNCTION = """    func __NAME__(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `__LITERAL__`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""


def _deep_func(name: str, literal: str) -> str:
    return _fill(
        _DEEP_EXEC_FUNCTION, ("__NAME__", name), ("__LITERAL__", literal)
    )


def _deep_pin_credit_func(name: str, literal: str) -> str:
    return _fill(
        _DEEP_PIN_CREDIT_FUNCTION,
        ("__NAME__", name),
        ("__LITERAL__", literal),
    )
_PINNED_FUNCTION = """    func __NAME__(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx,
            `__BODY__`)
        return err
    }
"""


def _pinned(name: str, body: str) -> str:
    result = _fill(_PINNED_FUNCTION, ("__NAME__", name), ("__BODY__", body))
    return result


S08_LATER_FIXTURES: dict[str, str] = {
    "S08_MERGE_ACTION_WHERE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func MergeUpdateActionWhereSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1`)
        return err
    }

    func MergeUpdateActionWherePredicateSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = 1 WHERE id = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func MergeDeleteActionWhereLaterSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE WHERE id = 1`)
        return err
    }

    func MergeUpdateActionWhereReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1 RETURNING y`)
        return err
    }

    func ExplainMergeActionWhereSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1`)
        return err
    }

    func WithMergeActionWhereSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1`)
        return err
    }

    func PrepareMergeActionWhereSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1`)
        return err
    }
"""),

    "S08_MERGE_ACTION_WHERE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func MergeUpdateActionWhereProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE failed to execute`)
        return err
    }

    func MergeDeleteActionWhereProseLaterClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE WHERE failed to execute`)
        return err
    }

    func MergeUpdateActionWhereTrailingClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1 trailing garbage`)
        return err
    }

    func MergeDeleteActionWhereTrailingClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE WHERE id = 1 trailing`)
        return err
    }

    func MergeUpdateActionWhereMissingExprClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE`)
        return err
    }
"""),

    "S08_MERGE_ACTION_WHERE_PINNED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, _pinned(
        "PinnedMergeActionWhereUpdate",
        "MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true) WHERE id = 1",
    ) + _pinned(
        "PinnedMergeActionWhereDelete",
        "SELECT set_config('app.current_org_id', 'acme', true); MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE WHERE id = 1",
    )),

    "S08_SETOP_TAIL_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateParenSetopRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateParenSetopAllRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION ALL SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateParenSetopExceptRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) EXCEPT DISTINCT SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateParenSetopFetchTailSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)) INTERSECT SELECT 2 ORDER BY 1 LIMIT 5 OFFSET 0 FETCH FIRST 2 ROWS ONLY`)
        return err
    }

    func CreateParenSetopLaterSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2`)
        return err
    }

    func CreateParenSetopLaterFetchTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 ORDER BY 1 LIMIT 5 OFFSET 0 FETCH FIRST 2 ROWS ONLY`)
        return err
    }

    func CreateParenSetopLaterGroupedRhs(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (SELECT 2) ORDER BY 1`)
        return err
    }

    func DeclareParenSetopLaterSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (SELECT 1) UNION SELECT 2`)
        return err
    }

    func DeclareParenSetopRhsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR (SELECT 1) UNION SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func PrepareParenSetopLaterSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); PREPARE p AS (SELECT 1) INTERSECT ALL SELECT 2`)
        return err
    }
"""),

    "S08_SETOP_TAIL_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateSetopProseRhsClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT 1) UNION failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateSetopLaterTrailingClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 trailing garbage`)
        return err
    }

    func CreateSetopLaterUnclosedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1 UNION SELECT 2`)
        return err
    }

    func CreateSetopLaterMissingRhsClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION`)
        return err
    }

    func CreateSetopFetchMalformedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 FETCH FIRST ROWS`)
        return err
    }

    func CreateSetopFetchTrailingClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 FETCH FIRST 2 ROWS ONLY garbage`)
        return err
    }

    func DeclareSetopProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); DECLARE c CURSOR FOR (SELECT 1) UNION failed to execute`)
        return err
    }
"""),

    "S08_SETOP_TAIL_PINNED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, _pinned(
        "PinnedSetopRhsSetConfig",
        "CREATE TABLE t AS (SELECT 1) UNION SELECT set_config('app.current_org_id', 'acme', true)",
    ) + _pinned(
        "PinnedSetopLaterFetch",
        "SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION SELECT 2 ORDER BY 1 FETCH FIRST 2 ROWS ONLY",
    )),

    "S08_COPY_INSERT_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyInsertValuesSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }

    func CopyInsertReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) RETURNING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertSelectSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertColumnsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local (y) VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }

    func CopyInsertConflictUpdateSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT (id) DO UPDATE SET y = set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertConflictNothingReturningSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (1) ON CONFLICT DO NOTHING RETURNING set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func CopyInsertOptionsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT WITH (FORMAT csv)`)
        return err
    }
"""),

    "S08_COPY_INSERT_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyInsertTrailingBodyClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)) trailing) TO STDOUT`)
        return err
    }

    func CopyInsertBadDestinationClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) TO failed`)
        return err
    }

    func CopyInsertFailedHeaderClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT failed to execute VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }

    func CopyInsertBadReturningClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)) RETURNING failed to execute) TO STDOUT`)
        return err
    }

    func CopyInsertUnclosedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }
"""),

    "S08_COPY_INSERT_PINNED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, _pinned(
        "PinnedCopyInsertValues",
        "COPY (INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) TO STDOUT",
    )),

    "S08_CREATE_NESTED_COLUMN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateNestedDefaultCheckColumnSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1)), b text CHECK (length(b) > 0)) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateNestedTripleColumnSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT (((1))), b text CHECK (length(b) > 0)) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateLaterNestedColumnSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t (a int DEFAULT ((1))) AS SELECT 1`)
        return err
    }
"""),

    "S08_CREATE_NESTED_COLUMN_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreateNestedUnclosedColumnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1)) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateNestedExtraCloseColumnClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1))) AS SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func CreateNestedMissingAsClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1))) SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateNestedTrailingProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1))) AS SELECT set_config('app.current_org_id', 'acme', true) was ignored`)
        return err
    }

    func CreateNestedFailedQueryClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1))) AS failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "S08_CREATE_NESTED_COLUMN_PINNED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, _pinned(
        "PinnedCreateNestedColumn",
        "CREATE TABLE t (a int DEFAULT ((1)), b text CHECK (length(b) > 0)) AS SELECT set_config('app.current_org_id', 'acme', true)",
    )),

    "S08_LATER_GRAMMAR_DEEP_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_func("DeepCopyInsertValuesSetConfig", _DEEP_COPY_INSERT)
        + _deep_func(
            "DeepSetopDepth16SetConfig",
            _later_query_literal(_depth_query(16)),
        )
        + _deep_func(
            "DeepSetopDepth17SetConfig",
            _later_query_literal(_depth_query(17)),
        )
        + _deep_func(
            "DeepSetopTerms32SetConfig",
            _later_query_literal(_terms_query(32)),
        )
        + _deep_func(
            "DeepSetopTerms33SetConfig",
            _later_query_literal(_terms_query(33)),
        )
        + _deep_func(
            "DeepSetopRhs200SetConfig",
            _later_query_literal(_RHS200_QUERY),
        )
        + _deep_func(
            "DeepSetopParens1200SetConfig",
            _later_query_literal(_depth_query(1200)),
        ),
    ),

    "S08_LATER_GRAMMAR_DEEP_CLEAN": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _fill(
            """
    func DeepCreateColumnListClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT __DEEP_COLUMN__) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
""",
            ("__DEEP_COLUMN__", _DEEP_COLUMN),
        )
        + _deep_func("DeepNoGucLiteralClean", _DEEP_NO_GUC),
    ),

    "S08_LATER_GRAMMAR_DEEP_PIN_CREDIT_CLEAN": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "DeepDepth16CertifiedPinRead",
            _later_query_literal(_depth_query(16)),
        ),
    ),

    "S08_LATER_GRAMMAR_DEEP_PIN_CREDIT_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "DeepDepth17UncertifiedPinRead",
            _later_query_literal(_depth_query(17)),
        )
        + _deep_pin_credit_func(
            "DeepTerms33UncertifiedPinRead",
            _later_query_literal(_terms_query(33)),
        ),
    ),
}
