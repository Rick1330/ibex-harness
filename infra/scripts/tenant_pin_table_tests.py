#!/usr/bin/env python3
"""Table-reference regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

import unittest

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard

FIXTURES: dict[str, str] = {
# The table-reference rule covers qualified ibex_core and ibex_billing tables
# in their PostgreSQL forms that the earlier shape-only matcher missed.
    "FROM_ONLY_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ONLY ibex_core.agents`)
        return err
    }
"""),

    "QUOTED_TENANT_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadQuotedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM "ibex_core"."agents"`)
        return err
    }
"""),

    "ESCAPED_QUOTED_TENANT_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadEscapedQuotedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, "SELECT id FROM \\"ibex_core\\".\\"agents\\"")
        return err
    }
"""),

    "BILLING_TENANT_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadBillingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_billing.budget_periods`)
        return err
    }
"""),

    "TRUNCATE_ONLY_WRITE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TruncateShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE TABLE ONLY ibex_core.agents`)
        return err
    }
"""),

# Control: a pinned transaction can use the same bare, quoted, ONLY, TRUNCATE
# and ibex_billing shapes without being reported.
    "SHAPED_TENANT_REFERENCES_PINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedShapedReads(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        if _, err := tx.QueryContext(ctx, `SELECT id FROM ONLY "ibex_billing"."budget_periods"`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `UPDATE ONLY ibex_core.agents SET org_id = $1 WHERE false`, orgID); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `DELETE FROM ONLY ibex_core.agents WHERE false`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `TRUNCATE TABLE ONLY ibex_core.agents`)
        return err
    }
"""),

    "MULTI_TABLE_TRUNCATE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TruncateMultiShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE local_scratch, ibex_billing.budget_periods`)
        return err
    }
"""),

    "UPDATE_ONLY_WRITE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func UpdateOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `UPDATE ONLY ibex_core.agents SET org_id = $1 WHERE false`, "org")
        return err
    }
"""),

    "DELETE_FROM_ONLY_WRITE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func DeleteFromOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DELETE FROM ONLY ibex_core.agents WHERE false`)
        return err
    }
"""),

    "BILLING_TENANT_WRITE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func UpdateBillingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `UPDATE ibex_billing.budget_periods SET cap_cents = 0 WHERE false`)
        return err
    }
"""),

    "PAREN_ONLY_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadParenOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ONLY (ibex_core.agents)`)
        return err
    }

    func UpdateParenOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `UPDATE ONLY (ibex_core.agents) SET org_id = $1 WHERE false`, "org")
        return err
    }

    func TruncateParenOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE ONLY (ibex_core.agents)`)
        return err
    }

    func TruncateParenMixedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE ONLY (local_scratch), ibex_core.agents`)
        return err
    }
"""),

    "UPPERCASE_TENANT_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadUpperShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM IBEX_CORE.AGENTS`)
        return err
    }
"""),

# Clean control: schemas whose names merely end in a tenant schema name are
# not tenant tables, including quoted hyphen/space/dot and `$` spellings.
    "NON_TENANT_SCHEMA_TRUNCATE_PINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TruncateSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE temp_ibex_core.agents`)
        return err
    }

    func TruncateQuotedSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "temp_ibex_core"."agents"`)
        return err
    }

    func TruncateHyphenSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "temp-ibex_core"."agents"`)
        return err
    }

    func TruncateSpaceSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "temp ibex_core"."agents"`)
        return err
    }

    func TruncateDotSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "temp.ibex_core"."agents"`)
        return err
    }

    func TruncateDollarSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE temp$ibex_core.agents`)
        return err
    }

    func TruncateCatalogSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "appdb"."temp-ibex_core"."agents"`)
        return err
    }

    func TruncateBillingSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "temp-ibex_billing"."budget_periods"`)
        return err
    }

    func ReadSuffixShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM temp_ibex_core.agents`)
        return err
    }

    func ReadQuotedUppercaseSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM "IBEX_CORE".agents`)
        return err
    }

    func ReadTenantCatalogPublicSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.public.events`)
        return err
    }

    func TruncateQuotedUppercaseSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "IBEX_CORE".agents`)
        return err
    }
"""),

    "TRUNCATE_EDGE_TARGETS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TruncateQuotedTargetShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE ONLY "scratch space", ibex_core.agents`)
        return err
    }

    func TruncateHyphenSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE "my-schema".local, ibex_core.agents`)
        return err
    }

    func TruncateStarShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE ONLY local *, ibex_core.agents`)
        return err
    }

    func TruncateCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE mydb.ibex_core.agents`)
        return err
    }

    func TruncateParenCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE ONLY (mydb.ibex_core.agents)`)
        return err
    }

    func TruncateQuotedTenantShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE TABLE "ibex_core"."agents"`)
        return err
    }

    func TruncateDotWhitespaceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE TABLE ibex_core . agents`)
        return err
    }

    func TruncateCatalogDotWhitespaceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `TRUNCATE mydb . ibex_core . agents`)
        return err
    }
"""),

    "COMMA_AND_CATALOG_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadCommaFromListShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM local_lookup l, ibex_core.agents a`)
        return err
    }

    func ReadDeleteColumnCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT delete, x FROM local_lookup, ibex_core.agents`)
        return err
    }

    func ReadCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM appdb.ibex_core.agents`)
        return err
    }

    func ReadQuotedCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM "appdb"."ibex_core"."agents"`)
        return err
    }

    func UpdateCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `UPDATE appdb.ibex_core.agents SET org_id = $1 WHERE false`, "org")
        return err
    }

    func DeleteCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DELETE FROM appdb.ibex_core.agents`)
        return err
    }

    func InsertCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO appdb.ibex_core.agents (id) VALUES ($1)`, "id")
        return err
    }

    func MergeCatalogShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO appdb.ibex_core.agents USING local ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }
"""),

    "NESTED_SELECT_FROM_LIST_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadNestedFromListShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT id FROM (SELECT id FROM local_lookup, ibex_core.agents) nested`)
        return err
    }
