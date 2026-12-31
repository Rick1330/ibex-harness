#!/usr/bin/env python3
"""Third-pass P5 fixtures: MERGE tail tri-state, COPY body classification,
primary set-op tails, and bounded LIMIT/OFFSET/FETCH expressions."""

from __future__ import annotations

from tenant_pin_s08_later_fixtures import (
    _deep_func,
    _deep_pin_credit_func,
    _depth_query,
    _fill,
    _terms_query,
)
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

# Pin-credit fixtures are built through _deep_pin_credit_func, which emits
# `SET LOCAL ROLE ibex_app` alongside the GUC write.

_MERGE_SET = (
    "MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET "
    "y = set_config('app.current_org_id', 'acme', true)"
)
_MERGE_CREATE = _MERGE_SET + "; CREATE TABLE t AS __QUERY__"
_MERGE_PREPARE = _MERGE_SET + "; PREPARE p AS __QUERY__"
_WITH_MERGE_CREATE = "WITH x AS (SELECT 1) " + _MERGE_CREATE
_EXPLAIN_MERGE_CREATE = "EXPLAIN " + _MERGE_CREATE
_PREPARE_MERGE_CREATE = "PREPARE p AS " + _MERGE_CREATE


def _merge_literal(template: str, query: str) -> str:
    return _fill(template, ("__QUERY__", query))


def _trailing_nine_query() -> str:
    tail = " LIMIT 1" * 9
    return _fill(
        "(SELECT 1) UNION (SELECT 2)__TAIL__", ("__TAIL__", tail)
    )


def _primary_terms_query(count: int) -> str:
    return _fill(
        "(SELECT set_config('app.current_org_id', 'acme', true))__TAIL__",
        ("__TAIL__", " UNION SELECT 2" * (count - 1)),
    )


def _primary_depth_query(depth: int) -> str:
    return _fill(
        "__OPEN__SELECT set_config('app.current_org_id', 'acme', true)"
        "__CLOSE__ UNION SELECT 2",
        ("__OPEN__", "(" * depth),
        ("__CLOSE__", ")" * depth),
    )


def _copy_grouped(statement: str, groups: int) -> str:
    return _fill(
        "COPY (__OPEN____BODY____CLOSE__) TO STDOUT",
        ("__OPEN__", "(" * groups),
        ("__BODY__", statement),
        ("__CLOSE__", ")" * groups),
    )


_INSERT_SET = (
    "INSERT INTO local VALUES "
    "(set_config('app.current_org_id', 'acme', true))"
)
_MERGE_BODY = (
    "MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET "
    "c = set_config('app.current_org_id', 'acme', true) RETURNING *"
)

