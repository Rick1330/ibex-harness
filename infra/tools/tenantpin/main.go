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
	// rolePinPattern matches the exact pin statement as the first SQL
	// statement in a literal, after any leading SQL comments are stripped.
	// Only ibex_app enforces the RLS policies, SQL keywords are
	// case-insensitive, and the trailing boundary keeps ibex_app_admin from
	// counting as a pin. A later statement or a message that merely mentions
	// the pin does not match because the pattern is anchored at the start.
	rolePinPattern = regexp.MustCompile(`(?is)^\s*(?:;\s*)*SET\s+LOCAL\s+ROLE\s+ibex_app\b(?:\s*;|$)`)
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

// applyArgTo records the call each SQL literal belongs to and classifies only
// literals passed as a SQL argument. A message, log line, or comment that
// merely names a pin or a GUC write is not SQL and does not set the flags.
func (a *unitAnalysis) applyArgTo() {
	for i, lit := range a.literalSet {
		target, ok := a.argTo[lit]
		if !ok {
			continue
		}
		a.literals[i].ArgTo = target
		statement := stripLeadingSQLComments(a.literals[i].Text)
		if rolePinPattern.MatchString(statement) {
			a.rolePin = true
		}
		if hasGucWrite(statement) {
			a.gucWrite = true
		}
	}
}

// stripLeadingSQLComments removes leading whitespace and SQL comments so a
// literal is classified by the statement that follows them.
func stripLeadingSQLComments(text string) string {
	rest := strings.TrimLeft(text, " \t\r\n")
	for {
		next, stripped := stripSQLComment(rest)
		if !stripped {
			return rest
		}
		rest = strings.TrimLeft(next, " \t\r\n")
	}
}

// stripSQLComment removes one leading /* ... */ or -- line comment. It
// reports false when the text does not open with a complete comment.
// PostgreSQL block comments nest, so the body is scanned with a depth count.
func stripSQLComment(text string) (string, bool) {
	switch {
	case strings.HasPrefix(text, "/*"):
		if end, ok := blockCommentEnd(text); ok {
			return text[end:], true
		}
	case strings.HasPrefix(text, "--"):
		if end := strings.IndexByte(text, '\n'); end >= 0 {
			return text[end+1:], true
		}
	}
	return text, false
}

// blockCommentEnd returns the offset just past the matching */ of the block
// comment that starts at offset 0, or false when it is unterminated.
func blockCommentEnd(text string) (int, bool) {
	depth := 0
	index := 0
	for index < len(text) {
		switch {
		case strings.HasPrefix(text[index:], "/*"):
			depth++
			index += 2
		case strings.HasPrefix(text[index:], "*/"):
			depth--
			index += 2
			if depth == 0 {
				return index, true
			}
		default:
			index++
		}
	}
	return len(text), false
}

type sqlTokenKind uint8

const (
	sqlWord sqlTokenKind = iota
	sqlPunct
	sqlString
	sqlDollarString
	sqlQuotedIdent
	sqlBind
)

type sqlToken struct {
	kind sqlTokenKind
	text string
}

type sqlChar byte

func (c sqlChar) isDigit() bool {
	return c >= '0' && c <= '9'
}

func (c sqlChar) isWordStart() bool {
	return c == '_' ||
		(c >= 'A' && c <= 'Z') ||
		(c >= 'a' && c <= 'z') ||
		c >= 0x80
}

func (c sqlChar) isWordPart() bool {
	return c.isWordStart() || c.isDigit()
}

type sqlScanner struct {
	text  string
	index int
}

type sqlTokens []sqlToken

type sqlCursor struct {
	tokens sqlTokens
	pos    int
}

// hasGucWrite reports whether a SQL literal writes the org GUC. The literal is
// tokenized once so comments and quoted SQL regions (string literals,
// E-strings, U& strings, dollar-quoted strings, double-quoted identifiers) do
// not contribute call syntax. A write counts when it opens the statement
// (after any leading empty-statement semicolons), or when it appears in a
// statement that opens with SELECT, WITH ... AS (, or VALUES (.
func hasGucWrite(text string) bool {
	scanner := sqlScanner{text: text}
	tokens := scanner.tokens()
	if len(tokens) == 0 {
		return false
	}
	cursor := sqlCursor{tokens: tokens}.skipLeadingSemicolons()
	if cursor.atEnd() {
		return false
	}
	if cursor.startsGUCWrite() {
		return true
	}
	if !cursor.startsAllowedStatement() {
		return false
	}
	return cursor.containsGUCWrite()
}