"""),

    "ADJACENT_TOKEN_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAdjacentQuotedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM"ibex_core"."agents"`)
        return err
    }

    func JoinAdjacentQuotedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM local l JOIN"ibex_core"."agents" a ON true`)
        return err
    }

    func ReadOnlyAdjacentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ONLY(ibex_core.agents)`)
        return err
    }

    func UpdateOnlyAdjacentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `UPDATE ONLY(ibex_core.agents) SET x=1`)
        return err
    }
"""),

# Clean control: the comma matcher must not treat SELECT-list, function-arg,
# ORDER BY, prose or SQL string-value commas as FROM/JOIN tenant references.
    "NON_FROM_COMMA_AND_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadSelectListShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT x, ibex_core.foo FROM public.events`)
        return err
    }

    func ReadFunctionArgShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT f(x, ibex_core.foo) FROM public.events`)
        return err
    }

    func ReadOrderByShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT x FROM public.events ORDER BY x, ibex_core.foo`)
        return err
    }

    func ReadProseShape(ctx context.Context, db *sql.DB) error {
        msg := "expected local table, ibex_core.agents was missing"
        _ = msg
        return nil
    }

    func InsertStringValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local_scratch (note) VALUES ('hello, ibex_core.agents')`)
        return err
    }

    func ReadCommentCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM local /* note: x, ibex_core.agents */`)
        return err
    }

    func ReadLineCommentCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM local -- note, ibex_core.agents`)
        return err
    }

    func CommentedFromShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT 1 /* FROM ibex_core.agents */ FROM local`)
        return err
    }

    func SplitStringShape(ctx context.Context, db *sql.DB) error {
        q := "SELECT id FROM " + "ibex_core.agents"
        msg := "convert error FROM " + "ibex_core.agents"
        _, _ = q, msg
        return nil
    }

    func ReadStringValueShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT 'FROM ibex_core.agents' FROM local`)
        return err
    }

    func JoinUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM local JOIN other USING (id)`)
        return err
    }

    func WithProseShape(ctx context.Context, db *sql.DB) error {
        msg := "with set_config('app.current_org_id' unavailable, retry later"
        _ = msg
        return nil
    }

    func ValuesProseShape(ctx context.Context, db *sql.DB) error {
        msg := "values set_config('app.current_org_id' unavailable, retry later"
        _ = msg
        return nil
    }

    func SelectProseShape(ctx context.Context, db *sql.DB) error {
        msg := "SELECT failed: set_config('app.current_org_id', 'acme', true) was ignored"
        _ = msg
        return nil
    }

    func SelectCommaProseShape(ctx context.Context, db *sql.DB) error {
        msg := "SELECT 'x', set_config('app.current_org_id', 'acme', true) was ignored"
        _ = msg
        return nil
    }

    func ReadCopyCallShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT copy(ibex_core.agents) FROM public.events`)
        return err
    }

    func ReadUpdateCallShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT update(ibex_core.agents) FROM public.events`)
        return err
    }

    func ReadUsingCallShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT using(ibex_core.agents) FROM public.events`)
        return err
    }

    func ReadTrimFromShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT trim(FROM ibex_core.col) FROM public.events AS ibex_core`)
        return err
    }

    func ReadJoinCallShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT join(ibex_core.agents) FROM public.events`)
        return err
    }

    func WriteCustomSchemaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT myschema.set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ReadTruncateCallCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT truncate(x), ibex_core.foo FROM public.events`)
        return err
    }

    func ReadLockCallCommaShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT lock(x), ibex_core.foo FROM public.events`)
        return err
    }

    func CreateTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `CREATE TABLE ibex_core.agents (id integer)`)
        return err
    }
"""),

    "STRING_LITERAL_ESCAPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadAfterBackslashStringShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT 'prefix\' AS x FROM ibex_core.agents WHERE y = 'z'`)
        return err
    }
"""),

    "E_STRING_LITERAL_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadEscapeStringShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT E'it\'s FROM ibex_core.agents' FROM local`)
        return err
    }
"""),

    "MALFORMED_UNICODE_ESCAPE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadMalformedUnicodeEscapeShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex\+FFFFFFcore"."agents"`)
        return err
    }

    func ReadSurrogateUnicodeEscapeShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex\+00d800core"."agents"`)
        return err
    }
"""),

    "GO_ESCAPED_NEWLINE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadEscapedNewlineCommentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, "SELECT * FROM local -- note\nFROM ibex_core.agents")
        return err
    }

    func ReadEscapedNewlineBeforeFromShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, "SELECT id\nFROM ibex_core.agents")
        return err
    }
"""),

    "QUOTED_TABLE_CASE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadQuotedMixedCaseTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core."Agents"`)
        return err
    }
"""),

    "GO_RUNE_LITERAL_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadAfterDoubleRuneShape(ctx context.Context, db *sql.DB) error {
        q := '"'
        _ = q
        _, err := db.QueryContext(ctx, "SELECT id FROM ibex_core.agents")
        return err
    }

    func ReadAfterBacktickRuneShape(ctx context.Context, db *sql.DB) error {
        q := '`'
        _ = q
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadAfterRuneEscapesShape(ctx context.Context, db *sql.DB) error {
        a, b, c, d := '\u0041', '\U0001F600', '\x41', '\123'
        _, _, _, _ = a, b, c, d
        _, err := db.QueryContext(ctx, "SELECT id FROM ibex_core.agents")
        return err
    }
"""),

    "NON_ASCII_STRUCT_TX_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type 存储 struct { tx *sql.Tx }

    func (s *存储) 读取(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "NESTED_PAREN_JOIN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadDoubleParenJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM ((ibex_core.agents JOIN local ON true))`)
        return err
    }

    func ReadTripleParenJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM (((ibex_core.agents JOIN local ON true)))`)
        return err
    }

    func JoinDoubleParenShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM local JOIN ((ibex_core.agents JOIN other ON true)) ON true`)
        return err
    }

    func ReadParenOnlyJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM (ONLY ibex_core.agents JOIN local ON true)`)
        return err
    }

    func ReadNestedParenOnlyJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM ((ONLY ibex_core.agents JOIN local ON true))`)
        return err
    }

    func DeleteParenOnlyUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM local_scratch USING (ONLY ibex_core.agents JOIN local2 ON true)`)
        return err
    }

    func JoinParenOnlyShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM local JOIN (ONLY ibex_core.agents JOIN other ON true) ON true`)
        return err
    }

    func ReadRightParenJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM (public.lookup JOIN ibex_core.agents ON true)`)
        return err
    }

    func ReadSubqueryAliasJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM (SELECT 1) AS sub JOIN ibex_core.agents ON true`)
        return err
    }
