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

    "NAMED_RESULT_SHADOW_BYPASS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    type fakePinner struct{}
    func (fakePinner) PinOrg(ctx context.Context, tx *sql.Tx, org string) error { return nil }

    func NamedResultPgtenantShadow(ctx context.Context, tx *sql.Tx) (pgtenant fakePinner) {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func NamedResultOrgRLSShadow(ctx context.Context, tx *sql.Tx) (setOrgRLS func(context.Context, *sql.Tx, string) error) {
        if err := setOrgRLS(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func NamedResultOrgScopeShadow(ctx context.Context, tx *sql.Tx) (setOrgScope func(context.Context, *sql.Tx, string) error) {
        if err := setOrgScope(ctx, tx, "org"); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func NamedResultHelperShadow(ctx context.Context, db *sql.DB) (withTenant func(context.Context, *sql.DB, func(*sql.Tx) error) error) {
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }

    func NamedResultConstShadow(ctx context.Context, tx *sql.Tx) (pinSQL string) {
        if _, err := tx.ExecContext(ctx, pinSQL); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func UnnamedResultListPinned(ctx context.Context, tx *sql.Tx) (int, error) {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return 0, err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return 0, err
    }

    func NamedResultHarmlessPinned(ctx context.Context, tx *sql.Tx) (count int, err error) {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return 0, err
        }
        _, err = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return 0, err
    }
"""),

    "IF_FOR_INIT_SHADOW_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterIfInitShadow(ctx context.Context, tx *sql.Tx) error {
        if pinSQL := "x"; pinSQL != "" {
            _ = pinSQL
        }
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadAfterForInitShadow(ctx context.Context, tx *sql.Tx) error {
        for pinSQL := "x"; pinSQL != ""; pinSQL = "" {
            _ = pinSQL
        }
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadAfterIfElseChainShadow(ctx context.Context, tx *sql.Tx) error {
        if pinSQL := "x"; pinSQL != "" {
            _ = pinSQL
        } else if pinSQL == "y" {
            _ = pinSQL
        } else {
            _ = pinSQL
        }
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func ReadAfterNestedIfInitShadow(ctx context.Context, tx *sql.Tx) error {
        if true {
            if pinSQL := "x"; pinSQL != "" {
                _ = pinSQL
            }
            for pinSQL := "x"; pinSQL != ""; pinSQL = "" {
                _ = pinSQL
            }
        }
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }

    func CleanIfInitInsideShadow(ctx context.Context, tx *sql.Tx) error {
        if pinSQL := "x"; pinSQL != "" {
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }

    func CleanIfInitElseShadow(ctx context.Context, tx *sql.Tx) error {
        if pinSQL := "x"; pinSQL != "" {
            _ = pinSQL
        } else if pinSQL == "y" {
            _ = pinSQL
        } else {
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }

    func CleanForInitInsideShadow(ctx context.Context, tx *sql.Tx) error {
        for pinSQL := "x"; pinSQL != ""; pinSQL = "" {
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }
"""),

    "MULTI_NAME_CONST_SPEC_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const unusedTop, agentsSQL = "x", `SELECT id FROM ibex_core.agents`
    const (
        unusedGrouped, groupedAgentsSQL = "x", `SELECT id FROM ibex_core.agents`
        unusedTyped, typedAgentsSQL string = "x", `SELECT id FROM ibex_core.agents`
    )
    const mixedUnused, mixedSQL = 1, `SELECT id FROM ibex_core.agents`
    const mixedStr, mixedOther = `SELECT id FROM ibex_core.agents`, 1
    const arityA, aritySQL = `SELECT id FROM ibex_core.agents`
    const concatUnused, concatSQL = "x", `SELECT id FROM ` + `ibex_core.agents`

    func ReadTopMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, agentsSQL)
        return err
    }

    func ReadGroupedMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, groupedAgentsSQL)
        return err
    }

    func ReadTypedMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, typedAgentsSQL)
        return err
    }

    func ReadMixedRhsNotResolved(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, mixedSQL)
        return err
    }

    func ReadMixedStringPositionNotResolved(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, mixedStr)
        return err
    }

    func ReadArityMismatchNotResolved(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, aritySQL)
        return err
    }

    func ReadConcatRhsNotResolved(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, concatSQL)
        return err
    }
