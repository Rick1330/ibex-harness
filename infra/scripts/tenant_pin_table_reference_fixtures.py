#!/usr/bin/env python3
"""Table-reference fixtures for ``check-tenant-pin.py`` tests."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

_MANY_TABLE_SEQUENCE = ";\n".join(
    ["TABLE local"] * 7999 + ["TABLE ibex_core.agents"]
)
_DEEP_TABLE_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    """
    func TableDeepSequenceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `%s`)
        return err
    }
""" % _MANY_TABLE_SEQUENCE,
)
_MANY_TABLE_TERMS = (
    "SELECT 0; "
    + " UNION ALL ".join(["TABLE local"] * 3999 + ["TABLE ibex_core.agents"])
)
_MANY_TABLE_TERMS_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    """
    func TableManyTermsShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `__SQL__`)
        return err
    }
""".replace("__SQL__", _MANY_TABLE_TERMS),
)


def _columns(count: int) -> str:
    return ", ".join(f"c{i}" for i in range(count))


_WIDE_COLUMN_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    """
    func InsertWide60Shape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local (__COLS60__) OVERRIDING SYSTEM VALUE TABLE ibex_core.agents`)
        return err
    }

    func InsertWide61Shape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local (__COLS61__) OVERRIDING SYSTEM VALUE TABLE ibex_core.agents`)
        return err
    }

    func InsertWide300Shape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local (__COLS300__) OVERRIDING SYSTEM VALUE TABLE ibex_core.agents`)
        return err
    }
""".replace("__COLS60__", _columns(60))
    .replace("__COLS61__", _columns(61))
    .replace("__COLS300__", _columns(300)),
)
_WIDE_COLUMN_CLEAN_FIXTURE = go(
    GO_PACKAGE,
    SQL_IMPORTS,
    """
    func InsertWideLocalShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local (__COLS300__) OVERRIDING SYSTEM VALUE TABLE local2`)
        return err
    }

    func InsertWideFailedOverrideShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local (__COLS300__) OVERRIDING FAILED VALUE TABLE ibex_core.agents`)
        return err
    }
""".replace("__COLS300__", _columns(300)),
)

TABLE_REFERENCE_FIXTURES: dict[str, str] = {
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

# An apostrophe inside a dollar-quoted string must not open a string that
# swallows the following statement (PostgreSQL ``$tag$...$tag$`` strings).
    "DOLLAR_QUOTED_APOSTROPHE_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAfterDollarQuoteShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT $q$don't$q$; SELECT id FROM ibex_core.agents WHERE name = 'x'`)
        return err
    }
"""),

# Control: a tenant-looking phrase inside a dollar-quoted string is opaque.
    "DOLLAR_QUOTED_CONTENT_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadDollarQuotedProseShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT $q$FROM ibex_core.agents$q$ FROM local_scratch`)
        return err
    }
"""),

# PostgreSQL block comments nest: the read after the outer ``*/`` is live even
# though a line comment starts inside the nested body.
    "NESTED_BLOCK_COMMENT_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAfterNestedCommentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `/* outer /* inner */ -- */ SELECT id FROM ibex_core.agents`)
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

    "TABLE_SHORTHAND_CONTEXTS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectFromTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM TABLE ibex_core.agents`)
        return err
    }

    func InsertTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local TABLE ibex_core.agents`)
        return err
    }

    func InsertColumnsTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local (id) TABLE ibex_core.agents`)
        return err
    }

    func ExplainTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `EXPLAIN TABLE ibex_core.agents`)
        return err
    }

    func CreateTableAsTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `CREATE TABLE t AS TABLE ibex_core.agents`)
        return err
    }

    func PrepareTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `PREPARE p AS TABLE ibex_core.agents`)
        return err
    }

    func DeclareTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DECLARE c CURSOR FOR TABLE ibex_core.agents`)
        return err
    }

    func ExplainAnalyzeTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `EXPLAIN ANALYZE TABLE ibex_core.agents`)
        return err
    }

    func ExplainVerboseAnalyseTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `EXPLAIN VERBOSE ANALYSE TABLE ibex_core.agents`)
        return err
    }

    func InsertOverridingSystemTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local OVERRIDING SYSTEM VALUE TABLE ibex_core.agents`)
        return err
    }

    func InsertOverridingUserTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local OVERRIDING USER VALUE TABLE ibex_core.agents`)
        return err
    }

    func InsertOverridingColumnsTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local (id) OVERRIDING SYSTEM VALUE TABLE ibex_core.agents`)
        return err
    }

    func WithCteInsertTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `WITH x AS (INSERT INTO local TABLE ibex_core.agents RETURNING *) SELECT * FROM x`)
        return err
    }

    func ExplainInsertTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `EXPLAIN INSERT INTO local TABLE ibex_core.agents`)
        return err
    }

    func PrepareInsertTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `PREPARE p AS INSERT INTO local TABLE ibex_core.agents`)
        return err
    }

    func WithLeadingInsertTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) INSERT INTO local TABLE ibex_core.agents`)
        return err
    }

    func MergeUsingTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING (TABLE ibex_core.agents) ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }
"""),

    "TABLE_SHORTHAND_DEEP_SEQUENCE_UNPINNED": _DEEP_TABLE_FIXTURE,

    "TABLE_SHORTHAND_MANY_TERMS_UNPINNED": _MANY_TABLE_TERMS_FIXTURE,

    "INSERT_WIDE_COLUMNS_UNPINNED": _WIDE_COLUMN_FIXTURE,

    "INSERT_WIDE_COLUMNS_CLEAN": _WIDE_COLUMN_CLEAN_FIXTURE,

# Control: non-tenant table names and prose in the same contexts are not
# tenant references.
    "TABLE_SHORTHAND_CONTEXTS_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func SelectFromLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT * FROM TABLE local`)
        return err
    }

    func InsertLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `INSERT INTO local TABLE local2`)
        return err
    }

    func ExplainLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `EXPLAIN TABLE local`)
        return err
    }

    func CreateLocalTableAsTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `CREATE TABLE t AS TABLE local`)
        return err
    }

    func PrepareLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `PREPARE p AS TABLE local`)
        return err
    }

    func DeclareLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `DECLARE c CURSOR FOR TABLE local`)
        return err
    }

    func ExplainAnalyzeLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `EXPLAIN ANALYZE TABLE local`)
        return err
    }

    func InsertOverridingLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local OVERRIDING SYSTEM VALUE TABLE local2`)
        return err
    }

    func InsertOverridingFailedShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO local OVERRIDING FAILED VALUE TABLE ibex_core.agents`)
        return err
    }

    func WithCteInsertLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `WITH x AS (INSERT INTO local TABLE local2 RETURNING *) SELECT * FROM x`)
        return err
    }

    func ExplainInsertLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `EXPLAIN INSERT INTO local TABLE local2`)
        return err
    }

    func PrepareInsertLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `PREPARE p AS INSERT INTO local TABLE local2`)
        return err
    }

    func WithLeadingInsertLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `WITH x AS (SELECT 1) INSERT INTO local TABLE local2`)
        return err
    }

    func MergeUsingLocalTableShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING (TABLE local2) ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }

    func TableContextProseShape(ctx context.Context, db *sql.DB) error {
        msg := "SELECT * FROM TABLE failed to execute; INSERT INTO t TABLE failed"
        _ = msg
        return nil
    }

    func TableContextLowerProseShape(ctx context.Context, db *sql.DB) error {
        msg1 := "please select from table ibex_core.agents"
        msg2 := "read from table ibex_core.agents"
        _, _ = msg1, msg2
        return nil
    }
"""),
}