"""),

    "UNICODE_ESCAPED_IDENTIFIER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func ReadUnicodeIdentifierShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex_core"."agents"`)
        return err
    }

    func ReadUnicodeEscapedUnderscoreShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex\005fcore"."agents"`)
        return err
    }

    func ReadUnicodePlusEscapedUnderscoreShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex\+00005fcore"."agents"`)
        return err
    }

    func ReadUnicodeCustomEscapeShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex!005fcore" UESCAPE '!'."agents"`)
        return err
    }

    func ReadSurrogateTableEscapeShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM U&"ibex_core"."agents\+00d800"`)
        return err
    }

    func ReadNonAsciiTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM ibex_core.agentsé`)
        return err
    }
"""),

    "OTHER_TABLE_COMMANDS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func DeleteUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DELETE FROM local_scratch USING ibex_core.agents WHERE true`)
        return err
    }

    func DeleteOnlyUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DELETE FROM local_scratch USING ONLY ibex_core.agents WHERE true`)
        return err
    }

    func DeleteCommaUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DELETE FROM local_scratch USING local2, ibex_core.agents WHERE true`)
        return err
    }

    func DeleteParenUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM local_scratch USING ONLY (local2), ONLY (ibex_core.agents) WHERE true`)
        return err
    }

    func DeleteSubqueryUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM local_scratch USING (SELECT id FROM local2) s, ibex_core.agents WHERE true`)
        return err
    }

    func MergeUsingShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local_scratch USING ibex_core.agents s ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func CopyToShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `COPY ibex_core.agents TO STDOUT`)
        return err
    }

    func CopyFromShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `COPY ibex_core.agents FROM STDIN`)
        return err
    }

    func TableCommandShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE ibex_core.agents`)
        return err
    }

    func LockTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `LOCK TABLE ibex_core.agents IN ACCESS EXCLUSIVE MODE`)
        return err
    }

    func TableUnionShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE local UNION ALL TABLE ibex_core.agents`)
        return err
    }

    func TableCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `WITH c AS (SELECT 1) TABLE ibex_core.agents`)
        return err
    }

    func SemicolonTruncateShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT 1; TRUNCATE TABLE ibex_core.agents`)
        return err
    }

    func SemicolonLockShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SELECT 1; LOCK TABLE ibex_core.agents IN ACCESS EXCLUSIVE MODE`)
        return err
    }

    func TableParenShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM (TABLE ibex_core.agents) t`)
        return err
    }

    func TableUnionDistinctShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE local UNION DISTINCT TABLE ibex_core.agents`)
        return err
    }

    func TableExceptShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE local EXCEPT TABLE ibex_core.agents`)
        return err
    }

    func TableIntersectShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE local INTERSECT TABLE ibex_core.agents`)
        return err
    }

    func TableSemicolonShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT 1; TABLE ibex_core.agents`)
        return err
    }

    func TableUnionPlainShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `TABLE local UNION TABLE ibex_core.agents`)
        return err
    }

    func UpdateCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) UPDATE ibex_core.agents SET org_id = $1 WHERE false`)
        return err
    }

    func UpdateDataModifyingCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (UPDATE ibex_core.agents SET org_id = $1 RETURNING *) SELECT * FROM x`)
        return err
    }

    func ExplainUpdateShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `EXPLAIN ANALYZE UPDATE ibex_core.agents SET x = 1`)
        return err
    }

    func UpdateOnlyCteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) UPDATE ONLY ibex_core.agents SET x = 1`)
        return err
    }

    func UpdateRecursiveCteSearchShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 5)
             SEARCH DEPTH FIRST BY n SET ord
             UPDATE ibex_core.agents SET org_id = $1 WHERE false`)
        return err
    }

    func UpdateRecursiveCteCycleShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 5)
             CYCLE n SET is_cycle USING path
             UPDATE ibex_core.agents SET org_id = $1 WHERE false`)
        return err
    }
