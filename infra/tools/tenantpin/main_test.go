package main

import (
	"bytes"
	"encoding/json"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// preamble keeps every table source a complete Go file. The package clause
// occupies line 1 and a blank line follows, so a source's first line is line 3.
const preamble = "package sample\n\n"

type factCase struct {
	name   string
	source string
	check  func(*testing.T, []fact)
}

var declarationCases = []factCase{
	{
		name:   "generics",
		source: "func F[T any](a, b T) (T, error) { return a, nil }",
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "F")
			assertParams(t, found, "T", "T")
			if !found.Exported || found.TakesSQLTx {
				t.Fatalf("exported=%v takesSqlTx=%v", found.Exported, found.TakesSQLTx)
			}
		},
	},
	{
		name: "composite and interface result types",
		source: `func load() (map[string]any, error) { return nil, nil }
func shape() struct{ ID int } { return struct{ ID int }{} }
func iface() interface{ Read([]byte) (int, error) } { return nil }`,
		check: func(t *testing.T, facts []fact) {
			for _, name := range []string{"load", "shape", "iface"} {
				found := unitNamed(t, facts, name)
				if len(found.Params) != 0 {
					t.Fatalf("%s params = %v", name, found.Params)
				}
			}
		},
	},
	{
		name:   "declared var func is not a unit",
		source: "var h func()\nfunc run() {}",
		check: func(t *testing.T, facts []fact) {
			if len(facts) != 1 || facts[0].Name != "run" {
				t.Fatalf("facts = %+v", facts)
			}
		},
	},
	{
		name:   "package-level function literal",
		source: "var X = func(v int) int { return v }",
		check: func(t *testing.T, facts []fact) {
			if len(facts) != 1 {
				t.Fatalf("facts = %+v", facts)
			}
			found := facts[0]
			if found.Name != literalName || found.Line != 3 || found.Exported {
				t.Fatalf("name=%q line=%d exported=%v", found.Name, found.Line, found.Exported)
			}
			assertParams(t, found, "int")
		},
	},
	{
		name: "method with receiver",
		source: `type Store struct{}
func (s *Store) Get(ctx context.Context, id string) (string, error) { return "", nil }`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "Get")
			if found.Receiver != "*Store" || !found.Exported {
				t.Fatalf("receiver=%q exported=%v", found.Receiver, found.Exported)
			}
			assertParams(t, found, "context.Context", "string")
		},
	},
}

var callCases = []factCase{
	{
		name: "forwarded function value",
		source: `func run(forward func(Tx), tx Tx) {
	f := forward
	f(tx)
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "run")
			assertParams(t, found, "func(Tx)", "Tx")
			if !found.TakesSQLTx || !hasCall(found, "f", false) || found.DynamicSQL {
				t.Fatalf("takesSqlTx=%v calls=%+v dynamic=%v", found.TakesSQLTx, found.Calls, found.DynamicSQL)
			}
		},
	},
	{
		name: "receiver method call",
		source: `type Store struct{ store *Store }
func (s *Store) Load() { s.store.Get(1) }
func (s *Store) Get(int) {}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "Load")
			if !hasCall(found, "Get", true) {
				t.Fatalf("calls = %+v", found.Calls)
			}
		},
	},
	{
		name: "dynamic SQL classification",
		source: `func literal(db *sql.DB) { _, _ = db.Exec("SELECT 1") }
func identifier(db *sql.DB, query string) { _, _ = db.Exec(query) }
func concatenated(db *sql.DB, column string) { _, _ = db.Exec("SELECT " + column) }
func formatted(db *sql.DB, table string) { _, _ = db.Exec(fmt.Sprintf("SELECT * FROM %s", table)) }`,
		check: func(t *testing.T, facts []fact) {
			want := map[string]bool{
				"literal":      false,
				"identifier":   false,
				"concatenated": true,
				"formatted":    true,
			}
			for name, dynamic := range want {
				found := unitNamed(t, facts, name)
				if found.DynamicSQL != dynamic {
					t.Fatalf("%s dynamicSql = %v, want %v", name, found.DynamicSQL, dynamic)
				}
			}
		},
	},
}

