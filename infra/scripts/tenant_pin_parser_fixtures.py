#!/usr/bin/env python3
"""Parser, shadow, and GUC fixtures for ``check-tenant-pin.py`` tests."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

PARSER_FIXTURES: dict[str, str] = {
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

    func NestedCommentPinBypass(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `/* outer /* inner */ SET LOCAL ROLE ibex_app */`); err != nil {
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

    "GUC_PROSE_PREFIX_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ProseBeforeSetConfig(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := db.ExecContext(ctx, `SELECT failed to execute set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ProseBeforeSetConfigFrom(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := db.ExecContext(ctx, `SELECT failed from set_config('app.current_org_id', 'acme', true)`); err != nil {
            return err
        }
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ProseBeforeSetConfigCase(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT retry when failed then set_config('app.current_org_id', $1, true)`
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ProseBeforeSetConfigCaseWord(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT failed in case of error when set_config('app.current_org_id', $1, true)`
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ProseBeforeSetConfigWhereNot(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT 1 WHERE user not found AND set_config('app.current_org_id', $1, true)`
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ProseBeforeSetConfigCaseElse(ctx context.Context, db *sql.DB) error {
        if _, err := db.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT CASE WHEN failed ELSE set_config('app.current_org_id', $1, true)`
        _ = msg
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "GUC_PREFIX_SQL_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteOrderByPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 ORDER BY set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteJoinOnPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT * FROM a JOIN b ON set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteDistinctOnPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT DISTINCT ON (1) set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_TAIL_PROSE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TailSemicolonProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); query failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailClauseProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) FROM failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailParenProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true)) trailing prose`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailWhereProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) WHERE query failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailWhereShortProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) WHERE no rows`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailOrderAliasProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) ORDER BY query AS failed`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailWindowFrameProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) WINDOW w AS (ROWS query failed)`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailCommaAliasProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true), 1 one AND bar`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonInvalidUpdateProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); UPDATE failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonInvalidDeleteProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DELETE failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonUpdateSetProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); UPDATE failed to set current org`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonCopyProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); COPY failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonDeleteFromProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DELETE FROM org_members failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonCommitProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); COMMIT and retry`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonValuesProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); VALUES (see above)`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonCallProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); CALL failed(to execute)`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonDoProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); DO language failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailSemicolonSetProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true); SET failed to execute`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "GUC_PREFIX_BOOLEAN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteWhereAndPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE active AND set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteWhereNotPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE NOT set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }
"""),

    "GUC_PREFIX_BOOLEAN_PINNED_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func BooleanPrefixPin(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `SELECT 1 WHERE active AND set_config('app.current_org_id', 'acme', true) IS NOT NULL`); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "GUC_TAIL_VALID_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteOrderDescTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY 1 DESC`)
        return err
    }

    func WriteOrderNullsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY 1 NULLS LAST`)
        return err
    }

    func WriteGroupHavingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) GROUP BY 1 HAVING count(*) > 1`)
        return err
    }

    func WriteForUpdateTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FOR UPDATE`)
        return err
    }

    func WriteWindowTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS ()`)
        return err
    }

    func WriteSubqueryFromTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FROM (SELECT 1) t`)
        return err
    }

    func WriteExistsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE EXISTS (SELECT 1)`)
        return err
    }

    func WriteInSubqueryTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE id IN (SELECT id FROM u)`)
        return err
    }

    func WriteReturningStarTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) RETURNING *`)
        return err
    }

    func WriteOnlyTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FROM ONLY t`)
        return err
    }

    func WriteTimezoneCastTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true)::timestamp with time zone`)
        return err
    }

    func WriteMultiClauseTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FROM t WHERE a = 1 ORDER BY a LIMIT 1 OFFSET 2`)
        return err
    }

    func WriteWindowOrderTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS (ORDER BY b)`)
        return err
    }

    func WriteWindowPartitionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS (PARTITION BY a ORDER BY b)`)
        return err
    }

    func WriteOrderMultiTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY a DESC, b DESC`)
        return err
    }

    func WriteOrderNullsMultiTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY a ASC NULLS LAST, b DESC NULLS FIRST`)
        return err
    }

    func WriteWhereUnaryNotTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE NOT archived`)
        return err
    }

    func WriteWhereNotExistsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE NOT EXISTS (SELECT 1 FROM t)`)
        return err
    }

    func WriteWhereAndNotTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE active AND NOT archived`)
        return err
    }

    func WriteCteFromTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) FROM (WITH x AS (SELECT 1) SELECT * FROM x) s`)
        return err
    }

    func WriteCteInTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE id IN (WITH x AS (SELECT 1) SELECT * FROM x)`)
        return err
    }

    func WriteTimestampModifierTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true)::timestamp(3) with time zone`)
        return err
    }

    func WriteDoublePrecisionTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true)::double precision`)
        return err
    }

    func WriteWindowRowsFrameTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS (ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)`)
        return err
    }

    func WriteWindowRangeFrameTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS (PARTITION BY a ORDER BY b RANGE UNBOUNDED PRECEDING)`)
        return err
    }

    func WriteWindowGroupsFrameTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WINDOW w AS (ORDER BY b GROUPS 1 PRECEDING EXCLUDE TIES)`)
        return err
    }