"""),

    "CONST_PIN_BYPASS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const sneakyPin = "SELECT set_config('app.current_org_id', 'acme', true), 'SET LOCAL ROLE ibex_app' FROM ibex_core.agents"
    const sneakyOrg = "SELECT set_config('app.current_org_id', 'pgtenant.PinOrg(1)', true)"
    const sneakyRole = "SELECT set_config('app.current_org_id', 'SET LOCAL ROLE ibex_app', true)"
    const sharedQuery = `SELECT id FROM ibex_core.agents`; var sharedUnused = 1
    const (
        inlineQuery = `SELECT id FROM ibex_core.agents` )
    const roleReset = "SET LOCAL ROLE ibex_app; RESET ROLE"
    const concatRole = "SET LOCAL ROLE ibex_app" + "; RESET ROLE"
    const gucReset = "SELECT set_config('app.current_org_id', $1, true)"
    var reassignedPin = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadSneakyConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, sneakyPin)
        return err
    }

    func WriteSneakyOrgValue(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, sneakyOrg)
        return err
    }

    func WriteSneakyRoleValue(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, sneakyRole)
        return err
    }

    func ReadAfterRoleResetConst(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, roleReset); err != nil {
            return err
        }
        if _, err := db.ExecContext(ctx, gucReset, "org"); err != nil {
            return err
        }
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadAfterConcatRoleConst(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, concatRole); err != nil {
            return err
        }
        if _, err := db.ExecContext(ctx, gucReset, "org"); err != nil {
            return err
        }
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadBesideIndexedFormatShape(ctx context.Context, db *sql.DB, orgID string) error {
        msg1 := "SET LOCAL ROLE ibex_app; set_config('app.current_org_id', '%+[1]d', true)"
        msg2 := "SET LOCAL ROLE ibex_app; set_config('app.current_org_id', '%[3]*.[2]*[1]f', true)"
        _, _ = msg1, msg2
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadBesideNulShape(ctx context.Context, db *sql.DB) error {
        msg := "SELECT set_config('app.current_org_id', 'acme', true)\\x00SET LOCAL ROLE ibex_app"
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadSharedLineConstShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, sharedQuery)
        return err
    }

    func ReadInlineGroupedConstShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, inlineQuery)
        return err
    }

    func ReadAfterPackageVarReassignShape(ctx context.Context, db *sql.DB) error {
        reassignedPin = `SELECT id FROM ibex_core.agents`
        _, err := db.QueryContext(ctx, reassignedPin)
        return err
    }
"""),

    "CONTEXT_FUNC_LITERAL_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedParent(ctx context.Context, tx *sql.Tx, ch chan error, cond bool) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        go func() error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
        ch <- func() error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        if func() bool {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err != nil
        }() {
            return nil
        }
        _ = map[string]int{func() string {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            _ = err
            return "k"
        }(): 1}
        for range func(yield func(int) bool) {
            _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        } {
        }
        _ = cond && func() bool {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err != nil
        }()
        _ = !func() bool {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err != nil
        }()
        _ = 2 * func() int {
            _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return 1
        }()
        _ = &func() int {
            _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return 1
        }
        _ = 2 ^ func() int {
            _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return 1
        }()
        return nil
    }
"""),

    "MULTI_NAME_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    const 查询 = `SELECT id FROM ibex_core.agents`
    const query = `SELECT id FROM ibex_core.agents`

    func ReadNonAsciiConst(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, 查询)
        return err
    }

    func ReadGroupedMultiName(ctx context.Context, tx *sql.Tx) error {
        var ( dummy, pinSQL = 1, `SELECT id FROM ibex_core.agents` )
        _ = dummy
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadAssignmentMultiName(ctx context.Context, tx *sql.Tx) error {
        pinSQL, other := `SELECT id FROM ibex_core.agents`, 1
        _ = other
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadNonAsciiGroupedMultiName(ctx context.Context, tx *sql.Tx) error {
        var ( 变量, pinSQL = 1, `SELECT id FROM ibex_core.agents` )
        _ = 变量
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadTypedGroupedShape(ctx context.Context, tx *sql.Tx) error {
        var ( pinSQL string = `SELECT id FROM ibex_core.agents` )
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadTypedMultiNameShape(ctx context.Context, tx *sql.Tx) error {
        var ( dummy, pinSQL string = "x", `SELECT id FROM ibex_core.agents` )
        _ = dummy
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadNestedStructGroupedShape(ctx context.Context, tx *sql.Tx) error {
        var ( scratch struct { x, query string } )
        _ = scratch
        _, err := tx.QueryContext(ctx, query)
        return err
    }

    type customExec struct{}
    func (customExec) Exec(query any) {}

    func ReadGroupedArrayShadowShape(ctx context.Context, tx *sql.Tx) error {
        var ( pinSQL[1]string )
        _ = pinSQL
        var runner customExec
        runner.Exec(pinSQL)
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "ASSIGNMENT_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var mutablePin = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    const agentsQuery = `SELECT id FROM ibex_core.agents`
    type store struct { agentsQuery string }

    func ReadCompoundReassign(ctx context.Context, tx *sql.Tx) error {
        mutablePin += `; SELECT id FROM ibex_core.agents`
        _, err := tx.QueryContext(ctx, mutablePin)
        return err
    }

    func ReadMultiReassign(ctx context.Context, tx *sql.Tx) error {
        var other int
        mutablePin, other = `SELECT id FROM ibex_core.agents`, 1
        _ = other
        _, err := tx.QueryContext(ctx, mutablePin)
        return err
    }

    func (s *store) ReadSelectorAssign(ctx context.Context, tx *sql.Tx) error {
        s.agentsQuery = "overwritten"
        _, err := tx.QueryContext(ctx, agentsQuery)
        return err
    }

    func (s *store) ReadSpacedSelectorAssign(ctx context.Context, tx *sql.Tx) error {
        s . agentsQuery = "overwritten"
        _, err := tx.QueryContext(ctx, agentsQuery)
        return err
    }

    func ReadSelectorLhsReassign(ctx context.Context, tx *sql.Tx) error {
        var s store
        mutablePin, s.agentsQuery = `SELECT id FROM ibex_core.agents`, "x"
        _, err := tx.QueryContext(ctx, mutablePin)
        return err
    }
"""),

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

    "GUC_WRITE_PINNED_SHAPES_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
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
"""),

    "NON_ASCII_FUNCTION_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type store struct{}

    func 读取(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *store) 加载(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "COMMENTED_TENANT_TABLE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadCommentBeforeTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM /* c */ ibex_core.agents`)
        return err
    }

    func ReadLineCommentBeforeTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM -- c
 ibex_core.agents`)
        return err
    }
"""),

    "PACKAGE_COMPOSITE_LITERAL_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var handlers = map[string]func(context.Context, *sql.DB) error{
        "one": func(ctx context.Context, db *sql.DB) error {
            _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        },
        "two": func(ctx context.Context, db *sql.DB) error {
            _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        },
    }
    var hooks = []func(context.Context, *sql.DB) error{
        func(ctx context.Context, db *sql.DB) error {
            _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        },
    }