var sqlCases = []factCase{
	{
		name: "insert with column list",
		source: `func insert(db *sql.DB, id, org string) error {
	_, err := db.Exec("INSERT INTO ibex_core.agents (id, org_id) VALUES ($1, $2)", id, org)
	return err
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "insert")
			literal := literalWithArg(t, found, "Exec")
			if !strings.Contains(literal.Text, "INSERT INTO ibex_core.agents (id, org_id)") {
				t.Fatalf("literal = %q", literal.Text)
			}
			if !hasCall(found, "Exec", true) || found.DynamicSQL || found.TakesSQLTx {
				t.Fatalf("calls=%+v dynamic=%v takesSqlTx=%v", found.Calls, found.DynamicSQL, found.TakesSQLTx)
			}
		},
	},
	{
		name: "bind type casts",
		source: `func pin(tx *sql.Tx, org string) {
	_, _ = tx.Exec("set_config('app.current_org_id', $1::text, true)", org)
	_, _ = tx.Exec("SELECT set_config('app.current_org_id', CAST($1 AS text), true)", org)
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "pin")
			if !found.HasGUCWrite || !found.TakesSQLTx {
				t.Fatalf("hasGucWrite=%v takesSqlTx=%v", found.HasGUCWrite, found.TakesSQLTx)
			}
			if len(found.StringLiterals) != 2 {
				t.Fatalf("literals = %+v", found.StringLiterals)
			}
			if !strings.Contains(found.StringLiterals[1].Text, "CAST($1 AS text)") {
				t.Fatalf("second literal = %q", found.StringLiterals[1].Text)
			}
		},
	},
	{
		name: "SQL literal with leading comment",
		source: `func pin(tx *sql.Tx) {
	_, _ = tx.Exec("/* tenant */ set_config('app.current_org_id', $1, true)", "org")
}`,
		check: func(t *testing.T, facts []fact) {
			if !unitNamed(t, facts, "pin").HasGUCWrite {
				t.Fatal("leading comment hid the GUC write")
			}
		},
	},
	{
		name: "lowercase select",
		source: `func pin(tx *sql.Tx) {
	_, _ = tx.Exec("select set_config('app.current_org_id', $1, true)", "org")
}`,
		check: func(t *testing.T, facts []fact) {
			if !unitNamed(t, facts, "pin").HasGUCWrite {
				t.Fatal("lowercase select hid the GUC write")
			}
		},
	},
	{
		name: "unqualified table name",
		source: `func find(db *sql.DB, org string) {
	_ = db.QueryRow("SELECT id FROM agents WHERE org_id = $1", org)
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "find")
			literal := literalWithArg(t, found, "QueryRow")
			if !strings.Contains(literal.Text, "FROM agents") || !hasCall(found, "QueryRow", true) {
				t.Fatalf("literal=%q calls=%+v", literal.Text, found.Calls)
			}
		},
	},
}

var pinCases = []factCase{
	{
		name: "set_config as prose",
		source: `func logIt() {
	err := fmt.Errorf("failed to run set_config('app.current_org_id', $1, true)")
	_ = err
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "logIt")
			if found.HasGUCWrite {
				t.Fatal("prose counted as a GUC write")
			}
			if len(found.StringLiterals) != 1 || !strings.HasPrefix(found.StringLiterals[0].Text, "failed to run") {
				t.Fatalf("literals = %+v", found.StringLiterals)
			}
		},
	},
	{
		name:   "role pin statement",
		source: "func pin(tx *sql.Tx) { _, _ = tx.Exec(\"SET LOCAL ROLE ibex_app\") }",
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "pin")
			if !found.HasRolePin || found.HasGUCWrite || !found.TakesSQLTx {
				t.Fatalf("rolePin=%v guc=%v takesSqlTx=%v", found.HasRolePin, found.HasGUCWrite, found.TakesSQLTx)
			}
		},
	},
	{
		name:   "non app role is not a pin",
		source: "func pin(tx *sql.Tx) { _, _ = tx.Exec(\"SET LOCAL ROLE ibex_service\") }",
		check: func(t *testing.T, facts []fact) {
			if unitNamed(t, facts, "pin").HasRolePin {
				t.Fatal("ibex_service counted as a pin")
			}
		},
	},
	{
		name: "pin wrapper call",
		source: `func pin(tx *sql.Tx, org string) error {
	return setOrgRLS(context.Background(), tx, org)
}`,
		check: func(t *testing.T, facts []fact) {
			found := unitNamed(t, facts, "pin")
			if !found.HasRolePin || !hasCall(found, "setOrgRLS", false) || !found.TakesSQLTx {
				t.Fatalf("rolePin=%v calls=%+v takesSqlTx=%v", found.HasRolePin, found.Calls, found.TakesSQLTx)
			}
		},
	},
	{
		name: "role pin message is not a pin",
		source: `func logIt() {
	_ = fmt.Errorf("expected SET LOCAL ROLE ibex_app first")
}`,
		check: func(t *testing.T, facts []fact) {
			if unitNamed(t, facts, "logIt").HasRolePin {
				t.Fatal("message counted as a role pin")
			}
		},
	},
	{
		name: "pin behind a leading comment",
		source: `func pin(tx *sql.Tx) {
	_, _ = tx.Exec("/* pin */ SET LOCAL ROLE ibex_app")
}`,
		check: func(t *testing.T, facts []fact) {
			if !unitNamed(t, facts, "pin").HasRolePin {
				t.Fatal("leading comment hid the role pin")
			}
		},
	},
	{
		name: "pin behind leading empty-statement semicolons",
		source: `func pin(tx *sql.Tx) {
	_, _ = tx.Exec("; SET LOCAL ROLE ibex_app")
}
func combined(tx *sql.Tx) {
	_, _ = tx.Exec("; SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)", "org")
}`,
		check: func(t *testing.T, facts []fact) {
			for _, name := range []string{"pin", "combined"} {
				if !unitNamed(t, facts, name).HasRolePin {
					t.Fatalf("%s leading semicolon hid the role pin", name)
				}
			}
		},
	},
	{
		name: "commented pin followed by select is not a pin",
		source: `func pin(tx *sql.Tx) {
	_, _ = tx.Exec("/* SET LOCAL ROLE ibex_app */ SELECT 1")
}`,
		check: func(t *testing.T, facts []fact) {
			if unitNamed(t, facts, "pin").HasRolePin {
				t.Fatal("commented statement counted as a role pin")
			}
		},
	},
}

