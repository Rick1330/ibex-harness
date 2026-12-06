// Command tenantpin emits per-function facts from Go source for the
// tenant-pin guard.
//
// It is a front-end only: go/parser and go/ast find the declarations and
// expressions, and the JSON output carries the evidence. No policy is decided
// here, the command is not wired into the guard or CI, and a static guard does
// not prove tenant isolation.
//
// Parse and read failures are fatal. The command emits one JSON document only
// after every input parsed, so a failure never leaves partial output behind.
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"go/ast"
	"go/parser"
	"go/printer"
	"go/token"
	"io"
	"os"
	"regexp"
	"strconv"
	"strings"
)

// factsVersion is the schema version printed by -version and embedded in the
// document. Bump it when a field changes meaning or disappears.
const factsVersion = 1

const (
	literalName = "<func literal>"
	usageText   = "usage: tenantpin [-version] <file.go|->..."
)

var (
	// rolePinPattern mirrors the guard: only ibex_app enforces the RLS
	// policies, and SQL keywords are case-insensitive. The trailing boundary
	// keeps ibex_app_admin from counting as a pin.
	rolePinPattern = regexp.MustCompile(`(?i)\bSET\s+LOCAL\s+ROLE\s+ibex_app\b`)
	// gucWritePattern matches a literal that opens with the org GUC write.
	// A leading SQL comment and an optional SELECT are allowed. A prose
	// sentence that merely names the call does not match because the pattern
	// is anchored at the start of the literal.
	gucWritePattern = regexp.MustCompile(
		`(?is)^\s*(?:(?:/\*[\s\S]*?\*/|--[^\n]*)\s*)*(?:SELECT\s+)?set_config\s*\(\s*'app\.current_org_id'`,
	)
)

// pinWrappers are the call names that pin the transaction by themselves.
// PinOrg is pgtenant.PinOrg; the other two are the package-local wrappers
// listed in tenant_pin_rules.py. A future wrapper must be added here and in
// the guard together.
var pinWrappers = map[string]bool{
	"PinOrg":      true,
	"setOrgRLS":   true,
	"setOrgScope": true,
}

// sqlCalls maps a SQL-bearing call name to the index of its SQL argument.
// The argument positions follow database/sql: the *Context forms take the
// context first, so their SQL is the second argument.
var sqlCalls = map[string]int{
	"Exec":            0,
	"Query":           0,
	"QueryRow":        0,
	"ExecContext":     1,
	"QueryContext":    1,
	"QueryRowContext": 1,
}

type document struct {
	Version int    `json:"version"`
	Facts   []fact `json:"facts"`
}

type fact struct {
	File           string          `json:"file"`
	Line           int             `json:"line"`
	Name           string          `json:"name"`
	Receiver       string          `json:"receiver"`
	Exported       bool            `json:"exported"`
	Params         []string        `json:"params"`
	TakesSQLTx     bool            `json:"takesSqlTx"`
	Span           span            `json:"span"`
	StringLiterals []stringLiteral `json:"stringLiterals"`
	Calls          []call          `json:"calls"`
	HasRolePin     bool            `json:"hasRolePin"`
	HasGUCWrite    bool            `json:"hasGucWrite"`
	DynamicSQL     bool            `json:"dynamicSql"`
}

type span struct {
	StartLine int `json:"startLine"`
	EndLine   int `json:"endLine"`
}

type stringLiteral struct {
	Text  string `json:"text"`
	Line  int    `json:"line"`
	ArgTo string `json:"argTo"`
}

type call struct {
	Name     string `json:"name"`
	Selector bool   `json:"selector"`
}

// unit is one function declaration or function literal, before facts are
// collected. The body is walked with nested literals excluded so each fact
// covers its own body only.
type unit struct {
	name       string
	receiver   string
	exported   bool
	params     []string
	takesSQLTx bool
	body       *ast.BlockStmt
	node       ast.Node
}

type unitAnalysis struct {
	literals   []stringLiteral
	literalSet []*ast.BasicLit
	argTo      map[*ast.BasicLit]string
	calls      []call
	rolePin    bool
	gucWrite   bool
	dynamicSQL bool
}

func main() {
	os.Exit(run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr))
}