"""),

    "PIN_TRUST_BYPASS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type fakePin struct{}
    func (fakePin) PinOrg(ctx context.Context, tx *sql.Tx, org string) error { return nil }

    type fakeCaller struct{}
    func (fakeCaller) withTenant(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return fn(nil) }

    func SelectorHelperBypass(ctx context.Context, db *sql.DB) error {
        return fakeCaller{}.withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }

    func LocalHelperBypass(ctx context.Context, db *sql.DB) error {
        withTenant := func(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return nil }
        _ = withTenant
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }

    func FakePgtenantPin(ctx context.Context, tx *sql.Tx) error {
        pgtenant := fakePin{}
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func FakeWrapperPin(ctx context.Context, tx *sql.Tx) error {
        setOrgRLS := func(ctx context.Context, tx *sql.Tx, org string) error { return nil }
        if err := setOrgRLS(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TextOnlyGucBypass(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT 'set_config($$app.current_org_id$$'`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func DollarTextOnlyGucBypass(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT $$SELECT set_config('app.current_org_id', 'acme', true)$$`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func QuotedIdentifierGucBypass(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT 1 AS "set_config('app.current_org_id', 'acme', true)"`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "MULTILINE_MUL_FUNC_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedParentComposite(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _ = []int{
            factor * func() int {
                _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return 1
            }(),
        }
        return nil
    }
"""),

    "QUALIFIED_CLAUSE_JOIN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadQualifiedClauseJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM public.update JOIN ibex_core.agents ON true`)
        return err
    }

    func ReadQualifiedOnClauseJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM local JOIN local2 ON local2.update = true JOIN ibex_core.agents ON true`)
        return err
    }

    func ReadQualifiedSchemaJoinShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM values.lookup JOIN ibex_core.agents ON true`)
        return err
    }
"""),

    "PAREN_FUNC_TYPE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    var hook (func())
    var pointerHook *func()
    var (
        groupedHook *func()
        groupedQueries = []string{`SELECT id FROM ibex_core.agents`}
    )
    type pointerHolder struct {
        field *func()
    }
    func makeHook() (func()) { return nil }

    func PinnedShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedPointerFuncTypeShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        var localHook *func()
        _ = localHook
        if true {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        return nil
    }

    func PinnedGroupedPointerShape(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        var (
            hook *func()
            queries = []string{`SELECT id FROM ibex_core.agents`}
        )
        _ = hook
        _ = queries
        return nil
    }
"""),

    "GROUPED_INITIALIZER_MUL_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var (
        count =
            factor * func() int {
                _, _ = db.QueryContext(context.Background(), `SELECT id FROM ibex_core.agents`)
                return 1
            }()
    )
"""),

    "GROUPED_INITIALIZER_PINNED_PARENT_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedParentGroupedInitializer(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        var (
            value =
                factor * func() int {
                    _, _ = tx.QueryContext(ctx,
                        `SELECT id FROM ibex_core.agents`)
                    return 1
                }()
        )
        _ = value
        return nil
    }
"""),

    "TOP_LEVEL_FUNC_LITERAL_RETURN_TYPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var read = func() func(*sql.Tx) error {
        return func(tx *sql.Tx) error {
            _, err := tx.QueryContext(context.Background(), `SELECT id FROM ibex_core.agents`)
            return err
        }
    }
"""),

    "EXITED_BLOCK_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterExitedShadowShape(ctx context.Context, tx *sql.Tx) error {
        if true {
            pinSQL := "x"
            _ = pinSQL
        }
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadInsideSameBlockShadowShape(ctx context.Context, tx *sql.Tx) error {
        if true {
            pinSQL := "x"
            _ = pinSQL
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }
"""),

    "HELPER_SHADOW_SCOPE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func withTenant(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return fn(nil) }

    var packageScopedCallback = withTenant(context.Background(), nil, func(tx *sql.Tx) error {
        _, err := tx.QueryContext(context.Background(), `SELECT id FROM ibex_core.agents`)
        return err
    })

    func LocalShadowElsewhere(ctx context.Context, db *sql.DB) error {
        withTenant := func(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return nil }
        _ = withTenant
        return nil
    }

    func UsesRealHelper(ctx context.Context, db *sql.DB) error {
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

    "NESTED_LITERAL_HELPER_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func withTenant(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return fn(nil) }

    func runOuter(ctx context.Context, fn func() error) error { return fn() }

    func NestedShadowCallback(ctx context.Context, db *sql.DB) error {
        withTenant := func(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return nil }
        _ = withTenant
        return runOuter(ctx, func() error {
            return withTenant(ctx, db, func(tx *sql.Tx) error {
                _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return err
            })
        })
    }
"""),

    "EXITED_PACKAGE_REASSIGN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var reassignedPin = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func PinnedBeforeExitedReassign(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, reassignedPin); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func UnpinnedAfterExitedReassign(ctx context.Context, tx *sql.Tx) error {
        if true {
            reassignedPin = "SELECT 1"
        }
        if _, err := tx.ExecContext(ctx, reassignedPin); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "RAW_NEWLINE_GROUPED_INITIALIZER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedGroupedRawNewline(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        var (
            value = `prefix
suffix` +
                factor * func() int {
                    _, _ = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                    return 1
                }()
        )
        _ = value
        return nil
    }
"""),

    "RAW_NEWLINE_PACKAGE_INITIALIZER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var packageRawValue = `prefix