// skipLeadingSemicolons steps over empty statements before the first token.
func (c sqlCursor) skipLeadingSemicolons() sqlCursor {
	for c.punct() == ";" {
		c = c.next()
	}
	return c
}

// tokens scans the text once, dropping whitespace, comments, and unterminated
// literals while emitting the string, E-string, U& string, dollar-string, and
// double-quoted identifier tokens that can form a GUC write.
func (s *sqlScanner) tokens() sqlTokens {
	tokens := make(sqlTokens, 0)
	for s.index < len(s.text) {
		token, ok := s.next()
		if ok {
			tokens = append(tokens, token)
		}
	}
	return tokens
}

type stringStart struct {
	prefixLen        int
	quote            byte
	backslashEscapes bool
}

func (s *sqlScanner) next() (sqlToken, bool) {
	if s.skipIgnored() {
		return sqlToken{}, false
	}
	if start, ok := s.stringPrefix(); ok {
		return s.scanString(start)
	}
	switch s.text[s.index] {
	case '\'', '"':
		return s.scanString(stringStart{quote: s.text[s.index]})
	case '$':
		return s.scanDollar()
	}
	if sqlChar(s.text[s.index]).isWordStart() {
		return s.scanWord()
	}
	return s.scanPunct()
}

// stringPrefix recognises an E-string or U& string opener at the current
// position, treating a preceding word-part character as part of a different
// identifier.
func (s *sqlScanner) stringPrefix() (stringStart, bool) {
	if s.index > 0 && sqlChar(s.text[s.index-1]).isWordPart() {
		return stringStart{}, false
	}
	rest := s.text[s.index:]
	switch {
	case strings.HasPrefix(rest, "E'"), strings.HasPrefix(rest, "e'"):
		return stringStart{prefixLen: 1, quote: '\'', backslashEscapes: true}, true
	case strings.HasPrefix(rest, "U&'"), strings.HasPrefix(rest, "u&'"):
		return stringStart{prefixLen: 2, quote: '\''}, true
	}
	return stringStart{}, false
}

func (s *sqlScanner) skipIgnored() bool {
	if strings.IndexByte(" \t\n\r\f\v", s.text[s.index]) >= 0 {
		s.index++
		return true
	}
	if strings.HasPrefix(s.text[s.index:], "/*") {
		s.skipBlockComment()
		return true
	}
	if strings.HasPrefix(s.text[s.index:], "--") {
		s.skipLineComment()
		return true
	}
	return false
}

// skipBlockComment skips a PostgreSQL block comment. Nesting is tracked
// because PostgreSQL block comments nest, matching the Python guard.
func (s *sqlScanner) skipBlockComment() {
	rest := s.text[s.index:]
	end, ok := blockCommentEnd(rest)
	if !ok {
		s.index = len(s.text)
		return
	}
	s.index += end
}

func (s *sqlScanner) skipLineComment() {
	newline := strings.IndexByte(s.text[s.index+2:], '\n')
	if newline < 0 {
		s.index = len(s.text)
		return
	}
	s.index += 2 + newline + 1
}

// scanString scans a quoted string or identifier from its opener: prefixLen
// characters precede the opening quote, and E-strings also treat a backslash
// as escaping the following character.
func (s *sqlScanner) scanString(start stringStart) (sqlToken, bool) {
	begin := s.index
	kind := sqlString
	if start.quote == '"' {
		kind = sqlQuotedIdent
	}
	s.index += start.prefixLen + 1
	for s.index < len(s.text) {
		if start.backslashEscapes && s.text[s.index] == '\\' {
			s.index += 2
			continue
		}
		if s.text[s.index] != start.quote {
			s.index++
			continue
		}
		if s.index+1 < len(s.text) && s.text[s.index+1] == start.quote {
			s.index += 2
			continue
		}
		s.index++
		return sqlToken{kind: kind, text: s.text[begin:s.index]}, true
	}
	s.index = len(s.text)
	return sqlToken{}, false
}