var gucCases = []factCase{
	{
		name: "expanded GUC write forms",
		source: `func schemaQualified(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT pg_catalog.set_config('app.current_org_id', $1, true)", "org")
}
func bareSchema(tx *sql.Tx) {
	_, _ = tx.Exec("pg_catalog.set_config('app.current_org_id', $1, true)", "org")
}
func dollarArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config($$app.current_org_id$$, $1, true)", "org")
}
func dollarSchema(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT pg_catalog.set_config($$app.current_org_id$$, $1, true)", "org")
}
func selectContainingCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT id, set_config('app.current_org_id', $1, true) FROM agents", "org")
}
func withCte(tx *sql.Tx) {
	_, _ = tx.Exec("WITH recent AS (SELECT set_config('app.current_org_id', $1, true)) SELECT 1", "org")
}
func withRecursiveMaterialized(tx *sql.Tx) {
	_, _ = tx.Exec("WITH RECURSIVE cte(id) AS MATERIALIZED (SELECT set_config('app.current_org_id', $1, true)) SELECT 1", "org")
}
func valuesCall(tx *sql.Tx) {
	_, _ = tx.Exec("VALUES (set_config('app.current_org_id', $1, true))", "org")
}
func setLocalQuoted(tx *sql.Tx) {
	_, _ = tx.Exec("SET LOCAL app.current_org_id = 'acme'")
}
func setSessionBind(tx *sql.Tx) {
	_, _ = tx.Exec("SET SESSION app.current_org_id = $1", "org")
}
func setBare(tx *sql.Tx) {
	_, _ = tx.Exec("SET app.current_org_id = 'acme'")
}
func setQuotedIdentifier(tx *sql.Tx) {
	_, _ = tx.Exec("SET \"app.current_org_id\" = 'acme'")
}
func setLocalQuotedIdentifier(tx *sql.Tx) {
	_, _ = tx.Exec("SET LOCAL \"app.current_org_id\" = $1", "org")
}
func selectStringThenCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT '--', set_config('app.current_org_id', $1, true)", "org")
}
func selectBlockStringThenCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT '/*', set_config('app.current_org_id', $1, true)", "org")
}
func selectEstringThenCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT E'it\\'s -- x', set_config('app.current_org_id', $1, true)", "org")
}
func selectCommentBeforeCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT /* tenant */ set_config('app.current_org_id', $1, true)", "org")
}
func nestedBlockCommentThenCall(tx *sql.Tx) {
	_, _ = tx.Exec("/* outer /* inner */ -- */ SELECT set_config('app.current_org_id', $1, true)", "org")
}`,
		check: func(t *testing.T, facts []fact) {
			names := []string{
				"schemaQualified", "bareSchema", "dollarArgument", "dollarSchema",
				"selectContainingCall", "withCte", "withRecursiveMaterialized",
				"valuesCall", "setLocalQuoted", "setSessionBind", "setBare",
				"setQuotedIdentifier", "setLocalQuotedIdentifier", "selectStringThenCall",
				"selectBlockStringThenCall", "selectEstringThenCall", "selectCommentBeforeCall",
				"nestedBlockCommentThenCall",
			}
			for _, name := range names {
				if !unitNamed(t, facts, name).HasGUCWrite {
					t.Fatalf("%s hasGucWrite = false, want true", name)
				}
			}
		},
	},
	{
		name: "quoted and string-prefix GUC write spellings",
		source: `func quotedSetConfig(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT \"set_config\"('app.current_org_id', $1, true)", "org")
}
func quotedSchema(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT pg_catalog.\"set_config\"('app.current_org_id', $1, true)", "org")
}
func quotedBoth(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT \"pg_catalog\".\"set_config\"('app.current_org_id', $1, true)", "org")
}
func quotedSchemaUnquotedFunc(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT \"pg_catalog\".set_config('app.current_org_id', $1, true)", "org")
}
func estringArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config(E'app.current_org_id', $1, true)", "org")
}
func lowerEstringArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config(e'app.current_org_id', $1, true)", "org")
}
func ustringArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config(U&'app.current_org_id', $1, true)", "org")
}
func lowerUstringArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config(u&'app.current_org_id', $1, true)", "org")
}
func leadingSemicolon(tx *sql.Tx) {
	_, _ = tx.Exec("; SELECT set_config('app.current_org_id', $1, true)", "org")
}
func leadingSemicolonBare(tx *sql.Tx) {
	_, _ = tx.Exec("; set_config('app.current_org_id', $1, true)", "org")
}
func afterRejectedQuotedCandidate(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT other. \"set_config\"('app.current_org_id', $1, true), set_config('app.current_org_id', $1, true)", "org")
}
func updateNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE t SET x = set_config('app.current_org_id', $1, true) WHERE id = $2", "org", "id")
}
func insertNested(tx *sql.Tx) {
	_, _ = tx.Exec("INSERT INTO t (x) VALUES (set_config('app.current_org_id', $1, true))", "org")
}
func insertValuesNested(tx *sql.Tx) {
	_, _ = tx.Exec("INSERT INTO t VALUES (set_config('app.current_org_id', $1, true))", "org")
}
func insertSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("INSERT INTO t SELECT set_config('app.current_org_id', $1, true)", "org")
}
func deleteNested(tx *sql.Tx) {
	_, _ = tx.Exec("DELETE FROM t WHERE set_config('app.current_org_id', $1, true) IS NOT NULL", "org")
}
func explainSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainAnalyzeSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN ANALYZE SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainVerboseSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN VERBOSE SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainParenNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN (SELECT set_config('app.current_org_id', $1, true))", "org")
}
func parenSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("(SELECT set_config('app.current_org_id', $1, true))", "org")
}
func semicolonParenSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("; (SELECT set_config('app.current_org_id', $1, true), 1)", "org")
}
func doubleParenSelectNested(tx *sql.Tx) {
	_, _ = tx.Exec("((SELECT set_config('app.current_org_id', $1, true)))", "org")
}
func updateSemicolonNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE t SET x = 1; SELECT set_config('app.current_org_id', $1, true)", "org")
}
func deleteSemicolonNested(tx *sql.Tx) {
	_, _ = tx.Exec("DELETE FROM t WHERE id = 1; SELECT set_config('app.current_org_id', $1, true)", "org")
}
func insertSemicolonNested(tx *sql.Tx) {
	_, _ = tx.Exec("INSERT INTO t VALUES (1); SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainParenAnalyzeNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN (ANALYZE) SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainParenBuffersNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN (ANALYZE, BUFFERS) SELECT set_config('app.current_org_id', $1, true)", "org")
}
func explainParenUpdateNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN (ANALYZE, BUFFERS) UPDATE t SET x = set_config('app.current_org_id', $1, true)", "org")
}
func commentLineFormatNested(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config('app.current_org_id', $1, true) -- %s", "org")
}
func commentLineBraceNested(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config('app.current_org_id', $1, true) -- {}", "org")
}
func commentBlockPercentNested(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config('app.current_org_id', $1, true) /* 10% off */", "org")
}`,
		check: func(t *testing.T, facts []fact) {
			names := []string{
				"quotedSetConfig", "quotedSchema", "quotedBoth", "quotedSchemaUnquotedFunc",
				"estringArgument", "lowerEstringArgument", "ustringArgument",
				"lowerUstringArgument", "leadingSemicolon", "leadingSemicolonBare",
				"afterRejectedQuotedCandidate", "updateNested", "insertNested",
				"insertValuesNested", "insertSelectNested", "deleteNested",
				"explainSelectNested", "explainAnalyzeSelectNested",
				"explainVerboseSelectNested", "explainParenNested",
				"parenSelectNested", "semicolonParenSelectNested",
				"doubleParenSelectNested", "updateSemicolonNested",
				"deleteSemicolonNested", "insertSemicolonNested",
				"explainParenAnalyzeNested", "explainParenBuffersNested",
				"explainParenUpdateNested",
				"commentLineFormatNested", "commentLineBraceNested",
				"commentBlockPercentNested",
			}
			for _, name := range names {
				if !unitNamed(t, facts, name).HasGUCWrite {
					t.Fatalf("%s hasGucWrite = false, want true", name)
				}
			}
		},
	},
	{
		name: "quoted SQL text and comments are not GUC writes",
		source: `func dollarText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT $$set_config('app.current_org_id', $1, true)$$")
}
func taggedDollarText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT $tag$set_config('app.current_org_id', $1, true)$tag$")
}
func unterminatedDollarText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT $tag$set_config('app.current_org_id', $1, true)")
}
func singleQuotedText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT 'set_config(''app.current_org_id'', $1, true)'")
}
func estringText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT E'set_config(\\'app.current_org_id\\', $1, true)'")
}
func doubleQuotedIdentifierText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT 1 AS \"set_config('app.current_org_id', $1, true)\"")
}
func blockCommentText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT 1 /* set_config('app.current_org_id', $1, true) */")
}
func nestedBlockCommentText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT 1 /* outer /* inner */ set_config('app.current_org_id', $1, true) */")
}
func lineCommentText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT 1 -- set_config('app.current_org_id', $1, true)")
}
func otherSchemaCall(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT app.set_config('app.current_org_id', $1, true)", "org")
}
func otherGUCArgument(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT set_config('app.other_guc', $1, true)", "org")
}
func proseSQLArgument(tx *sql.Tx) {
	_, _ = tx.Exec("failed to run set_config('app.current_org_id', $1, true)")
}
func quotedUpperSetConfig(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT \"SET_CONFIG\"('app.current_org_id', $1, true)", "org")
}
func quotedUpperSchema(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT \"PG_CATALOG\".\"set_config\"('app.current_org_id', $1, true)", "org")
}
func otherQuotedSetConfig(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT other.\"set_config\"('app.current_org_id', $1, true)", "org")
}
func ustringText(tx *sql.Tx) {
	_, _ = tx.Exec("SELECT U&'set_config(''app.current_org_id'', $1, true)'", "org")
}
func setLocalEstringValue(tx *sql.Tx) {
	_, _ = tx.Exec("SET LOCAL app.current_org_id = E'acme'")
}
func setLocalUstringValue(tx *sql.Tx) {
	_, _ = tx.Exec("SET LOCAL app.current_org_id = U&'acme'")
}
func proseUpdateNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE failed to execute set_config('app.current_org_id', 'acme', true)")
}
func proseUpdateWhereNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE failed where set_config('app.current_org_id', 'acme', true)")
}
func proseUpdateSetNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE failed set set_config('app.current_org_id', 'acme', true)")
}
func proseInsertNested(tx *sql.Tx) {
	_, _ = tx.Exec("INSERT failed to execute set_config('app.current_org_id', 'acme', true)")
}
func proseDeleteNested(tx *sql.Tx) {
	_, _ = tx.Exec("DELETE failed to execute set_config('app.current_org_id', 'acme', true)")
}
func proseExplainNested(tx *sql.Tx) {
	_, _ = tx.Exec("EXPLAIN failed to execute set_config('app.current_org_id', 'acme', true)")
}
func proseUpdateFormatNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE t SET x = set_config('app.current_org_id', %s, true)")
}
func proseUpdateBraceNested(tx *sql.Tx) {
	_, _ = tx.Exec("UPDATE t SET x = set_config('app.current_org_id', {}, true)")
}
func parenBareCall(tx *sql.Tx) {
	_, _ = tx.Exec("(set_config('app.current_org_id', 'acme', true))")
}
func parenSemicolonSelect(tx *sql.Tx) {
	_, _ = tx.Exec("( ; SELECT set_config('app.current_org_id', 'acme', true))")
}`,
		check: func(t *testing.T, facts []fact) {
			names := []string{
				"dollarText", "taggedDollarText", "unterminatedDollarText", "singleQuotedText", "estringText",
				"doubleQuotedIdentifierText", "blockCommentText", "nestedBlockCommentText", "lineCommentText",
				"otherSchemaCall", "otherGUCArgument", "proseSQLArgument",
				"quotedUpperSetConfig", "quotedUpperSchema", "otherQuotedSetConfig", "ustringText",
				"setLocalEstringValue", "setLocalUstringValue",
				"proseUpdateNested", "proseUpdateWhereNested", "proseUpdateSetNested",
				"proseInsertNested", "proseDeleteNested", "proseExplainNested",
				"proseUpdateFormatNested", "proseUpdateBraceNested",
				"parenBareCall", "parenSemicolonSelect",
			}
			for _, name := range names {
				if unitNamed(t, facts, name).HasGUCWrite {
					t.Fatalf("%s hasGucWrite = true, want false", name)
				}
			}
		},
	},
}