S08_TAIL_FIXTURES: dict[str, str] = {
    "S08_MERGE_LATER_INDETERMINATE_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_func(
            "MergeLaterCreateDepth17SetConfig",
            _merge_literal(_MERGE_CREATE, _depth_query(17)),
        )
        + _deep_func(
            "MergeLaterCreateTerms33SetConfig",
            _merge_literal(_MERGE_CREATE, _terms_query(33)),
        )
        + _deep_func(
            "MergeLaterCreateTrailing9SetConfig",
            _merge_literal(_MERGE_CREATE, _trailing_nine_query()),
        )
        + _deep_func(
            "MergeLaterPrepareDepth17SetConfig",
            _merge_literal(_MERGE_PREPARE, _depth_query(17)),
        )
        + _deep_func(
            "MergeLaterPrepareTerms33SetConfig",
            _merge_literal(_MERGE_PREPARE, _terms_query(33)),
        )
        + _deep_func(
            "MergeLaterPrepareTrailing9SetConfig",
            _merge_literal(_MERGE_PREPARE, _trailing_nine_query()),
        )
        + _deep_func(
            "WithMergeLaterDepth17SetConfig",
            _merge_literal(_WITH_MERGE_CREATE, _depth_query(17)),
        )
        + _deep_func(
            "ExplainMergeLaterDepth17SetConfig",
            _merge_literal(_EXPLAIN_MERGE_CREATE, _depth_query(17)),
        )
        + _deep_func(
            "PrepareMergeLaterDepth17SetConfig",
            _merge_literal(_PREPARE_MERGE_CREATE, _depth_query(17)),
        ),
    ),

    "S08_MERGE_LATER_PIN_CREDIT_CLEAN": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "MergeLaterDepth16CertifiedPinRead",
            _merge_literal(_MERGE_CREATE, _depth_query(16)),
        ),
    ),

    "S08_MERGE_LATER_PIN_CREDIT_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "MergeLaterDepth17UncertifiedPinRead",
            _merge_literal(_MERGE_CREATE, _depth_query(17)),
        )
        + _deep_pin_credit_func(
            "MergeLaterTerms33UncertifiedPinRead",
            _merge_literal(_MERGE_CREATE, _terms_query(33)),
        )
        + _deep_pin_credit_func(
            "MergeLaterTrailing9UncertifiedPinRead",
            _merge_literal(_MERGE_CREATE, _trailing_nine_query()),
        ),
    ),

    "S08_MERGE_LATER_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func MergeLaterCreateProseSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION failed to execute`)
        return err
    }

    func WithMergeLaterCreateProseSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) MERGE INTO local USING local2 ON true WHEN MATCHED THEN UPDATE SET y = set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION failed to execute`)
        return err
    }
"""),

    "S08_COPY_BODY_GROUP_BOUNDARY_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_func(
            "CopySixteenGroupInsertSetConfig",
            _copy_grouped(_INSERT_SET, 16),
        )
        + _deep_func(
            "CopySeventeenGroupInsertSetConfig",
            _copy_grouped(_INSERT_SET, 17),
        )
        + _deep_func(
            "CopySixteenGroupMergeSetConfig",
            _copy_grouped(_MERGE_BODY, 16),
        )
        + _deep_func(
            "CopySeventeenGroupMergeSetConfig",
            _copy_grouped(_MERGE_BODY, 17),
        )
        + _deep_func(
            "CopyGroupedInsertOrderBySetConfig",
            "COPY ((INSERT INTO local VALUES "
            "(set_config('app.current_org_id', 'acme', true))) "
            "ORDER BY 1) TO STDOUT",
        )
        + _deep_func(
            "CopyGroupedMergeOrderBySetConfig",
            "COPY ((MERGE INTO local USING local2 ON true WHEN MATCHED THEN "
            "UPDATE SET c = set_config('app.current_org_id', 'acme', true) "
            "RETURNING *) ORDER BY 1) TO STDOUT",
        ),
    ),

    "S08_COPY_BODY_PIN_CREDIT_CLEAN": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "CopySixteenGroupCertifiedPinRead",
            _copy_grouped(_INSERT_SET, 16),
        ),
    ),

    "S08_COPY_BODY_PIN_CREDIT_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "CopySeventeenGroupUncertifiedPinRead",
            _copy_grouped(_INSERT_SET, 17),
        )
        + _deep_pin_credit_func(
            "CopySeventeenGroupMergeUncertifiedPinRead",
            _copy_grouped(_MERGE_BODY, 17),
        )
        + _deep_pin_credit_func(
            "CopyGroupedInsertOrderByUncertifiedPinRead",
            "COPY ((INSERT INTO local VALUES "
            "(set_config('app.current_org_id', 'acme', true))) "
            "ORDER BY 1) TO STDOUT",
        ),
    ),

    "S08_COPY_BODY_MALFORMED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CopyGroupedInsertUnbalancedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true))) ORDER BY 1 TO STDOUT`)
        return err
    }

    func CopyGroupedInsertUnclosedClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((INSERT INTO local VALUES (set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }
"""),

    "S08_PRIMARY_SETOP_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreatePrimaryGroupedSetopSelectSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)) UNION (SELECT 2)`)
        return err
    }

    func CreatePrimaryGroupedSetopTableSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)) UNION (TABLE local)`)
        return err
    }

    func DeclarePrimaryGroupedSetopSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR (SELECT set_config('app.current_org_id', 'acme', true)) UNION (SELECT 2)`)
        return err
    }

    func ExplainPrimaryGroupedSetopSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN SELECT set_config('app.current_org_id', 'acme', true) UNION (SELECT 2)`)
        return err
    }

    func PreparePrimaryLegacySetopSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS SELECT set_config('app.current_org_id', 'acme', true) UNION SELECT 2`)
        return err
    }
"""),

    "S08_PRIMARY_SETOP_BOUNDS_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_func(
            "CreatePrimarySetopTerms33SetConfig",
            "CREATE TABLE t AS " + _primary_terms_query(33),
        )
        + _deep_func(
            "CreatePrimarySetopFirstDepth17SetConfig",
            "CREATE TABLE t AS " + _primary_depth_query(17),
        )
        + _deep_func(
            "CreatePrimarySetopRhsDepth17SetConfig",
            "CREATE TABLE t AS (SELECT set_config('app.current_org_id', "
            "'acme', true)) UNION "
            + "(" * 17
            + "SELECT 2"
            + ")" * 17,
        ),
    ),

    "S08_PRIMARY_SETOP_PIN_CREDIT_CLEAN": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "CreatePrimaryGroupedSetopCertifiedPinRead",
            "CREATE TABLE t AS (SELECT set_config('app.current_org_id', "
            "'acme', true)) UNION (SELECT 2)",
        ),
    ),

    "S08_PRIMARY_SETOP_PIN_CREDIT_UNPINNED": go(
        GO_PACKAGE,
        SQL_IMPORTS,
        _deep_pin_credit_func(
            "CreatePrimaryTerms33UncertifiedPinRead",
            "CREATE TABLE t AS " + _primary_terms_query(33),
        )
        + _deep_pin_credit_func(
            "CreatePrimaryDepth17UncertifiedPinRead",
            "CREATE TABLE t AS " + _primary_depth_query(17),
        ),
    ),

    "S08_PRIMARY_SETOP_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CreatePrimarySetopProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)) UNION failed to execute`)
        return err
    }

    func CreatePrimarySetopDmlClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)) UNION (MERGE INTO local USING local2 ON true WHEN MATCHED THEN DELETE)`)
        return err
    }

    func DeclarePrimarySetopProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR (SELECT set_config('app.current_org_id', 'acme', true)) UNION (SELECT 2) trailing`)
        return err
    }
"""),

    "S08_LIMIT_OFFSET_FETCH_EXPR_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectLimitExprSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) LIMIT 1 + 2`)
        return err
    }

    func SelectOffsetExprSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 1 + 2`)
        return err
    }

    func SelectOffsetExprRowsSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 1 + 2 ROWS`)
        return err
    }

    func SelectFetchExprSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FETCH FIRST 1 + 2 ROWS ONLY`)
        return err
    }

    func SetopLimitOffsetFetchExprSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); CREATE TABLE t AS (SELECT 1) UNION (SELECT 2) LIMIT 1 + 2 OFFSET 1 + 2 ROWS FETCH FIRST 1 + 2 ROWS ONLY`)
        return err
    }
"""),

    "S08_LIMIT_OFFSET_FETCH_EXPR_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectLimitExprProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) LIMIT 1 + failed to execute`)
        return err
    }

    func SelectOffsetExprProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 1 + failed to execute`)
        return err
    }

    func SelectOffsetRowsProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) OFFSET 1 + 2 ROWS trailing`)
        return err
    }

    func SelectFetchExprProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FETCH FIRST 1 + failed to execute ROWS`)
        return err
    }
"""),
}
