#!/usr/bin/env python3
"""S08 GUC statement-starter and later-grammar regression fixtures."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

S08_FIXTURES: dict[str, str] = {
    "GUC_STATEMENT_STARTER_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func WriteCreateAsSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCreateTempAsSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TEMP TABLE t AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCreateUnloggedAsSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE UNLOGGED TABLE t AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCreateIfNotExistsSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE IF NOT EXISTS s.t AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteCopyQueryStdoutShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT`)
        return err
    }

    func WriteCopyQueryFileShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO '/tmp/out'`)
        return err
    }

    func WriteCopyQueryProgramShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO PROGRAM 'cat'`)
        return err
    }

    func WritePrepareSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WritePrepareTypesSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p (numeric(10,2)) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteDeclareCursorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteDeclareScrollCursorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c SCROLL CURSOR WITH HOLD FOR SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteTripleParenShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `(((SELECT set_config('app.current_org_id', 'acme', true))))`)
        return err
    }

    func WriteQuotedBraceValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'a{}b', true)`)
        return err
    }

    func WriteQuotedPercentValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'a%s', true)`)
        return err
    }

    func WriteQuotedEstringPercentValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', E'a{}b', true)`)
        return err
    }

    func WriteQuotedDollarValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', $$a{}b$$, true)`)
        return err
    }

    func WriteQuotedEscapedQuoteValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'a''{}b', true)`)
        return err
    }

    func WriteQuotedIdentifierBraceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT "a{}b", set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteQuotedValueCommentMarkerShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'a%s', true) -- %s`)
        return err
    }

    func WriteCopyOptionsShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH (FORMAT csv)`)
        return err
    }

    func WriteCopyOptionsHeaderShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH (FORMAT csv, HEADER true, DELIMITER ',')`)
        return err
    }

    func WriteCopyLegacyOptionsShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH CSV HEADER`)
        return err
    }

    func WriteCopyTrailingSemicolonShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT;`)
        return err
    }

    func WriteCopyLaterStatementShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT; SELECT 1`)
        return err
    }

    func WriteCopyLaterResetShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT; RESET LOCAL search_path`)
        return err
    }

    func WriteCopyDoubleParenShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY ((SELECT set_config('app.current_org_id', 'acme', true))) TO STDOUT`)
        return err
    }

    func WriteCopyCteAliasShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (WITH x AS (SELECT 1) SELECT set_config('app.current_org_id', 'acme', true) o) TO STDOUT`)
        return err
    }

    func WriteCreateParenSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteCreateDoubleParenSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS ((SELECT set_config('app.current_org_id', 'acme', true)))`)
        return err
    }

    func WritePrepareParenSelectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS (SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteDeclareParenCursorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR (SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func WriteCopyEstringDelimiterOptionsShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH (DELIMITER E'\t')`)
        return err
    }

    func WriteCopyEstringDelimiterLegacyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH CSV DELIMITER E'\t'`)
        return err
    }

    func WriteEstringProjectionTailShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) || E'x'`)
        return err
    }
"""),

    "GUC_STATEMENT_STARTER_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ProseCreateSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseCreateAsSelectSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS SELECT failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseCreateTailSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS SELECT set_config('app.current_org_id', 'acme', true) was ignored`)
        return err
    }

    func ProseCopySetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseCopyDestinationSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO failed`)
        return err
    }

    func ProseCopyUnclosedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true) TO STDOUT`)
        return err
    }

    func ProsePrepareSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseDeclareSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseDeclareTailSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR SELECT set_config('app.current_org_id', 'acme', true) was ignored`)
        return err
    }

    func UnclosedGroupingSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `(SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func UnclosedDoubleGroupingSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `((SELECT set_config('app.current_org_id', 'acme', true))`)
        return err
    }

    func UnquotedFormatVerbSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', %s, true)`)
        return err
    }

    func UnquotedBraceSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', {}, true)`)
        return err
    }

    func UnquotedTailFormatVerbSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'a%s', true) || %s`)
        return err
    }

    func ProseCopyInvalidOptionSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH (FORMAT failed)`)
        return err
    }

    func ProseCopyLegacyOptionSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH failed`)
        return err
    }

    func ProseCopyLaterSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT; SET failed TO bar`)
        return err
    }

    func ProseCreateParenUnclosedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t AS (SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProsePrepareParenUnclosedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `PREPARE p AS (SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseDeclareParenUnclosedSetConfig(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DECLARE c CURSOR FOR (SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_LATER_SMALL_GRAMMAR_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func WriteResetLocalParameterTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET LOCAL search_path`)
        return err
    }

    func WriteResetSessionParameterTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET SESSION statement_timeout`)
        return err
    }

    func WriteResetLocalQualifiedParameterTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET LOCAL custom.setting`)
        return err
    }

    func WriteSetTimeZoneIntervalTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL '1 hour'`)
        return err
    }

    func WriteSetTimeZoneNegativeTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE -5`)
        return err
    }

    func WriteSetTimeZoneNumberTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE 5`)
        return err
    }

    func WriteSetUnqualifiedToTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET foo TO bar`)
        return err
    }

    func WriteSetUnqualifiedStringToTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET foo TO 'bar'`)
        return err
    }

    func WriteExplainOptionsSelectTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE, BUFFERS) SELECT 1`)
        return err
    }

    func WriteExplainOptionValueTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE true, FORMAT JSON) SELECT 1`)
        return err
    }

    func WriteAnalyzeMultiTargetTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); ANALYZE local, local2`)
        return err
    }

    func WriteAnalyzeMultiTargetColumnsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); ANALYZE local (a), local2 (b)`)
        return err
    }

    func WriteInsertConflictUpdateWhereTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT DO UPDATE SET x = 1 WHERE y = 2`)
        return err
    }

    func WriteInsertConflictUpdateWhereReturningTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT (id) DO UPDATE SET x = 1 WHERE local.y = 2 RETURNING id`)
        return err
    }

    func WriteSetTimeZoneIntervalFieldTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL '1' HOUR`)
        return err
    }

    func WriteSetTimeZoneIntervalPairTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL '1' HOUR TO MINUTE`)
        return err
    }

    func WriteSetTimeZoneSignedIntervalTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL -'1' HOUR`)
        return err
    }

    func WriteExplainSerializeBinaryTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (SERIALIZE binary) SELECT 1`)
        return err
    }

    func WriteExplainBooleanValuesTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE off, COSTS 1, BUFFERS 0) SELECT 1`)
        return err
    }

    func WriteSetClientMessagesErrorTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET client_min_messages TO error`)
        return err
    }

    func WriteSetLogMinMessagesErrorTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET log_min_messages TO error`)
        return err
    }

    func WriteSetSearchPathErrorTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET search_path TO error`)
        return err
    }

    func WriteSetEstringValueTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET foo TO E'bar'`)
        return err
    }