func TestDeclarationFacts(t *testing.T) {
	t.Parallel()
	runFactCases(t, declarationCases)
}

func TestCallFacts(t *testing.T) {
	t.Parallel()
	runFactCases(t, callCases)
}

func TestSQLFacts(t *testing.T) {
	t.Parallel()
	runFactCases(t, sqlCases)
}

func TestGUCFacts(t *testing.T) {
	t.Parallel()
	runFactCases(t, gucCases)
}

func TestPinFacts(t *testing.T) {
	t.Parallel()
	runFactCases(t, pinCases)
}

func runFactCases(t *testing.T, cases []factCase) {
	t.Helper()
	for _, test := range cases {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			test.check(t, factsFromSource(t, test.source))
		})
	}
}

func factsFromSource(t *testing.T, source string) []fact {
	t.Helper()
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, "sample.go", preamble+source, parser.SkipObjectResolution)
	if err != nil {
		t.Fatalf("parse source: %v\n%s", err, source)
	}
	return factsForFile(fset, "sample.go", file)
}

func unitNamed(t *testing.T, facts []fact, name string) fact {
	t.Helper()
	for _, found := range facts {
		if found.Name == name {
			return found
		}
	}
	t.Fatalf("no unit %q in %+v", name, facts)
	return fact{}
}