func run(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	flags := flag.NewFlagSet("tenantpin", flag.ContinueOnError)
	flags.SetOutput(stderr)
	showVersion := flags.Bool("version", false, "print the facts schema version and exit")
	if err := flags.Parse(args); err != nil {
		return 2
	}
	if *showVersion {
		fmt.Fprintln(stdout, factsVersion)
		return 0
	}
	if flags.NArg() == 0 {
		fmt.Fprintln(stderr, usageText)
		return 2
	}
	facts, err := collect(flags.Args(), stdin)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	encoder := json.NewEncoder(stdout)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(document{Version: factsVersion, Facts: facts}); err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	return 0
}

// collect reads and parses every path before returning, so a failure on any
// input produces no facts and no output.
func collect(paths []string, stdin io.Reader) ([]fact, error) {
	facts := make([]fact, 0, len(paths))
	for _, path := range paths {
		source, err := readSource(path, stdin)
		if err != nil {
			return nil, err
		}
		fset := token.NewFileSet()
		file, err := parser.ParseFile(fset, path, source, parser.SkipObjectResolution)
		if err != nil {
			return nil, err
		}
		facts = append(facts, factsForFile(fset, path, file)...)
	}
	return facts, nil
}

func readSource(path string, stdin io.Reader) ([]byte, error) {
	if path == "-" {
		return io.ReadAll(stdin)
	}
	source, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("tenantpin: %w", err)
	}
	return source, nil
}

func factsForFile(fset *token.FileSet, path string, file *ast.File) []fact {
	facts := make([]fact, 0)
	for _, collected := range collectUnits(file) {
		facts = append(facts, factsForUnit(fset, path, collected))
	}
	return facts
}

func collectUnits(file *ast.File) []unit {
	units := make([]unit, 0)
	ast.Inspect(file, func(node ast.Node) bool {
		switch typed := node.(type) {
		case *ast.FuncDecl:
			units = append(units, unitForDecl(typed))
		case *ast.FuncLit:
			units = append(units, unitForLit(typed))
		}
		return true
	})
	return units
}

func unitForDecl(decl *ast.FuncDecl) unit {
	name := ""
	if decl.Name != nil {
		name = decl.Name.Name
	}
	params := paramTypes(decl.Type)
	return unit{
		name:       name,
		receiver:   receiverType(decl.Recv),
		exported:   ast.IsExported(name),
		params:     params,
		takesSQLTx: takesSQLTx(params),
		body:       decl.Body,
		node:       decl,
	}
}

func unitForLit(lit *ast.FuncLit) unit {
	params := paramTypes(lit.Type)
	return unit{
		name:       literalName,
		params:     params,
		takesSQLTx: takesSQLTx(params),
		body:       lit.Body,
		node:       lit,
	}
}

func factsForUnit(fset *token.FileSet, path string, collected unit) fact {
	start := fset.Position(collected.node.Pos())
	end := fset.Position(collected.node.End())
	result := fact{
		File:           path,
		Line:           start.Line,
		Name:           collected.name,
		Receiver:       collected.receiver,
		Exported:       collected.exported,
		Params:         collected.params,
		TakesSQLTx:     collected.takesSQLTx,
		Span:           span{StartLine: start.Line, EndLine: end.Line},
		StringLiterals: []stringLiteral{},
		Calls:          []call{},
	}
	if collected.body == nil {
		return result
	}
	analysis := analyzeUnit(fset, collected.body)
	result.StringLiterals = analysis.literals
	result.Calls = analysis.calls
	result.HasRolePin = analysis.rolePin
	result.HasGUCWrite = analysis.gucWrite
	result.DynamicSQL = analysis.dynamicSQL
	return result
}

// analyzeUnit walks one body. A nested function literal is a unit of its own,
// so the walk stops there and its facts belong to that literal.
func analyzeUnit(fset *token.FileSet, body *ast.BlockStmt) unitAnalysis {
	analysis := unitAnalysis{
		literals:   []stringLiteral{},
		literalSet: []*ast.BasicLit{},
		argTo:      make(map[*ast.BasicLit]string),
		calls:      []call{},
	}
	ast.Inspect(body, func(node ast.Node) bool {
		if _, nested := node.(*ast.FuncLit); nested {
			return false
		}
		analysis.visit(fset, node)
		return true
	})
	analysis.applyArgTo()
	return analysis
}