"""),

    "GUC_LATER_SMALL_GRAMMAR_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func TailResetLocalProseControl(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET LOCAL failed`)
        return err
    }

    func TailResetSessionProseControl(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); RESET SESSION failed`)
        return err
    }

    func TailSetUnqualifiedProseControl(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET foo TO bar failed`)
        return err
    }

    func TailSetTimeZoneIntervalProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL failed`)
        return err
    }

    func TailExplainInvalidOptionProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (failed) SELECT 1`)
        return err
    }

    func TailExplainEmptyOptionsProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN () SELECT 1`)
        return err
    }

    func TailExplainTrailingCommaProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE,) SELECT 1`)
        return err
    }

    func TailExplainNestedProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE, BUFFERS) failed to execute SELECT 1`)
        return err
    }

    func TailAnalyzeProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); ANALYZE local, failed to execute`)
        return err
    }

    func TailInsertConflictWhereProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT DO UPDATE SET x = 1 WHERE y = 2 failed`)
        return err
    }

    func TailInsertConflictNothingWhereProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); INSERT INTO local VALUES (1) ON CONFLICT DO NOTHING WHERE y = 2`)
        return err
    }

    func TailSetTimeZoneFieldProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL '1' FORTNIGHT`)
        return err
    }

    func TailExplainAnalyzeValueProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE failed) SELECT 1`)
        return err
    }

    func TailExplainFormatValueProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (FORMAT failed) SELECT 1`)
        return err
    }

    func TailExplainSerializeValueProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (SERIALIZE json) SELECT 1`)
        return err
    }

    func TailExplainMissingCommaProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (ANALYZE BUFFERS) SELECT 1`)
        return err
    }

    func TailSetFailedParameterProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET failed TO bar`)
        return err
    }
"""),

    "PIN_QUOTED_FORMAT_PROSE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadAfterQuotedPercentSPinProse(ctx context.Context, db *sql.DB) error {
        msg := "SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', '%s', true)"
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadAfterQuotedPercentDPinProse(ctx context.Context, db *sql.DB) error {
        msg := "SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', '%d', true)"
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadAfterQuotedBracePinProse(ctx context.Context, db *sql.DB) error {
        msg := "SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', '{}', true)"
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "GUC_KNOWN_LIMIT_SHAPES_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func CopyLeadingLaterSetConfigClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT 1) TO STDOUT; SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func CreateNestedColumnListClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `CREATE TABLE t (a int DEFAULT ((1))) AS SELECT set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ExplainQuotedFormatClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); EXPLAIN (FORMAT 'json') SELECT 1`)
        return err
    }

    func CopyQuotedFormatClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH (FORMAT 'csv')`)
        return err
    }

    func CopyLegacyDelimiterAsClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `COPY (SELECT set_config('app.current_org_id', 'acme', true)) TO STDOUT WITH CSV DELIMITER AS ','`)
        return err
    }

    func SetTimeZoneIntervalPrecisionClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET TIME ZONE INTERVAL '1' SECOND(3)`)
        return err
    }

    func SetFailedEqualsProseClean(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SET failed = bar`)
        return err
    }
"""),
}