func hasCall(found fact, name string, selector bool) bool {
	for _, made := range found.Calls {
		if made.Name == name && made.Selector == selector {
			return true
		}
	}
	return false
}

func literalWithArg(t *testing.T, found fact, argTo string) stringLiteral {
	t.Helper()
	for _, literal := range found.StringLiterals {
		if literal.ArgTo == argTo {
			return literal
		}
	}
	t.Fatalf("no literal with argTo %q in %+v", argTo, found.StringLiterals)
	return stringLiteral{}
}

func assertParams(t *testing.T, found fact, want ...string) {
	t.Helper()
	if !slices.Equal(found.Params, want) {
		t.Fatalf("params = %v, want %v", found.Params, want)
	}
}

func TestRunVersion(t *testing.T) {
	t.Parallel()
	var stdout, stderr bytes.Buffer
	if code := run([]string{"-version"}, strings.NewReader(""), &stdout, &stderr); code != 0 {
		t.Fatalf("exit code %d, stderr %q", code, stderr.String())
	}
	if got := strings.TrimSpace(stdout.String()); got != "1" {
		t.Fatalf("version = %q", got)
	}
}

func TestRunRejects(t *testing.T) {
	t.Parallel()
	missing := filepath.Join(t.TempDir(), "missing.go")
	cases := []struct {
		name      string
		args      []string
		wantCode  int
		wantError string
	}{
		{name: "usage with no paths", wantCode: 2, wantError: "usage:"},
		{name: "missing file", args: []string{missing}, wantCode: 1, wantError: "tenantpin:"},
	}
	for _, test := range cases {
		test := test
		t.Run(test.name, func(t *testing.T) {
			t.Parallel()
			var stdout, stderr bytes.Buffer
			code := run(test.args, strings.NewReader(""), &stdout, &stderr)
			if code != test.wantCode {
				t.Fatalf("exit code %d, want %d", code, test.wantCode)
			}
			if stdout.Len() != 0 {
				t.Fatalf("stdout = %q, want empty", stdout.String())
			}
			if !strings.Contains(stderr.String(), test.wantError) {
				t.Fatalf("stderr = %q, want %q", stderr.String(), test.wantError)
			}
		})
	}
}

