#!/usr/bin/env python3
"""GUC-write fixture table for ``check-tenant-pin.py`` regression tests."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

GUC_FIXTURES: dict[str, str] = {
    "GUC_WRITE_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func WriteUpperShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT SET_CONFIG('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteSpaceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT set_config ('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT pg_catalog.set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteBareShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteBareSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `pg_catalog.set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT set_config('app.current_org_id', 'acme', true)) SELECT 1`)
        return err
    }

    func WriteValuesShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `VALUES (set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteStringCommentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT '/*', set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteStringLineCommentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT '--', set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteAfterEstringShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT E'it\'s -- x', set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteAfterEstringBlockShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT E'it\'s /* x', set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteAfterDollarBlockShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT $q$ /* $q$; SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteAfterNestedCommentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `/* outer /* inner */ -- */ SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteMaterializedCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS MATERIALIZED (SELECT set_config('app.current_org_id', 'acme', true)) SELECT 1`)
        return err
    }

    func WriteNotMaterializedCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS NOT MATERIALIZED (SELECT set_config('app.current_org_id', 'acme', true)) SELECT 1`)
        return err
    }

    func WriteQuotedCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH "x" AS (SELECT set_config('app.current_org_id', 'acme', true)) SELECT 1`)
        return err
    }

    func WriteNumericListShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1, set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCountListShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT count(*), set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteDistinctShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT DISTINCT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteSetLocalShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = 'acme'`)
        return err
    }

    func WriteCastShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true)::text`)
        return err
    }

    func WriteParenExprShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT (set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteCoalesceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT coalesce(set_config('app.current_org_id', 'acme', true), '')`)
        return err
    }

    func WriteAliasNoAsShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) x`)
        return err
    }

    func WriteDollarIdentifierShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT alias$$, set_config('app.current_org_id','acme',true) FROM (VALUES (1)) AS t(alias$$)`)
        return err
    }

    func WriteTaggedDollarIdentifierShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT a$tag$, set_config('app.current_org_id', 'acme', true) FROM (VALUES (1)) AS v(a$tag$)`)
        return err
    }

    func WriteQuotedFunctionShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "set_config"('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteQuotedFunctionSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT pg_catalog."set_config"('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteQuotedBothSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "pg_catalog"."set_config"('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteQuotedSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "pg_catalog".set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteEstringGucShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config(E'app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLowerEstringGucShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config(e'app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteUstringGucShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config(U&'app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLowerUstringGucShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config(u&'app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLeadingSemicolonSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `; SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLeadingSemicolonBareShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `; set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLeadingSemicolonTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `; SELECT set_config('app.current_org_id', 'acme', true), 1`)
        return err
    }

    func WriteAfterRejectedQuotedCandidateShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT other. "set_config"('app.current_org_id', $1, true), set_config('app.current_org_id', $1, true)`, "acme")
        return err
    }

    func WriteUpdateNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE t SET x = set_config('app.current_org_id', $1, true) WHERE id = $2`, "acme", "id")
        return err
    }

    func WriteInsertNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO t (x) VALUES (set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteInsertValuesNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO t VALUES (set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteInsertSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO t SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteDeleteNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM t WHERE set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteExplainSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainAnalyzeSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN ANALYZE SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainVerboseSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN VERBOSE SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainParenNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN (SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteParenSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `(SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteLeadingSemicolonParenShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `; (SELECT set_config('app.current_org_id', 'acme', true), 1)`)
        return err
    }

    func WriteDoubleParenSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `((SELECT set_config('app.current_org_id', 'acme', true)))`)
        return err
    }

    func WriteUpdateSemicolonNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE t SET x = 1; SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteDeleteSemicolonNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM t WHERE id = 1; SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteInsertSemicolonNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO t VALUES (1); SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainParenAnalyzeNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN (ANALYZE) SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainParenBuffersNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN (ANALYZE, BUFFERS) SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteExplainParenUpdateNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN (ANALYZE, BUFFERS) UPDATE t SET x = set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCommentLineFormatNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', $1, true) -- %s`)
        return err
    }

    func WriteCommentLineBraceNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', $1, true) -- {}`)
        return err
    }

    func WriteCommentBlockPercentNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', $1, true) /* 10% off */`)
        return err
    }
"""),

    "GUC_EXPRESSION_TAILS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteConcatTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) || ''`)
        return err
    }

    func WriteQuotedAliasShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) AS "org_id"`)
        return err
    }

    func WriteIsNotNullShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteCaseTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT CASE WHEN set_config('app.current_org_id', 'acme', true) IS NOT NULL THEN 'x' ELSE 'y' END`)
        return err
    }

    const constConcatTailSQL = `SELECT set_config('app.current_org_id', 'acme', true) || ''`

    func WriteConstConcatTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, constConcatTailSQL)
        return err
    }

    func WriteAliasSemicolonShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) AS org_id;`)
        return err
    }

    func WriteAliasCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) AS org_id, 1`)
        return err
    }

    func WriteAliasNewlineShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true) AS