func (s *sqlScanner) scanDollar() (sqlToken, bool) {
	if s.nextIsDigit() {
		return s.scanBind(), true
	}
	if !s.dollarQuoteBoundary() {
		return s.scanPunct()
	}
	delimiterEnd := s.dollarDelimiterEnd()
	if delimiterEnd < 0 {
		return s.scanPunct()
	}
	delimiter := s.text[s.index : delimiterEnd+1]
	closeOffset := strings.Index(s.text[delimiterEnd+1:], delimiter)
	if closeOffset < 0 {
		s.index = len(s.text)
		return sqlToken{}, false
	}
	start := s.index
	s.index = delimiterEnd + 1 + closeOffset + len(delimiter)
	return sqlToken{kind: sqlDollarString, text: s.text[start:s.index]}, true
}

func (s *sqlScanner) nextIsDigit() bool {
	return s.index+1 < len(s.text) && sqlChar(s.text[s.index+1]).isDigit()
}

func (s *sqlScanner) scanBind() sqlToken {
	start := s.index
	s.index += 2
	for s.index < len(s.text) && sqlChar(s.text[s.index]).isDigit() {
		s.index++
	}
	return sqlToken{kind: sqlBind, text: s.text[start:s.index]}
}

func (s *sqlScanner) dollarQuoteBoundary() bool {
	if s.index == 0 {
		return true
	}
	if sqlChar(s.text[s.index-1]).isWordPart() {
		return false
	}
	return s.text[s.index-1] != '$'
}

func (s *sqlScanner) dollarDelimiterEnd() int {
	end := s.index + 1
	if end < len(s.text) && sqlChar(s.text[end]).isWordStart() {
		end++
		for end < len(s.text) && sqlChar(s.text[end]).isWordPart() {
			end++
		}
	}
	if end >= len(s.text) {
		return -1
	}
	if s.text[end] != '$' {
		return -1
	}
	return end
}

func (s *sqlScanner) scanWord() (sqlToken, bool) {
	start := s.index
	s.index++
	for s.index < len(s.text) && sqlChar(s.text[s.index]).isWordPart() {
		s.index++
	}
	return sqlToken{kind: sqlWord, text: s.text[start:s.index]}, true
}

func (s *sqlScanner) scanPunct() (sqlToken, bool) {
	start := s.index
	s.index++
	return sqlToken{kind: sqlPunct, text: s.text[start:s.index]}, true
}

func (c sqlCursor) valid() bool {
	return c.pos >= 0 && c.pos < len(c.tokens)
}

func (c sqlCursor) atEnd() bool {
	return c.pos >= len(c.tokens)
}

func (c sqlCursor) token() sqlToken {
	if !c.valid() {
		return sqlToken{}
	}
	return c.tokens[c.pos]
}

func (c sqlCursor) word() string {
	token := c.token()
	if token.kind != sqlWord {
		return ""
	}
	return token.text
}

func (c sqlCursor) punct() string {
	token := c.token()
	if token.kind != sqlPunct {
		return ""
	}
	return token.text
}

func (c sqlCursor) kind() sqlTokenKind {
	return c.token().kind
}

func (c sqlCursor) next() sqlCursor {
	c.pos++
	return c
}

func (c sqlCursor) previous() sqlCursor {
	c.pos--
	return c
}

func (c sqlCursor) startsGUCWrite() bool {
	if c.gucCall() {
		return true
	}
	return c.gucSet()
}

func (c sqlCursor) containsGUCWrite() bool {
	for !c.atEnd() {
		if c.startsGUCWrite() {
			return true
		}
		c = c.next()
	}
	return false
}

func (c sqlCursor) startsAllowedStatement() bool {
	if strings.EqualFold(c.word(), "select") {
		return true
	}
	if strings.EqualFold(c.word(), "values") {
		return c.next().punct() == "("
	}
	if strings.EqualFold(c.word(), "with") {
		return c.withAsPrefix()
	}
	return false
}

func (c sqlCursor) withAsPrefix() bool {
	c = c.next()
	if strings.EqualFold(c.word(), "recursive") {
		c = c.next()
	}
	if !c.isIdentifier() {
		return false
	}
	c, ok := c.next().afterOptionalColumnList()
	if !ok {
		return false
	}
	if !strings.EqualFold(c.word(), "as") {
		return false
	}
	c, ok = c.next().afterMaterialized()
	if !ok {
		return false
	}
	return c.punct() == "("
}

func (c sqlCursor) isIdentifier() bool {
	token := c.token()
	if token.kind == sqlWord {
		return len(token.text) > 0
	}
	if token.kind != sqlQuotedIdent {
		return false
	}
	return len(token.text) > 2
}