func (a *unitAnalysis) visit(fset *token.FileSet, node ast.Node) {
	switch typed := node.(type) {
	case *ast.BasicLit:
		a.visitLiteral(fset, typed)
	case *ast.CallExpr:
		a.visitCall(typed)
	}
}

func (a *unitAnalysis) visitLiteral(fset *token.FileSet, lit *ast.BasicLit) {
	if lit.Kind != token.STRING {
		return
	}
	text := unquote(lit.Value)
	a.literals = append(a.literals, stringLiteral{
		Text: text,
		Line: fset.Position(lit.Pos()).Line,
	})
	a.literalSet = append(a.literalSet, lit)
	if rolePinPattern.MatchString(text) {
		a.rolePin = true
	}
	if gucWritePattern.MatchString(text) {
		a.gucWrite = true
	}
}

func (a *unitAnalysis) visitCall(callExpr *ast.CallExpr) {
	name, selector, ok := callTarget(callExpr.Fun)
	if !ok {
		return
	}
	if pinWrappers[name] {
		a.rolePin = true
	}
	a.calls = append(a.calls, call{Name: name, Selector: selector})
	argIndex, isSQL := sqlCalls[name]
	if !isSQL {
		return
	}
	if argIndex >= len(callExpr.Args) {
		a.dynamicSQL = true
		return
	}
	a.classifySQLArg(callExpr.Args[argIndex], name)
}

// classifySQLArg keeps dynamicSql false only for a string literal or a bare
// identifier. Everything else (concatenation, a call, a selector) is dynamic.
func (a *unitAnalysis) classifySQLArg(arg ast.Expr, name string) {
	arg = unparen(arg)
	switch typed := arg.(type) {
	case *ast.BasicLit:
		if typed.Kind == token.STRING {
			a.argTo[typed] = name
			return
		}
	case *ast.Ident:
		return
	}
	a.dynamicSQL = true
}

func (a *unitAnalysis) applyArgTo() {
	for i, lit := range a.literalSet {
		if target, ok := a.argTo[lit]; ok {
			a.literals[i].ArgTo = target
		}
	}
}

func callTarget(expression ast.Expr) (string, bool, bool) {
	switch typed := expression.(type) {
	case *ast.Ident:
		return typed.Name, false, true
	case *ast.SelectorExpr:
		return typed.Sel.Name, true, true
	case *ast.IndexExpr:
		return callTarget(typed.X)
	case *ast.IndexListExpr:
		return callTarget(typed.X)
	case *ast.ParenExpr:
		return callTarget(typed.X)
	}
	return "", false, false
}

func unparen(expression ast.Expr) ast.Expr {
	for {
		paren, ok := expression.(*ast.ParenExpr)
		if !ok {
			return expression
		}
		expression = paren.X
	}
}

func paramTypes(function *ast.FuncType) []string {
	params := []string{}
	if function == nil || function.Params == nil {
		return params
	}
	for _, field := range function.Params.List {
		text := exprText(field.Type)
		repeats := len(field.Names)
		if repeats == 0 {
			repeats = 1
		}
		for range repeats {
			params = append(params, text)
		}
	}
	return params
}

func receiverType(fields *ast.FieldList) string {
	if fields == nil || len(fields.List) == 0 {
		return ""
	}
	return exprText(fields.List[0].Type)
}

func exprText(expression ast.Expr) string {
	var buffer strings.Builder
	if err := printer.Fprint(&buffer, token.NewFileSet(), expression); err != nil {
		return ""
	}
	return buffer.String()
}

// takesSQLTx reports whether a parameter is a transaction handle: Tx, *sql.Tx,
// pgx.Tx, or a pointer or slice of one. The wrapper types the repository uses
// all end in Tx.
func takesSQLTx(params []string) bool {
	for _, param := range params {
		base := strings.TrimLeft(strings.TrimSpace(param), "*[]")
		if dot := strings.LastIndexByte(base, '.'); dot >= 0 {
			base = base[dot+1:]
		}
		if bracket := strings.IndexByte(base, '['); bracket >= 0 {
			base = base[:bracket]
		}
		if base == "Tx" || strings.HasSuffix(base, "Tx") {
			return true
		}
	}
	return false
}

func unquote(value string) string {
	if text, err := strconv.Unquote(value); err == nil {
		return text
	}
	return value
}