"""),

    "GUC_TAIL_OPERATOR_PROSE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func TailAliasAndProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) failed and retrying`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailFromAndProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) FROM failed and retry`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailLimitAndProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) LIMIT 1 and retry`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func TailAsAndProse(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        msg := `SELECT set_config('app.current_org_id', $1, true) AS ok AND bar`
        _ = msg
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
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
    "GUC_REVIEW_REGRESSIONS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteIsNullPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE flag IS NULL AND set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteLikePrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE name LIKE 'x' AND set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteBetweenPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE n BETWEEN 1 AND 2 AND set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteInPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 WHERE id IN (1, 2) AND set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteOrderCollateTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY a COLLATE "C" DESC`)
        return err
    }

    func WriteOrderUsingTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) ORDER BY a USING <`)
        return err
    }

    func WriteGroupingSetsTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) GROUP BY GROUPING SETS ((a), (b))`)
        return err
    }

    func WriteCastTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE CAST(a AS int) = 1`)
        return err
    }

    func WriteBindParamTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true) WHERE a = $1`)
        return err
    }

    func WriteCommaAliasTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true), 1 AS one`)
        return err
    }

    func WriteParenCastTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT (set_config('app.current_org_id', 'acme', true))::text`)
        return err
    }

    func WriteParenOperatorTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT (set_config('app.current_org_id', 'acme', true)) || ''`)
        return err
    }
"""),

    "GUC_VALID_PREFIX_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteWindowPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 FROM t WINDOW w AS (PARTITION BY a) ORDER BY set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteGroupingSetsPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 GROUP BY GROUPING SETS ((a)) HAVING set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteIsDistinctPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 FROM t WHERE a IS DISTINCT FROM 1 AND set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteTableSamplePrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 FROM t TABLESAMPLE SYSTEM (1) WHERE set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteCollatePrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 FROM t ORDER BY a COLLATE "C", set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteBareAliasPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT current_date d, set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteMultiBareAliasPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT current_date d, current_time t, set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func WriteTableAliasPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT * FROM local l WHERE set_config('app.current_org_id', 'acme', true) IS NOT NULL`)
        return err
    }

    func WriteWindowAliasPrefix(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT 1 FROM t y WINDOW w AS (ORDER BY a) ORDER BY set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "GUC_TAIL_ALIAS_AND_SEMICOLON_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func WriteSemicolonTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SELECT 1`)
        return err
    }

    func WriteSemicolonMultiTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); SELECT 1; SELECT 2`)
        return err
    }

    func WriteSemicolonUpdateTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true); UPDATE local SET x = 1`)
        return err
    }

    func WriteCommaBareAliasTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true), 1 one`)
        return err
    }

    func WriteCommaBareAliasMultiTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true), 1 one, 2 two`)
        return err
    }

    func WriteCommaBareAliasBetweenTail(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT set_config('app.current_org_id', 'acme', true), 1 one, 2`)
        return err
    }
"""),

    "GUC_PROSE_PREFIX_ONLY_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ProseBeforeSetConfigOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT failed to execute set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseBeforeSetConfigFromOnly(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT failed from set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseBeforeSetConfigIn(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT failed in set_config('app.current_org_id', 'acme', true)`)
        return err
    }

    func ProseBeforeSetConfigWhen(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `SELECT error when set_config('app.current_org_id', 'acme', true)`)
        return err
    }
"""),

    "PARAM_SHADOW_PIN_BYPASS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func ParamPgtenantShadow(ctx context.Context, tx *sql.Tx, pgtenant fakePinner) error {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ParamWrapperShadow(ctx context.Context, tx *sql.Tx, setOrgRLS func(context.Context, *sql.Tx, string) error) error {
        if err := setOrgRLS(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ParamHelperShadow(ctx context.Context, db *sql.DB, withTenant func(context.Context, *sql.DB, func(*sql.Tx) error) error) error {
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }

    func GroupedVarPgtenantShadow(ctx context.Context, tx *sql.Tx) error {
        var (
            pgtenant fakePinner
        )
        _ = pgtenant
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "PARAM_SHADOW_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type fakePinner struct{}
    func (fakePinner) PinOrg(ctx context.Context, tx *sql.Tx, org string) error { return nil }

    func RealPinWithPackageType(ctx context.Context, tx *sql.Tx, _ *pgtenant.Client) error {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "METHOD_PARAM_SHADOW_PIN_BYPASS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type methodStore struct{}
    type fakePinner struct{}
    func (fakePinner) PinOrg(ctx context.Context, tx *sql.Tx, org string) error { return nil }

    func (s *methodStore) MethodPgtenantShadow(ctx context.Context, tx *sql.Tx, pgtenant fakePinner) error {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *methodStore) MethodOrgRLSShadow(ctx context.Context, tx *sql.Tx, setOrgRLS func(context.Context, *sql.Tx, string) error) error {
        if err := setOrgRLS(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *methodStore) MethodOrgScopeShadow(ctx context.Context, tx *sql.Tx, setOrgScope func(context.Context, *sql.Tx, string) error) error {
        if err := setOrgScope(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *methodStore) MethodHelperShadow(ctx context.Context, db *sql.DB, withTenant func(context.Context, *sql.DB, func(*sql.Tx) error) error) error {
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

    "METHOD_PARAM_SHADOW_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type methodStore struct { db *sql.DB }

    func (s *methodStore) PinnedMethod(ctx context.Context, tx *sql.Tx, _ *pgtenant.Client) error {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (*methodStore) UnnamedReceiverPinned(ctx context.Context, tx *sql.Tx, _ *pgtenant.Client) error {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),
}