org_id`)
        return err
    }

    func WriteCteAliasShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT set_config('app.current_org_id', 'acme', true) AS org_id) SELECT 1`)
        return err
    }

    func WriteQuotedCastTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true)::"text"`)
        return err
    }

    const constQuotedCastTailSQL = `SELECT set_config('app.current_org_id', 'acme', true)::"text"`

    func WriteConstQuotedCastTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, constQuotedCastTailSQL)
        return err
    }

    const constAliasSemicolonSQL = `SELECT set_config('app.current_org_id', 'acme', true) AS org_id;`

    func WriteConstAliasSemicolonShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, constAliasSemicolonSQL)
        return err
    }
"""),

    "QUOTED_GUC_TEXT_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func QuotedTextOnlyGuc(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT 'set_config($$app.current_org_id$$'`)
        return err
    }

    func DollarTextOnlyGuc(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT $$SELECT set_config('app.current_org_id', 'acme', true)$$`)
        return err
    }

    func TaggedDollarTextOnlyGuc(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT $tag$SELECT set_config('app.current_org_id', 'acme', true)$tag$`)
        return err
    }

    func IdentifierTextOnlyGuc(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT 1 AS "set_config('app.current_org_id', 'acme', true)"`)
        return err
    }

    func QuotedUpperFunctionTextOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "SET_CONFIG"('app.current_org_id', 'acme', true)`)
        return err
    }

    func QuotedUpperSchemaTextOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "PG_CATALOG"."set_config"('app.current_org_id', 'acme', true)`)
        return err
    }

    func OtherSchemaQuotedTextOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT other."set_config"('app.current_org_id', 'acme', true)`)
        return err
    }

    func SetLocalEstringValueTextOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SET LOCAL app.current_org_id = E'acme'`)
        return err
    }

    func SetLocalUstringValueTextOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SET LOCAL app.current_org_id = U&'acme'`)
        return err
    }
"""),

    "GUC_PROSE_TAILS_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ConcatTailProseShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) || '' was ignored`)
        return err
    }

    func ArithmeticTailProseShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) + 1 trailing prose`)
        return err
    }

    func IsNullTailProseShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) IS NOT NULL was ignored`)
        return err
    }

    func RepeatedIdentifierTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) || foo bar`)
        return err
    }

    func AliasTailProseShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) AS org_id was ignored`)
        return err
    }
"""),

    "GUC_NESTED_STATEMENT_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ProseUpdateNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseInsertNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseDeleteNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseExplainNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `EXPLAIN failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseUpdateWhereNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE failed where set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseUpdateSetNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE failed set set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseUpdateFormatNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE t SET x = set_config('app.current_org_id', %s, true)`)
        return err
    }

    func ProseUpdateBraceNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `UPDATE t SET x = set_config('app.current_org_id', {}, true)`)
        return err
    }

    func ParenBareCallNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `(set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func ParenSemicolonSelectNestedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `( ; SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }
"""),

    "GUC_WRITE_PINNED_SHAPES_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func PinnedAfterNestedCommentShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `/* outer /* inner */ */ SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedUpperShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT SET_CONFIG('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedSchemaShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT pg_catalog.set_config ('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedCommentValueShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', '/*', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedLineCommentValueShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', '--', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedEstringCommentShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        if _, err := tx.QueryContext(ctx, `SELECT E'it\'s' AS x -- set_config('app.current_org_id', $1, true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedOperatorTailShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) || '' AS "org_id"`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedCteShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `WITH x AS (SELECT set_config('app.current_org_id', 'acme', true)) SELECT 1`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedValuesShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `VALUES (set_config('app.current_org_id', 'acme', true))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedNumericListShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT 1, set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedDistinctShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT DISTINCT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedSetLocalShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SET LOCAL app.current_org_id = 'acme'`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedExpressionShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT coalesce(set_config('app.current_org_id', 'acme', true), '')`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedQuotedFunctionShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT "set_config"('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedQuotedSchemaShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT pg_catalog."set_config"('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedQuotedBothShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT "pg_catalog"."set_config"('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedEstringGucShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT set_config(E'app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedUstringGucShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT set_config(U&'app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedLeadingSemicolonShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `; SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedLeadingSemicolonTailShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `; SELECT set_config('app.current_org_id', 'acme', true), 1`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedCombinedQuotedStatementShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx,
            `SET LOCAL ROLE ibex_app; SELECT "set_config"('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedAfterRejectedQuotedCandidateShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT other. "set_config"('app.current_org_id', $1, true), set_config('app.current_org_id', $1, true)`, "acme"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedUpdateNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `UPDATE t SET x = set_config('app.current_org_id', $1, true) WHERE id = $2`, "acme", "id"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedInsertNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `INSERT INTO t (x) VALUES (set_config('app.current_org_id', 'acme', true))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedInsertValuesNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `INSERT INTO t VALUES (set_config('app.current_org_id', 'acme', true))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedInsertSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `INSERT INTO t SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedDeleteNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `DELETE FROM t WHERE set_config('app.current_org_id', 'acme', true) IS NOT NULL`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedExplainSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `EXPLAIN SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedExplainAnalyzeSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `EXPLAIN ANALYZE SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedExplainVerboseSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `EXPLAIN VERBOSE SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedExplainParenNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `EXPLAIN (SELECT set_config('app.current_org_id', 'acme', true))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedParenSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `(SELECT set_config('app.current_org_id', 'acme', true))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedLeadingSemicolonParenShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `; (SELECT set_config('app.current_org_id', 'acme', true), 1)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedDoubleParenSelectNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `((SELECT set_config('app.current_org_id', 'acme', true)))`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedUpdateSemicolonNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `UPDATE t SET x = 1; SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedDeleteSemicolonNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `DELETE FROM t WHERE id = 1; SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedInsertSemicolonNestedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `INSERT INTO t VALUES (1); SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),
}