func TestRunStdin(t *testing.T) {
	t.Parallel()
	var stdout, stderr bytes.Buffer
	source := preamble + "func A() {}\n"
	if code := run([]string{"-"}, strings.NewReader(source), &stdout, &stderr); code != 0 {
		t.Fatalf("exit code %d, stderr %q", code, stderr.String())
	}
	var decoded document
	if err := json.Unmarshal(stdout.Bytes(), &decoded); err != nil {
		t.Fatalf("decode: %v\n%s", err, stdout.String())
	}
	if decoded.Version != factsVersion {
		t.Fatalf("version = %d, want %d", decoded.Version, factsVersion)
	}
	if len(decoded.Facts) != 1 {
		t.Fatalf("facts = %+v, want one", decoded.Facts)
	}
	if decoded.Facts[0].Name != "A" {
		t.Fatalf("fact name = %q, want A", decoded.Facts[0].Name)
	}
}

func TestRunParseErrorEmitsNothing(t *testing.T) {
	t.Parallel()
	dir := t.TempDir()
	good := filepath.Join(dir, "good.go")
	bad := filepath.Join(dir, "bad.go")
	if err := os.WriteFile(good, []byte(preamble+"func A() {}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(bad, []byte(preamble+"func ("), 0o600); err != nil {
		t.Fatal(err)
	}
	var stdout, stderr bytes.Buffer
	if code := run([]string{good, bad}, strings.NewReader(""), &stdout, &stderr); code != 1 {
		t.Fatalf("exit code %d", code)
	}
	if stdout.Len() != 0 {
		t.Fatalf("partial JSON emitted: %q", stdout.String())
	}
	if !strings.Contains(stderr.String(), "bad.go:3") {
		t.Fatalf("stderr lacks file:line: %q", stderr.String())
	}
}