func (c sqlCursor) afterOptionalColumnList() (sqlCursor, bool) {
	if c.punct() != "(" {
		return c, true
	}
	return c.afterColumnList()
}

func (c sqlCursor) afterColumnList() (sqlCursor, bool) {
	c = c.next()
	for !c.atEnd() {
		if c.punct() == ")" {
			return c.next(), true
		}
		c = c.next()
	}
	return c, false
}

func (c sqlCursor) afterMaterialized() (sqlCursor, bool) {
	if strings.EqualFold(c.word(), "not") {
		c = c.next()
		if !strings.EqualFold(c.word(), "materialized") {
			return c, false
		}
		return c.next(), true
	}
	if strings.EqualFold(c.word(), "materialized") {
		return c.next(), true
	}
	return c, true
}

func (c sqlCursor) gucCall() bool {
	if c.previous().punct() == "." {
		return false
	}
	called, ok := c.afterCallName()
	if !ok {
		return false
	}
	if called.punct() != "(" {
		return false
	}
	return called.next().isGucArgument()
}

func (c sqlCursor) afterCallName() (sqlCursor, bool) {
	if c.atPgCatalog() {
		return c.afterQualifiedCallName()
	}
	if c.atSetConfig() {
		return c.next(), true
	}
	return c, false
}

func (c sqlCursor) afterQualifiedCallName() (sqlCursor, bool) {
	if c.next().punct() != "." {
		return c, false
	}
	called := c.next().next()
	if !called.atSetConfig() {
		return c, false
	}
	return called.next(), true
}

func (c sqlCursor) atPgCatalog() bool {
	return c.atSqlName("pg_catalog")
}

func (c sqlCursor) atSetConfig() bool {
	return c.atSqlName("set_config")
}

// atSqlName matches an unquoted word case-insensitively or the exact
// lowercase double-quoted identifier (quoted identifiers preserve case).
func (c sqlCursor) atSqlName(name string) bool {
	token := c.token()
	if token.kind == sqlWord {
		return strings.EqualFold(token.text, name)
	}
	return token.kind == sqlQuotedIdent && token.text == `"`+name+`"`
}

func (c sqlCursor) isGucArgument() bool {
	token := c.token()
	switch token.kind {
	case sqlString:
		name, ok := gucStringLiteral(token.text)
		return ok && strings.EqualFold(name, "'app.current_org_id'")
	case sqlDollarString:
		return strings.EqualFold(token.text, "$$app.current_org_id$$")
	}
	return false
}

// gucStringLiteral returns the quoted body of a plain, E-string, or U& string
// token, including its surrounding single quotes.
func gucStringLiteral(text string) (string, bool) {
	for _, prefix := range []string{"", "E", "e", "U&", "u&"} {
		if strings.HasPrefix(text, prefix+"'") {
			return text[len(prefix):], true
		}
	}
	return "", false
}

func (c sqlCursor) gucSet() bool {
	if !strings.EqualFold(c.word(), "set") {
		return false
	}
	rest := c.next()
	if strings.EqualFold(rest.word(), "local") {
		rest = rest.next()
	} else if strings.EqualFold(rest.word(), "session") {
		rest = rest.next()
	}
	target, ok := rest.afterSetTarget()
	if !ok {
		return false
	}
	if target.punct() != "=" {
		return false
	}
	return target.next().isSetValue()
}

func (c sqlCursor) afterSetTarget() (sqlCursor, bool) {
	if c.isQuotedGucName() {
		return c.next(), true
	}
	return c.afterUnquotedGucTarget()
}

func (c sqlCursor) afterUnquotedGucTarget() (sqlCursor, bool) {
	if !strings.EqualFold(c.word(), "app") {
		return c, false
	}
	rest := c.next()
	if rest.punct() != "." {
		return c, false
	}
	rest = rest.next()
	if !strings.EqualFold(rest.word(), "current_org_id") {
		return c, false
	}
	return rest.next(), true
}

func (c sqlCursor) isQuotedGucName() bool {
	token := c.token()
	if token.kind != sqlQuotedIdent {
		return false
	}
	return strings.EqualFold(token.text, `"app.current_org_id"`)
}

func (c sqlCursor) isSetValue() bool {
	token := c.token()
	if token.kind == sqlBind {
		return true
	}
	return token.kind == sqlString && strings.HasPrefix(token.text, "'")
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