"""),

    "MULTILINE_RAW_CONST_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const agentsSQL = `SELECT id
FROM ibex_core.agents`
    const singleLineSQL = `SELECT id FROM ibex_core.agents`
    const (
        groupedAgentsSQL = `SELECT id
FROM ibex_core.agents`
        groupedTypedSQL string = `SELECT id
FROM ibex_core.agents`
    )

    func ReadMultiLineRawConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, agentsSQL)
        return err
    }

    func ReadSingleLineRawConstUnchanged(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, singleLineSQL)
        return err
    }

    func ReadGroupedMultiLineRawConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, groupedAgentsSQL)
        return err
    }

    func ReadGroupedTypedMultiLineRawConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, groupedTypedSQL)
        return err
    }

    func CleanLocalGroupedRawShadow(ctx context.Context, db *sql.DB) error {
        var (
            agentsSQL = `SELECT 1
FROM local`
        )
        _, err := db.QueryContext(ctx, agentsSQL)
        return err
    }
"""),

    "MULTILINE_RAW_PIN_CONST_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app;
SELECT set_config('app.current_org_id', $1, true)`
    const (
        groupedPinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config(
            'app.current_org_id', $1, true)`
    )

    func PinnedByMultiLineRawConst(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, pinSQL, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedByGroupedMultiLineRawConst(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, groupedPinSQL, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "RANGE_COMPOSITE_INIT_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    const readSQL = `SELECT id FROM ibex_core.agents`

    func RangeCompositePinLeak(ctx context.Context, tx *sql.Tx) error {
        for _, pinSQL := range []string{"x"} {
            if _, err := tx.ExecContext(ctx, pinSQL); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        return nil
    }

    func ReadAfterRangeCompositeShadow(ctx context.Context, tx *sql.Tx) error {
        for _, readSQL := range []string{"x"} {
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanRangeCompositeShadowInside(ctx context.Context, tx *sql.Tx) error {
        for _, readSQL := range []string{"x"} {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanRangeMapCompositeShadowInside(ctx context.Context, tx *sql.Tx) error {
        for _, readSQL := range map[string]string{"a": "x"} {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanIfCompositeInitShadowInside(ctx context.Context, tx *sql.Tx) error {
        if readSQL := []string{"x"}[0]; readSQL != "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }
"""),

    "ENCLOSING_RESULT_PIN_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type fakePinner struct{}
    func (fakePinner) PinOrg(ctx context.Context, tx *sql.Tx, org string) error { return nil }

    func EnclosingNamedResultPgtenantShadow(ctx context.Context, tx *sql.Tx) (pgtenant fakePinner) {
        return func() error {
            if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }

    func EnclosingParamPgtenantShadow(ctx context.Context, tx *sql.Tx, pgtenant fakePinner) error {
        return func() error {
            if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }
"""),

    "ENCLOSING_RESULT_CONST_SHADOW_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    const agentsSQL = `SELECT id FROM ibex_core.agents`

    func EnclosingNamedResultConstShadow(ctx context.Context, db *sql.DB) (agentsSQL string) {
        return func() error {
            _, err := db.QueryContext(ctx, agentsSQL)
            return err
        }()
    }

    func EnclosingParamConstShadow(ctx context.Context, db *sql.DB, agentsSQL string) error {
        return func() error {
            _, err := db.QueryContext(ctx, agentsSQL)
            return err
        }()
    }
"""),

    "BODY_SEMICOLON_SHADOW_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterIfBodySemicolon(ctx context.Context, tx *sql.Tx) error {
        if readSQL := "x"; readSQL != "" {
            _ = readSQL
        };
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func ReadAfterForBodySemicolon(ctx context.Context, tx *sql.Tx) error {
        for readSQL := "x"; readSQL != ""; readSQL = "" {
            _ = readSQL
        };
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanCompositeIfHeader(ctx context.Context, tx *sql.Tx) error {
        if readSQL := []string{"x"}; len(readSQL) > 0 {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }
"""),

    "WRAPPED_MULTI_NAME_CONST_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const wrappedUnused,
        wrappedAgentsSQL = "x",
            `SELECT id FROM ibex_core.agents`
    const (
        groupedUnused,
        groupedWrappedSQL = "x",
            `SELECT id FROM ibex_core.agents`
        groupedTypedUnused,
        groupedTypedSQL string = "x",
            `SELECT id FROM ibex_core.agents`
    )

    func ReadWrappedTopMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, wrappedAgentsSQL)
        return err
    }

    func ReadWrappedGroupedMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, groupedWrappedSQL)
        return err
    }

    func ReadWrappedGroupedTypedMultiNameConst(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, groupedTypedSQL)
        return err
    }
"""),

    "WRAPPED_MULTI_NAME_PIN_CONST_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    const wrappedUnused,
        wrappedPin = "x",
            `SET LOCAL ROLE ibex_app;
SELECT set_config('app.current_org_id', $1, true)`
    const (
        groupedUnused,
        groupedWrappedPin = "x",
            `SET LOCAL ROLE ibex_app;
SELECT set_config('app.current_org_id', $1, true)`
    )

    func PinnedByWrappedTopConst(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, wrappedPin, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func PinnedByWrappedGroupedConst(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, groupedWrappedPin, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "ELSE_IF_INIT_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func CleanElseIfOwnInitShadow(ctx context.Context, tx *sql.Tx, c bool) error {
        if c {
            return nil
        } else if readSQL := "x"; readSQL != "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        } else {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterElseIfOwnInitShadow(ctx context.Context, tx *sql.Tx, c bool) error {
        if c {
            return nil
        } else if readSQL := "x"; readSQL != "" {
            _ = readSQL
        } else {
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }
"""),

    "LABEL_CASE_NEWLINE_HEADER_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterLabeledFor(ctx context.Context, tx *sql.Tx) error {
Loop: for readSQL := "x"; readSQL != ""; readSQL = "" {
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanLabeledForInside(ctx context.Context, tx *sql.Tx) error {
Loop: for readSQL := "x"; readSQL != ""; readSQL = "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterCaseFor(ctx context.Context, tx *sql.Tx, v int) error {
        switch v {
        case 1: for readSQL := "x"; readSQL != ""; readSQL = "" {
            _ = readSQL
        }
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanCaseForInside(ctx context.Context, tx *sql.Tx, v int) error {
        switch v {
        case 1: for readSQL := "x"; readSQL != ""; readSQL = "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        }
        return nil
    }

    func ReadAfterNewlineIf(ctx context.Context, tx *sql.Tx) error {
        if
            readSQL := "x"; readSQL != "" {
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanNewlineIfInside(ctx context.Context, tx *sql.Tx) error {
        if
            readSQL := "x"; readSQL != "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }
"""),

    "TYPE_CONVERSION_HEADER_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func CleanTypeConversionInitShadow(ctx context.Context, tx *sql.Tx, v any) error {
        if readSQL := interface{}(v).(string); readSQL != "" {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterTypeConversionInitShadow(ctx context.Context, tx *sql.Tx, v any) error {
        if readSQL := interface{}(v).(string); readSQL != "" {
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }
"""),

    "SHORT_DECL_RHS_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const agentsSQL = `SELECT id FROM ibex_core.agents`

    func ReadInShortDeclRhs(ctx context.Context, db *sql.DB) error {
        agentsSQL, err := db.QueryContext(ctx, agentsSQL)
        _ = agentsSQL
        return err
    }

    func ReadInIfShortDeclRhs(ctx context.Context, tx *sql.Tx) error {
        if agentsSQL, err := tx.QueryContext(ctx, agentsSQL); err != nil {
            return err
        } else {
            _ = agentsSQL
        }
        return nil
    }

    func CleanShortDeclLocalShadow(ctx context.Context, tx *sql.Tx) error {
        agentsSQL, err := "x", error(nil)
        _ = err
        _, err = tx.QueryContext(ctx, agentsSQL)
        return err
    }
"""),

    "ENCLOSING_LOCAL_SHADOW_NESTED_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const unusedTop, pinSQL = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    const (
        unusedGrouped, groupedPin = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
        unusedTyped, typedPin string = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    )

    func NestedLocalShadowTop(ctx context.Context, tx *sql.Tx) error {
        pinSQL := "SELECT 1"
        return func() error {
            if _, err := tx.ExecContext(ctx, pinSQL); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }

    func NestedLocalShadowGrouped(ctx context.Context, tx *sql.Tx) error {
        groupedPin := "SELECT 1"
        return func() error {
            if _, err := tx.ExecContext(ctx, groupedPin); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }

    func NestedLocalShadowTyped(ctx context.Context, tx *sql.Tx) error {
        typedPin := "SELECT 1"
        return func() error {
            if _, err := tx.ExecContext(ctx, typedPin); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }

    func NestedNoLocalShadowPinned(ctx context.Context, tx *sql.Tx) error {
        return func() error {
            if _, err := tx.ExecContext(ctx, pinSQL); err != nil {
                return err
            }
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }()
    }
"""),

    "CALLBACK_PARAM_HELPER_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func CallbackParamShadowsHelper(ctx context.Context, db *sql.DB) error {
        return withTenant(ctx, db, func(withTenant *sql.Tx) error {
            _, err := withTenant.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

    "ENCLOSING_PARAM_HELPER_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func EnclosingParamShadowsHelper(
        ctx context.Context,
        db *sql.DB,
        withTenant func(context.Context, *sql.DB, func(*sql.Tx) error) error,
    ) error {
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

    "SPACED_QUALIFIED_RESULT_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func PinnedWithSpacedQualifiedResult(ctx context.Context, tx *sql.Tx) (pgtenant .Client, error) {
        if err := pgtenant.PinOrg(ctx, tx, "org"); err != nil {
            return pgtenant .Client{}, err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return pgtenant .Client{}, err
    }
"""),

    "NAMED_RESULT_BUILTIN_GROUP_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const error = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadNamedResultErrorShadow(ctx context.Context, tx *sql.Tx, orgID string) (error, other string) {
        if _, err := tx.ExecContext(ctx, error, orgID); err != nil {
            return "", ""
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return other, err
    }

    func PinnedByPackageErrorConst(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, error, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "PARAM_TYPE_FIELD_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const agentsSQL = `SELECT id FROM ibex_core.agents`

    func NestedStructFieldParam(ctx context.Context, db *sql.DB, opts struct { agentsSQL string }) error {
        return func() error {
            _, err := db.QueryContext(ctx, agentsSQL)
            _ = opts
            return err
        }()
    }

    func NestedFuncTypeParam(ctx context.Context, db *sql.DB, handler func(agentsSQL string)) error {
        return func() error {
            _, err := db.QueryContext(ctx, agentsSQL)
            _ = handler
            return err
        }()
    }

    func CleanRealParamShadow(ctx context.Context, db *sql.DB, agentsSQL string) error {
        return func() error {
            _, err := db.QueryContext(ctx, agentsSQL)
            return err
        }()
    }
"""),

    "SEMICOLON_LOOKAHEAD_HEADER_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readOrgs = `SELECT id FROM ibex_core.agents`

    func ReadAfterSameLineIfSemicolon(ctx context.Context, tx *sql.Tx, ok bool) error {
        if readOrgs := 1; readOrgs > 0 {
            _ = readOrgs
        }; touch();
        if ok {
            _, err := tx.QueryContext(ctx, readOrgs)
            return err
        }
        return nil
    }

    func ReadAfterSameLineForSemicolon(ctx context.Context, tx *sql.Tx, ok bool) error {
        for readOrgs := 0; readOrgs < 1; readOrgs++ {
            _ = readOrgs
        }; touch();
        if ok {
            _, err := tx.QueryContext(ctx, readOrgs)
            return err
        }
        return nil
    }

    func CleanForTwoSemicolonHeader(ctx context.Context, tx *sql.Tx) error {
        for readOrgs := []string{"x"}; len(readOrgs) < 2; readOrgs = append(readOrgs, "y") {
            _, err := tx.QueryContext(ctx, readOrgs)
            return err
        }
        return nil
    }

    func CleanIfCompositeConditionHeader(ctx context.Context, tx *sql.Tx) error {
        if readOrgs := []string{"x"}; len(readOrgs) > 0 {
            _, err := tx.QueryContext(ctx, readOrgs)
            return err
        }
        return nil
    }
"""),

    "PACKAGE_VAR_OVERWRITE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    var unusedVar, unstablePin = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    var (
        groupedUnused, groupedUnstable = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
        typedUnused, typedUnstable string = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    )
    var unusedOther, otherUnstable = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func init() {
        unstablePin = `SELECT 1`
        groupedUnstable = `SELECT 1`
        typedUnstable = `SELECT 1`
    }

    func ReadUnstablePin(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, unstablePin, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadGroupedUnstablePin(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, groupedUnstable, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadTypedUnstablePin(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, typedUnstable, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadOtherUnstablePin(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, otherUnstable, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func overwriteOther() {
        otherUnstable = `SELECT 1`
    }
"""),

    "PACKAGE_VAR_OVERWRITE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    var unusedStable, stablePin = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    var (
        groupedStableUnused, groupedStablePin = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
        typedStableUnused, typedStablePin string = "x", `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    )
    var singleStablePin = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func PinnedByStableVars(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, stablePin, orgID); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, groupedStablePin, orgID); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, typedStablePin, orgID); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, singleStablePin, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# S08 limit group: switch/type-switch header initialisers scope to the switch
# statement. A package const read after the switch must resolve; a read inside
# a case or type-switch body stays shadowed.
    "SWITCH_INIT_SHADOW_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterSwitchInitShadow(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v {
        case 1:
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanSwitchInitInsideShadow(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v {
        case 1:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterTypeSwitchInitShadow(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := v.(type) {
        case string:
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func CleanTypeSwitchInitInsideShadow(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := v.(type) {
        case string:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanSwitchCompositeInitInside(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := []string{"x"}; len(readSQL) > 0 {
        case true:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterMultiNameSwitchInit(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL, other := "x", 1; v {
        case 1:
            _, _ = readSQL, other
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func ReadAfterSwitchSemicolonBody(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v {
        case 1:
            _ = readSQL
        };
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }

    func ReadAfterSwitchEmptyCondition(ctx context.Context, tx *sql.Tx) error {
        switch readSQL := "x"; {
        case true:
            _ = readSQL
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }
"""),

# S08 limit group: the struct-tx exemption requires the receiver or parameter's
# own wrapper variable to reference its tx field, not any ``.tx`` in the body.
    "STRUCT_TX_OWN_FIELD_SCOPE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct {
        tx *sql.Tx
    }

    type otherStore struct {
        tx *sql.Tx
    }

    type completeRaceInput struct {
        tx *sql.Tx
    }

    func (s *txStore) readOtherField(ctx context.Context) error {
        var other otherStore
        _, err := other.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func resolveRaceRead(ctx context.Context, in completeRaceInput) error {
        _, err := in.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# S08 limit group: method values and parenthesised selector calls are caller
# edges, so an unpinned exported caller cannot leave the helper callerless.
    "METHOD_VALUE_CALLER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type methodHolder struct{}

    func (methodHolder) getAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadViaMethodValue(ctx context.Context, tx *sql.Tx, h methodHolder) error {
        f := h.getAgents
        return f(ctx, tx)
    }
"""),

    "PAREN_SELECTOR_CALLER_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type methodHolder struct{}

    func (methodHolder) getAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func ReadViaParenthesizedSelector(ctx context.Context, tx *sql.Tx, h methodHolder) error {
        return (h.getAgents)(ctx, tx)
    }
"""),

# Control: an unrelated method value and a plain field selector read are not
# edges to the callerless helper, so it stays exempt and the fixture is clean.
    "METHOD_VALUE_CONTROL_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type methodHolder struct{}
    type fieldHolder struct {
        getAgents string
    }

    func (methodHolder) unrelated(ctx context.Context, tx *sql.Tx) error {
        return nil
    }

    func ReadUnrelatedMethodValue(ctx context.Context, tx *sql.Tx, h methodHolder) error {
        f := h.unrelated
        return f(ctx, tx)
    }

    func ReadFieldOnly(ctx context.Context, opts fieldHolder) error {
        if opts.getAgents == "" {
            return nil
        }
        return nil
    }

    func getAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# S08 limit group: local grouped specs share package spec splitting, so a
# continuation after an operator does not become a false local binding.
    "LOCAL_GROUPED_CONTINUATION_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func ReadAfterLocalGroupedContinuation(ctx context.Context, db *sql.DB) error {
        var (
            x = 1 +
                readSQL
        )
        _ = x
        _, err := db.QueryContext(ctx, readSQL)
        return err
    }
"""),

    "LOCAL_GROUPED_CONTINUATION_PIN_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func PinnedPastLocalGroupedContinuation(ctx context.Context, tx *sql.Tx, orgID string) error {
        var (
            x = 1 +
                pinSQL
        )
        _ = x
        if _, err := tx.ExecContext(ctx, pinSQL, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "LOCAL_GROUPED_MULTI_BINDING_SHADOWS_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadWithGroupedMultiBinding(ctx context.Context, tx *sql.Tx) error {
        var (
            pinSQL = `SELECT id FROM ibex_core.agents`; other = 1
        )
        _ = other
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }
"""),

# S08 QA: a switch/type-switch composite initialiser followed by an explicit
# header ``;`` and a newline/condition still scopes the shadow over the switch
# body, while a genuine ``};`` body close before a new statement does not.
    "SWITCH_COMPOSITE_CONTINUATION_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`
    const readSQL = `SELECT id FROM ibex_core.agents`
    type T struct{ n int }

    func ReadCompositeEmptyCond(ctx context.Context, tx *sql.Tx) error {
        switch pinSQL := []any{"SELECT id FROM ibex_core.agents"};
        {
        case len(pinSQL) > 0:
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }

    func ReadCompositeTypeGuard(ctx context.Context, tx *sql.Tx, v any) error {
        switch pinSQL := []any{"SELECT id FROM ibex_core.agents"};
        x := v.(type) {
        case int:
            _, _ = tx.QueryContext(ctx, pinSQL), x
            return nil
        }
        return nil
    }

    func ReadCompositeCond(ctx context.Context, tx *sql.Tx, v int) error {
        switch pinSQL := []any{"SELECT id FROM ibex_core.agents"};
        v {
        case 1:
            _, err := tx.QueryContext(ctx, pinSQL)
            return err
        }
        return nil
    }

    func ReadAfterTypeSwitchSemicolonComposite(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := v.(type) {
        case string:
            _ = readSQL
        }; t := T{1}
        _ = t
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }
"""),

    "SWITCH_COMPOSITE_CONTINUATION_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`
    type T struct{ n int }

    func checkLen(n int) bool { return n > 0 }

    func CleanCompositeEmptyCondShadow(ctx context.Context, tx *sql.Tx) error {
        switch readSQL := []any{"x"};
        {
        case len(readSQL) > 0:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanCompositeTypeGuardShadow(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := []any{"x"};
        x := v.(type) {
        case int:
            _, _ = tx.QueryContext(ctx, readSQL), x
            return nil
        }
        return nil
    }

    func CleanCompositeCondShadow(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := []any{"x"};
        v > 0 {
        case true:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanMultiCallCondition(ctx context.Context, tx *sql.Tx) error {
        switch readSQL := []int{1}; checkLen(
            len(readSQL),
        ) {
        case true:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanMultiOperatorCondition(ctx context.Context, tx *sql.Tx) error {
        switch readSQL := []int{1}; len(readSQL) > 0 &&
            true {
        case true:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanTypeSwitchSemicolonComposite(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := v.(type) {
        case string:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }; t := T{1}
        _ = t
        return nil
    }
"""),

# S08 QA: struct-tx credit requires an unshadowed, unreassigned receiver or
# parameter variable.
    "STRUCT_TX_SHADOW_AND_REBIND_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s *txStore) readShadowedReceiver(ctx context.Context, other *otherStore) error {
        { s := other; _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
    }

    func (s *txStore) readReboundReceiver(ctx context.Context, other *txStore) error {
        s = other; _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err
    }

    func (s *txStore) readRangeShadowReceiver(ctx context.Context, others []*otherStore) error {
        for _, s := range others { _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
        return nil
    }

    func (s *txStore) readNestedVarShadow(ctx context.Context, other otherStore) error {
        { var s = other; _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
    }
"""),

    "STRUCT_TX_OWN_USE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }
    type completeRaceInput struct{ tx *sql.Tx }
    type embeddedStore struct{ *sql.Tx }

    func (s *txStore) readOwn(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *txStore) readOwnBeforeNestedShadow(ctx context.Context, other *otherStore) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        if err != nil {
            return err
        }
        { s := other; _ = s }
        return nil
    }

    func resolveRaceRead(ctx context.Context, in completeRaceInput) error {
        _, err := in.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (e embeddedStore) readEmbedded(ctx context.Context) error {
        _, err := e.Tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# S08 QA: a grouped continuation line that starts with a pin-helper name is not
# a local binding at the func literal call site.
    "HELPER_GROUPED_CONTINUATION_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    func withTenant(ctx context.Context, db *sql.DB, fn func(*sql.Tx) error) error { return fn(nil) }
    type cfgType struct{ withTenant int }

    func GroupedContinuationHelper(ctx context.Context, db *sql.DB, cfg cfgType) error {
        var (
            x = cfg.
                withTenant
        )
        _ = x
        return withTenant(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

# S08 QA round 2: a closed switch/if/for body followed by ``;`` cannot reopen
# the header, and nested type-guard semicolons stay inside their groups.
    "SWITCH_BODY_SEMICOLON_REOPEN_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`
    type T struct{ n int }

    func SwitchBareBlock(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v { case 1: _ = readSQL }; { _, err := tx.QueryContext(ctx, readSQL); return err }
    }

    func SwitchLabelBlock(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v { case 1: _ = readSQL }; L: { _, err := tx.QueryContext(ctx, readSQL); return err }
    }

    func SwitchBareBlockNewline(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v { case 1: _ = readSQL };
        {
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
    }

    func IfBareBlockAfter(ctx context.Context, tx *sql.Tx, v int) error {
        if readSQL := "x"; v > 0 { _ = readSQL }; { _, err := tx.QueryContext(ctx, readSQL); return err }
    }

    func ForBareBlockAfter(ctx context.Context, tx *sql.Tx) error {
        for readSQL := 0; readSQL < 1; readSQL++ { _ = readSQL }; { _, err := tx.QueryContext(ctx, readSQL); return err }
    }

    func SwitchParenFunc(ctx context.Context, tx *sql.Tx, v int) error {
        switch readSQL := "x"; v { case 1: _ = readSQL }; (func() { _, err := tx.QueryContext(ctx, readSQL); _ = err })()
        return nil
    }
"""),

    "SWITCH_BODY_SEMICOLON_STATEMENT_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type T struct{ n int }

    func CleanSwitchSendAfter(ctx context.Context, tx *sql.Tx, v any, ch chan T) error {
        switch readSQL := v.(type) { case string: _, err := tx.QueryContext(ctx, readSQL); return err }; ch <- T{1}
        return nil
    }

    func CleanTypeSwitchCompositeAfter(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := v.(type) {
        case string:
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }; t := T{1}
        _ = t
        return nil
    }
"""),

    "TYPE_GUARD_NESTED_SEMICOLON_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const readSQL = `SELECT id FROM ibex_core.agents`

    func CleanTypeGuardStructSemicolon(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := []any{"x"};
        x := any(struct{ a int; b int }{}).(type) {
        case int:
            _ = x
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func CleanTypeGuardInterfaceSemicolon(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := []any{"x"};
        x := any(interface{ M(); N() }(nil)).(type) {
        case int:
            _ = x
            _, err := tx.QueryContext(ctx, readSQL)
            return err
        }
        return nil
    }

    func ReadAfterTypeGuardStructSemicolon(ctx context.Context, tx *sql.Tx, v any) error {
        switch readSQL := []any{"x"};
        x := any(struct{ a int; b int }{}).(type) {
        case int:
            _ = x
        }
        _, err := tx.QueryContext(ctx, readSQL)
        return err
    }
"""),

# S08 QA round 2: own tx-field uses stay credible before/outside header and
# nested scopes, and RHS shadows start after the RHS.
    "STRUCT_TX_RHS_HEADER_SHADOW_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s *txStore) readRhsShort(ctx context.Context) error {
        { s := s.tx; _, err := s.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
    }

    func (s *txStore) readVarRhsOwn(ctx context.Context) error {
        { var s = s.tx; _, err := s.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
    }

    func (s *txStore) readHeaderIfOwn(ctx context.Context, other *otherStore, c bool) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        if s := other; c { _ = s }
        return err
    }

    func (s *txStore) readHeaderForOwn(ctx context.Context, others []*otherStore) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        for _, s := range others { _ = s }
        return err
    }

    func (s *txStore) readHeaderSwitchOwn(ctx context.Context, other *otherStore, c bool) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        switch s := other; { case c: _ = s }
        return err
    }

    func (s *txStore) readAfterShadowAssign(ctx context.Context, other *otherStore) error {
        { s := other; s = other; _ = s }
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "STRUCT_TX_DECOY_AND_REBIND_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s *txStore) readDecoyOwnUse(ctx context.Context, other *otherStore) error {
        _ = s.tx
        { s := other; _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
    }

    func (s *txStore) readFieldRebind(ctx context.Context, other *otherStore) error {
        s.tx = other.tx
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *txStore) readDerefRebind(ctx context.Context, other *txStore) error {
        *s = *other
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *txStore) readHeaderShadowInside(ctx context.Context, other *otherStore, c bool) error {
        if s := other; c { _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); return err }
        return nil
    }
"""),


# S08 bounded follow-up: assignment to non-tx wrapper fields, indexed elements,
# and map keys is not a receiver/param field or deref rebind.
    "STRUCT_TX_NON_TX_FIELD_ASSIGN_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct {
        tx    *sql.Tx
        count int
        vals  []int
    }

    func (s *txStore) mutateNonTx(ctx context.Context) error {
        s.count = 1
        s.count += 1
        s.count++
        s.vals[0] = 2
        s.vals = append(s.vals, 3)
        m := map[*txStore]int{}
        m[s] = 1
        a := []int{0}
        a[s.count] = 1
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),


# PR #1621 review: parenthesized/pointer wrapper types stay recognised, a
# receiver-named type-switch guard after an init does not become a body rebind,
# and implicit case-clause shadows end at the next clause.
    "PAREN_WRAPPER_TX_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s (*txStore)) readParenPtr(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s (txStore)) readParenValue(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func (s *(txStore)) readStarParen(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func readParenPtrParam(ctx context.Context, s (*txStore)) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func readParenValueParam(ctx context.Context, s (txStore)) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }

    func readStarParenParam(ctx context.Context, s *(txStore)) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "SWITCH_GUARD_AFTER_INIT_RECEIVER_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }

    func (s *txStore) readAfterGuard(ctx context.Context, v any) error {
        switch y := 1; s := v.(type) {
        case int:
            _, _ = y, s
        }
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

    "SWITCH_CASE_LOCAL_SHADOW_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s *txStore) readCase2Own(ctx context.Context, other *otherStore, v int) error {
        switch v {
        case 1:
            s := other
            _ = s
        case 2:
            _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        return nil
    }

    func (s *txStore) readDefaultOwn(ctx context.Context, other *otherStore, v int) error {
        switch v {
        case 1:
            s := other
            _ = s
        default:
            _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        return nil
    }
"""),

    "SWITCH_CASE_LOCAL_SHADOW_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }

    func (s *txStore) readCase1Local(ctx context.Context, other *otherStore, v int) error {
        switch v {
        case 1:
            s := other
            _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        default:
            _ = v
        }
        return nil
    }

    func (s *txStore) readCase2Local(ctx context.Context, other *otherStore, v int) error {
        switch v {
        case 1:
            _ = v
        case 2:
            s := other
            _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        return nil
    }
"""),
}