suffix` +
        factor * func(db *sql.DB) int {
            _, _ = db.QueryContext(context.Background(), `SELECT id FROM ibex_core.agents`)
            return 1
        }(nil)
"""),
}

READ_MESSAGE = "reads or writes ibex_core.agents"
WRITE_MESSAGE = "writes app.current_org_id"


class TenantPinTableTests(unittest.TestCase):
    def assert_fixture(
        self,
        fixture: str,
        returncode: int,
        *,
        functions: tuple[str, ...] = (),
        messages: tuple[str, ...] = (),
    ):
        result = run_guard(FIXTURES[fixture])
        self.assertEqual(result.returncode, returncode, report(result))
        for function in functions:
            self.assertIn(function, result.stderr)
        for message in messages:
            self.assertIn(message, result.stderr)
        return result

    def test_qualified_table_shapes_are_tenant_references(self) -> None:
        cases = (
            ("FROM_ONLY_READ_UNPINNED", "ReadOnlyShape", "ibex_core.agents"),
            ("QUOTED_TENANT_READ_UNPINNED", "ReadQuotedShape", "ibex_core.agents"),
            ("ESCAPED_QUOTED_TENANT_READ_UNPINNED", "ReadEscapedQuotedShape", "ibex_core.agents"),
            ("BILLING_TENANT_READ_UNPINNED", "ReadBillingShape", "ibex_billing.budget_periods"),
            ("BILLING_TENANT_WRITE_UNPINNED", "UpdateBillingShape", "ibex_billing.budget_periods"),
            ("TRUNCATE_ONLY_WRITE_UNPINNED", "TruncateShape", "ibex_core.agents"),
            ("MULTI_TABLE_TRUNCATE_UNPINNED", "TruncateMultiShape", "ibex_billing.budget_periods"),
            ("UPDATE_ONLY_WRITE_UNPINNED", "UpdateOnlyShape", "ibex_core.agents"),
            ("DELETE_FROM_ONLY_WRITE_UNPINNED", "DeleteFromOnlyShape", "ibex_core.agents"),
        )
        for fixture, function, table in cases:
            with self.subTest(fixture=fixture):
                self.assert_fixture(
                    fixture, 1,
                    functions=(function,),
                    messages=(f"reads or writes {table}",),
                )

    def test_shaped_tenant_references_behind_a_pin_pass(self) -> None:
        self.assert_fixture("SHAPED_TENANT_REFERENCES_PINNED", 0)

    def test_parenthesized_only_shapes_are_tenant_references(self) -> None:
        self.assert_fixture(
            "PAREN_ONLY_SHAPES_UNPINNED", 1,
            functions=(
                "ReadParenOnlyShape",
                "UpdateParenOnlyShape",
                "TruncateParenOnlyShape",
                "TruncateParenMixedShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_uppercase_sql_reports_canonical_lowercase_names(self) -> None:
        self.assert_fixture(
            "UPPERCASE_TENANT_READ_UNPINNED", 1,
            functions=("ReadUpperShape",),
            messages=(READ_MESSAGE,),
        )

    def test_non_tenant_schema_suffix_is_not_reported(self) -> None:
        self.assert_fixture("NON_TENANT_SCHEMA_TRUNCATE_PINNED", 0)

    def test_truncate_edge_targets_are_tenant_references(self) -> None:
        self.assert_fixture(
            "TRUNCATE_EDGE_TARGETS_UNPINNED", 1,
            functions=(
                "TruncateQuotedTargetShape",
                "TruncateHyphenSchemaShape",
                "TruncateStarShape",
                "TruncateCatalogShape",
                "TruncateParenCatalogShape",
                "TruncateQuotedTenantShape",
                "TruncateDotWhitespaceShape",
                "TruncateCatalogDotWhitespaceShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_comma_from_lists_and_catalog_qualified_names_are_tenant_references(self) -> None:
        self.assert_fixture(
            "COMMA_AND_CATALOG_SHAPES_UNPINNED", 1,
            functions=(
                "ReadCommaFromListShape",
                "ReadDeleteColumnCommaShape",
                "ReadCatalogShape",
                "ReadQuotedCatalogShape",
                "UpdateCatalogShape",
                "DeleteCatalogShape",
                "InsertCatalogShape",
                "MergeCatalogShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_nested_select_comma_from_list_is_detected(self) -> None:
        self.assert_fixture(
            "NESTED_SELECT_FROM_LIST_UNPINNED", 1,
            functions=("ReadNestedFromListShape",),
            messages=(READ_MESSAGE,),
        )

    def test_adjacent_quoted_and_only_tokens_are_tenant_references(self) -> None:
        self.assert_fixture(
            "ADJACENT_TOKEN_SHAPES_UNPINNED", 1,
            functions=(
                "ReadAdjacentQuotedShape",
                "JoinAdjacentQuotedShape",
                "ReadOnlyAdjacentShape",
                "UpdateOnlyAdjacentShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_non_from_comma_and_prose_are_not_tenant_references(self) -> None:
        self.assert_fixture("NON_FROM_COMMA_AND_PROSE_CLEAN", 0)

    def test_commented_out_and_after_comment_tenant_tables(self) -> None:
        self.assert_fixture(
            "COMMENTED_TENANT_TABLE_UNPINNED", 1,
            functions=("ReadCommentBeforeTableShape", "ReadLineCommentBeforeTableShape"),
            messages=(READ_MESSAGE,),
        )

    def test_standard_string_with_trailing_backslash_does_not_hide_read(self) -> None:
        self.assert_fixture(
            "STRING_LITERAL_ESCAPE_UNPINNED", 1,
            functions=("ReadAfterBackslashStringShape",),
            messages=(READ_MESSAGE,),
        )

    def test_e_string_literal_is_opaque(self) -> None:
        self.assert_fixture("E_STRING_LITERAL_CLEAN", 0)

    def test_other_table_bearing_commands_are_tenant_references(self) -> None:
        self.assert_fixture(
            "OTHER_TABLE_COMMANDS_UNPINNED", 1,
            functions=(
                "DeleteUsingShape",
                "DeleteOnlyUsingShape",
                "DeleteCommaUsingShape",
                "DeleteParenUsingShape",
                "DeleteSubqueryUsingShape",
                "MergeUsingShape",
                "CopyToShape",
                "CopyFromShape",
                "TableCommandShape",
                "LockTableShape",
                "TableUnionShape",
                "TableCteShape",
                "SemicolonTruncateShape",
                "SemicolonLockShape",
                "TableParenShape",
                "TableUnionDistinctShape",
                "TableExceptShape",
                "TableIntersectShape",
                "TableSemicolonShape",
                "TableUnionPlainShape",
                "UpdateCteShape",
                "UpdateDataModifyingCteShape",
                "ExplainUpdateShape",
                "UpdateOnlyCteShape",
                "UpdateRecursiveCteSearchShape",
                "UpdateRecursiveCteCycleShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_go_escaped_newline_does_not_hide_tenant_reference(self) -> None:
        self.assert_fixture(
            "GO_ESCAPED_NEWLINE_UNPINNED", 1,
            functions=("ReadEscapedNewlineCommentShape", "ReadEscapedNewlineBeforeFromShape"),
            messages=(READ_MESSAGE,),
        )

    def test_quoted_mixed_case_table_keeps_its_spelling(self) -> None:
        self.assert_fixture(
            "QUOTED_TABLE_CASE_UNPINNED", 1,
            functions=("ReadQuotedMixedCaseTableShape",),
            messages=("reads or writes ibex_core.Agents",),
        )

    def test_go_rune_literal_does_not_desync_sql_literals(self) -> None:
        self.assert_fixture(
            "GO_RUNE_LITERAL_UNPINNED", 1,
            functions=(
                "ReadAfterDoubleRuneShape",
                "ReadAfterBacktickRuneShape",
                "ReadAfterRuneEscapesShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_non_ascii_struct_tx_exemption(self) -> None:
        self.assert_fixture("NON_ASCII_STRUCT_TX_CLEAN", 0)

    def test_nested_parenthesized_joins_are_tenant_references(self) -> None:
        self.assert_fixture(
            "NESTED_PAREN_JOIN_UNPINNED", 1,
            functions=(
                "ReadDoubleParenJoinShape",
                "ReadTripleParenJoinShape",
                "JoinDoubleParenShape",
                "ReadParenOnlyJoinShape",
                "ReadNestedParenOnlyJoinShape",
                "DeleteParenOnlyUsingShape",
                "JoinParenOnlyShape",
                "ReadRightParenJoinShape",
                "ReadSubqueryAliasJoinShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_unicode_escaped_quoted_schema_is_tenant_reference(self) -> None:
        self.assert_fixture(
            "UNICODE_ESCAPED_IDENTIFIER_UNPINNED", 1,
            functions=(
                "ReadUnicodeIdentifierShape",
                "ReadUnicodeEscapedUnderscoreShape",
                "ReadUnicodePlusEscapedUnderscoreShape",
                "ReadUnicodeCustomEscapeShape",
                "ReadSurrogateTableEscapeShape",
                "ReadNonAsciiTableShape",
            ),
            messages=(READ_MESSAGE, "ibex_core.agents\\+00d800", "ibex_core.agentsé"),
        )

    def test_out_of_range_unicode_escape_does_not_crash(self) -> None:
        result = self.assert_fixture("MALFORMED_UNICODE_ESCAPE_CLEAN", 0)
        self.assertNotIn("Traceback", result.stderr)

    def test_pin_words_in_const_values_are_not_a_pin(self) -> None:
        self.assert_fixture(
            "CONST_PIN_BYPASS_UNPINNED", 1,
            functions=(
                "ReadSneakyConst",
                "WriteSneakyOrgValue",
                "WriteSneakyRoleValue",
                "ReadAfterRoleResetConst",
                "ReadAfterConcatRoleConst",
                "ReadBesideIndexedFormatShape",
                "ReadBesideNulShape",
                "ReadSharedLineConstShape",
                "ReadInlineGroupedConstShape",
                "ReadAfterPackageVarReassignShape",
            ),
            messages=(READ_MESSAGE, WRITE_MESSAGE),
        )

    def test_function_literals_in_expression_contexts_are_scanned(self) -> None:
        result = self.assert_fixture(
            "CONTEXT_FUNC_LITERAL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 10, report(result))

    def test_selector_and_compound_assignments_do_not_hide_reads(self) -> None:
        self.assert_fixture(
            "ASSIGNMENT_SHADOW_UNPINNED", 1,
            functions=(
                "ReadCompoundReassign",
                "ReadMultiReassign",
                "ReadSelectorAssign",
                "ReadSpacedSelectorAssign",
                "ReadSelectorLhsReassign",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_unterminated_string_with_trailing_backslash_does_not_crash(self) -> None:
        from tenant_pin_lexer import lex

        source = 'var x = "abc\\'
        masked, nocomment = lex(source)
        self.assertEqual(len(masked), len(source))
        self.assertEqual(len(nocomment), len(source))

    def test_multi_name_bindings_shadow_a_package_pin_const(self) -> None:
        self.assert_fixture(
            "MULTI_NAME_SHADOW_UNPINNED", 1,
            functions=(
                "ReadNonAsciiConst",
                "ReadGroupedMultiName",
                "ReadAssignmentMultiName",
                "ReadNonAsciiGroupedMultiName",
                "ReadTypedGroupedShape",
                "ReadTypedMultiNameShape",
                "ReadNestedStructGroupedShape",
                "ReadGroupedArrayShadowShape",
            ),
            messages=(READ_MESSAGE,),
        )

    def test_guc_write_spellings_and_comment_values_are_detected(self) -> None:
        self.assert_fixture(
            "GUC_WRITE_SHAPES_UNPINNED", 1,
            functions=(
                "WriteUpperShape",
                "WriteSpaceShape",
                "WriteSchemaShape",
                "WriteBareShape",
                "WriteBareSchemaShape",
                "WriteCteShape",
                "WriteValuesShape",
                "WriteStringCommentShape",
                "WriteStringLineCommentShape",
                "WriteAfterEstringShape",
                "WriteAfterEstringBlockShape",
                "WriteMaterializedCteShape",
                "WriteNotMaterializedCteShape",
                "WriteQuotedCteShape",
                "WriteNumericListShape",
                "WriteCountListShape",
                "WriteDistinctShape",
                "WriteSetLocalShape",
                "WriteCastShape",
                "WriteParenExprShape",
                "WriteCoalesceShape",
                "WriteAliasNoAsShape",
                "WriteDollarIdentifierShape",
                "WriteTaggedDollarIdentifierShape",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_expression_tails_are_detected(self) -> None:
        self.assert_fixture(
            "GUC_EXPRESSION_TAILS_UNPINNED", 1,
            functions=(
                "WriteConcatTailShape",
                "WriteQuotedAliasShape",
                "WriteIsNotNullShape",
                "WriteCaseTailShape",
                "WriteConstConcatTailShape",
                "WriteAliasSemicolonShape",
                "WriteAliasCommaShape",
                "WriteAliasNewlineShape",
                "WriteCteAliasShape",
                "WriteQuotedCastTailShape",
                "WriteConstQuotedCastTailShape",
                "WriteConstAliasSemicolonShape",
            ),
            messages=(WRITE_MESSAGE,),
        )

    def test_guc_text_inside_quoted_values_and_identifiers_is_not_a_write(self) -> None:
        result = self.assert_fixture("QUOTED_GUC_TEXT_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_operator_tails_with_trailing_prose_are_not_guc_writes(self) -> None:
        result = self.assert_fixture("GUC_PROSE_TAILS_CLEAN", 0)
        self.assertNotIn(WRITE_MESSAGE, result.stderr)

    def test_pinned_guc_write_spellings_and_comment_values_pass(self) -> None:
        self.assert_fixture("GUC_WRITE_PINNED_SHAPES_CLEAN", 0)

    def test_package_composite_literals_are_scanned(self) -> None:
        result = self.assert_fixture(
            "PACKAGE_COMPOSITE_LITERAL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 3, report(result))

    def test_pin_trust_shadows_and_selectors_are_rejected(self) -> None:
        result = self.assert_fixture(
            "PIN_TRUST_BYPASS_UNPINNED", 1,
            functions=(
                "FakePgtenantPin",
                "FakeWrapperPin",
                "TextOnlyGucBypass",
                "DollarTextOnlyGucBypass",
                "QuotedIdentifierGucBypass",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn(WRITE_MESSAGE, result.stderr)
        self.assertEqual(result.stderr.count("<func literal>"), 2, report(result))

    def test_helper_shadow_checks_use_lexical_scope(self) -> None:
        result = self.assert_fixture("HELPER_SHADOW_SCOPE_CLEAN", 0)
        self.assertNotIn("<func literal>", result.stderr)

    def test_nested_literal_sees_enclosing_function_shadow(self) -> None:
        result = self.assert_fixture(
            "NESTED_LITERAL_HELPER_SHADOW_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertIn("<func literal>", result.stderr)

    def test_parenthesized_func_types_do_not_create_literals(self) -> None:
        self.assert_fixture("PAREN_FUNC_TYPE_CLEAN", 0)

    def test_multiline_multiplication_still_parses_a_func_literal(self) -> None:
        result = self.assert_fixture(
            "MULTILINE_MUL_FUNC_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_grouped_initializer_multiline_mul_is_scanned(self) -> None:
        result = self.assert_fixture(
            "GROUPED_INITIALIZER_MUL_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_grouped_initializer_in_pinned_parent_is_scanned(self) -> None:
        result = self.assert_fixture(
            "GROUPED_INITIALIZER_PINNED_PARENT_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_top_level_func_literal_return_type_is_scanned(self) -> None:
        result = self.assert_fixture(
            "TOP_LEVEL_FUNC_LITERAL_RETURN_TYPE_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_exited_block_shadow_does_not_hide_package_const(self) -> None:
        result = self.assert_fixture(
            "EXITED_BLOCK_SHADOW_UNPINNED", 1,
            functions=("ReadAfterExitedShadowShape",),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn("ReadInsideSameBlockShadowShape", result.stderr)

    def test_qualified_clause_names_do_not_hide_joins(self) -> None:
        self.assert_fixture(
            "QUALIFIED_CLAUSE_JOIN_UNPINNED", 1,
            functions=(
                "ReadQualifiedClauseJoinShape",
                "ReadQualifiedOnClauseJoinShape",
                "ReadQualifiedSchemaJoinShape",
            ),
            messages=(READ_MESSAGE,),
        )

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

    def test_non_ascii_go_function_names_are_scanned(self) -> None:
        self.assert_fixture(
            "NON_ASCII_FUNCTION_UNPINNED", 1,
            functions=("读取", "加载"),
            messages=(READ_MESSAGE,),
        )

    def test_exited_package_reassignment_does_not_restore_pin_credit(self) -> None:
        result = self.assert_fixture(
            "EXITED_PACKAGE_REASSIGN_UNPINNED", 1,
            functions=("UnpinnedAfterExitedReassign",),
            messages=(READ_MESSAGE,),
        )
        self.assertNotIn("PinnedBeforeExitedReassign", result.stderr)

    def test_raw_newline_does_not_split_grouped_initializer(self) -> None:
        result = self.assert_fixture(
            "RAW_NEWLINE_GROUPED_INITIALIZER_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_package_raw_newline_keeps_literal_context(self) -> None:
        result = self.assert_fixture(
            "RAW_NEWLINE_PACKAGE_INITIALIZER_UNPINNED", 1,
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count("<func literal>"), 1, report(result))

    def test_grouped_pointer_type_specs_remain_clean(self) -> None:
        specs = "\n".join(
            f"    Hook{index} *func()" for index in range(1600)
        )
        source = go(
            GO_PACKAGE,
            "\ntype F struct{}\n\nvar (\n",
            specs,
            "\n)\n",
        )
        result = run_guard(source, timeout=5)
        self.assertEqual(result.returncode, 0, report(result))
        self.assertNotIn("<func literal>", result.stderr)
