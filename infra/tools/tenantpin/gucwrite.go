package main

import (
	"regexp"
	"strings"
)

// proseLiteral matches Go format verbs and brace placeholders, mirroring
// PROSE_LITERAL in tenant_pin_rules.py. A literal carrying one is a log or
// format line, not executed SQL.
var proseLiteral = regexp.MustCompile(`%(?:\[[0-9]+\]|[-+ #0-9.*])*[a-zA-Z]|\{\}`)

// sqlCommentStripper removes SQL comments while preserving quoted strings and
// identifiers verbatim. It mirrors _strip_comments in tenant_pin_rules.py.
type sqlCommentStripper struct {
	text  string
	index int
	last  int
	parts []string
}

func (s *sqlCommentStripper) stripped() string {
	for s.index < len(s.text) {
		if s.skipOpaque() {
			continue
		}
		if s.skipComment() {
			continue
		}
		s.index++
	}
	s.parts = append(s.parts, s.text[s.last:])
	return strings.Join(s.parts, "")
}

func (s *sqlCommentStripper) skipOpaque() bool {
	scanner := sqlScanner{text: s.text, index: s.index}
	if start, ok := scanner.stringPrefix(); ok {
		scanner.scanString(start)
		s.index = scanner.index
		return true
	}
	switch s.text[s.index] {
	case '\'', '"':
		scanner.scanString(stringStart{quote: s.text[s.index]})
		s.index = scanner.index
		return true
	case '$':
		return s.skipDollarQuote()
	}
	return false
}

func (s *sqlCommentStripper) skipDollarQuote() bool {
	scanner := sqlScanner{text: s.text, index: s.index}
	if !scanner.dollarQuoteBoundary() {
		return false
	}
	if scanner.dollarDelimiterEnd() < 0 {
		return false
	}
	scanner.scanDollar()
	s.index = scanner.index
	return true
}

func (s *sqlCommentStripper) skipComment() bool {
	if !s.startsComment() {
		return false
	}
	end := s.commentEnd()
	s.parts = append(s.parts, s.text[s.last:s.index], " ")
	s.index = end
	s.last = end
	return true
}

func (s *sqlCommentStripper) startsComment() bool {
	if strings.HasPrefix(s.text[s.index:], "/*") {
		return true
	}
	return strings.HasPrefix(s.text[s.index:], "--")
}

func (s *sqlCommentStripper) commentEnd() int {
	if strings.HasPrefix(s.text[s.index:], "/*") {
		return s.blockCommentEnd()
	}
	return s.lineCommentEnd()
}

func (s *sqlCommentStripper) blockCommentEnd() int {
	end, ok := blockCommentEnd(s.text[s.index:])
	if !ok {
		return len(s.text)
	}
	return s.index + end
}

func (s *sqlCommentStripper) lineCommentEnd() int {
	newline := strings.IndexByte(s.text[s.index+2:], '\n')
	if newline < 0 {
		return len(s.text)
	}
	return s.index + 2 + newline + 1
}

// gucCheck carries the statement cursor and the small amount of state needed
// to validate one GUC-write prefix. Keeping the state on the receiver avoids
// primitive-argument helper signatures.
type gucCheck struct {
	sqlCursor
	depth            int
	targetSeen       bool
	clauseSeen       bool
	assigned         bool
	assignmentTarget bool
}

func newGucCheck(tokens sqlTokens) gucCheck {
	return gucCheck{sqlCursor: sqlCursor{tokens: tokens}}
}

func (g *gucCheck) step() {
	g.sqlCursor = g.sqlCursor.next()
}

// skipLeadingSemicolons steps over empty statements before the first token.
func (g *gucCheck) skipLeadingSemicolons() {
	for g.punct() == ";" {
		g.step()
	}
}

// allowsGUCWrite checks a bounded statement prefix before scanning for a GUC
// write. Leading grouping parentheses are allowed only before a query starter,
// never before a bare call or a statement separator.
func (g *gucCheck) allowsGUCWrite() bool {
	if g.punct() == "(" {
		return g.parenthesizedQueryAllowsGUCWrite()
	}
	return g.statementAllowsGUCWrite()
}

func (g *gucCheck) parenthesizedQueryAllowsGUCWrite() bool {
	g.skipLeadingParens()
	if !g.isParenthesizedQueryStarter() {
		return false
	}
	return g.statementAllowsGUCWrite()
}

func (g *gucCheck) statementAllowsGUCWrite() bool {
	switch strings.ToLower(g.word()) {
	case "select", "values", "with":
		return g.basicStatementAllowsGUCWrite()
	case "update":
		return g.updateAllowsGUCWrite()
	case "insert":
		return g.insertAllowsGUCWrite()
	case "delete":
		return g.deleteAllowsGUCWrite()
	case "explain":
		return g.explainAllowsGUCWrite()
	}
	return false
}

func (g *gucCheck) basicStatementAllowsGUCWrite() bool {
	if !g.startsAllowedStatement() {
		return false
	}
	return g.containsGUCWrite()
}

func (g *gucCheck) skipLeadingParens() {
	for g.punct() == "(" {
		g.step()
	}
}

func (g *gucCheck) isParenthesizedQueryStarter() bool {
	switch strings.ToLower(g.word()) {
	case "select", "with", "values", "table":
		return true
	}
	return false
}

// updateAllowsGUCWrite requires an UPDATE target, a SET keyword, and an
// assignment target followed by "=" before the call.
func (g *gucCheck) updateAllowsGUCWrite() bool {
	if !g.afterUpdateSet() {
		return false
	}
	return g.updateAssignmentAllowsGUCWrite()
}

func (g *gucCheck) afterUpdateSet() bool {
	g.step()
	for !g.atEnd() {
		if g.isUpdateTargetStop() {
			return false
		}
		if strings.EqualFold(g.word(), "set") {
			g.step()
			return true
		}
		g.step()
	}
	return false
}

func (g *gucCheck) isUpdateTargetStop() bool {
	if g.startsGUCWrite() {
		return true
	}
	return g.punct() == ";"
}

func (g *gucCheck) updateAssignmentAllowsGUCWrite() bool {
	g.assigned = false
	g.assignmentTarget = false
	for !g.atEnd() {
		if g.startsGUCWrite() {
			return g.assigned
		}
		if g.punct() == ";" {
			return g.assignedSuffixAllowsGUCWrite()
		}
		if !g.advanceUpdateAssignment() {
			return false
		}
		g.step()
	}
	return false
}

func (g *gucCheck) assignedSuffixAllowsGUCWrite() bool {
	if !g.assigned {
		return false
	}
	return g.suffixContainsGUCWrite()
}

func (g *gucCheck) suffixContainsGUCWrite() bool {
	g.step()
	return g.containsGUCWrite()
}

func (g *gucCheck) advanceUpdateAssignment() bool {
	if g.assigned {
		return true
	}
	return g.applyUpdateAssignmentToken()
}

func (g *gucCheck) applyUpdateAssignmentToken() bool {
	switch g.punct() {
	case "=":
		return g.markUpdateAssigned()
	case ",":
		return false
	}
	if strings.EqualFold(g.word(), "where") {
		return false
	}
	g.assignmentTarget = true
	return true
}

func (g *gucCheck) markUpdateAssigned() bool {
	if !g.assignmentTarget {
		return false
	}
	g.assigned = true
	return true
}

// insertAllowsGUCWrite requires INTO, a target, and a VALUES/SELECT/WITH/TABLE
// source before the call; a column list is skipped as a parenthesized group.
func (g *gucCheck) insertAllowsGUCWrite() bool {
	if !g.afterInsertInto() {
		return false
	}
	g.targetSeen = false
	g.depth = 0
	return g.insertBodyAllowsGUCWrite()
}

func (g *gucCheck) afterInsertInto() bool {
	g.step()
	if !strings.EqualFold(g.word(), "into") {
		return false
	}
	g.step()
	return true
}

func (g *gucCheck) insertBodyAllowsGUCWrite() bool {
	for !g.atEnd() {
		if g.depth > 0 {
			g.adjustParenDepth()
			g.step()
			continue
		}
		if g.insertTopLevelStop() {
			return false
		}
		if result, handled := g.insertSourceGUCWrite(); handled {
			return result
		}
		if g.isInsertTargetToken() {
			g.targetSeen = true
		}
		g.adjustParenDepth()
		g.step()
	}
	return false
}

func (g *gucCheck) insertTopLevelStop() bool {
	if g.startsGUCWrite() {
		return true
	}
	return g.punct() == ";"
}

func (g *gucCheck) isInsertTargetToken() bool {
	if g.punct() == "(" {
		return false
	}
	return g.isIdentifier()
}

func (g *gucCheck) adjustParenDepth() {
	switch g.punct() {
	case "(":
		g.depth++
	case ")":
		if g.depth > 0 {
			g.depth--
		}
	}
}

// insertSourceGUCWrite handles a VALUES/SELECT/WITH/TABLE source word and
// reports whether the source tokens contain a GUC write.
func (g *gucCheck) insertSourceGUCWrite() (bool, bool) {
	switch strings.ToLower(g.word()) {
	case "values":
		g.step()
		return g.targetSeen && g.valuesSourceAllowsGUCWrite(), true
	case "select", "with", "table":
		g.step()
		return g.targetSeen && g.containsGUCWrite(), true
	}
	return false, false
}

func (g *gucCheck) valuesSourceAllowsGUCWrite() bool {
	if g.punct() != "(" {
		return false
	}
	return g.containsGUCWrite()
}

// deleteAllowsGUCWrite requires FROM, a target, and a WHERE/USING/RETURNING
// clause before the call.
func (g *gucCheck) deleteAllowsGUCWrite() bool {
	if !g.afterDeleteFrom() {
		return false
	}
	g.targetSeen = false
	g.clauseSeen = false
	return g.deleteBodyAllowsGUCWrite()
}

func (g *gucCheck) afterDeleteFrom() bool {
	g.step()
	if !strings.EqualFold(g.word(), "from") {
		return false
	}
	g.step()
	return true
}

func (g *gucCheck) deleteBodyAllowsGUCWrite() bool {
	for !g.atEnd() {
		if g.punct() == ";" {
			return g.suffixContainsGUCWrite()
		}
		if g.startsGUCWrite() {
			return g.deleteClauseSatisfied()
		}
		g.deleteStep()
		g.step()
	}
	return false
}

func (g *gucCheck) deleteStep() {
	if g.targetSeen {
		g.clauseSeen = g.clauseSeen || g.isDeleteClauseWord()
		return
	}
	g.targetSeen = g.deleteTargetToken()
}

func (g *gucCheck) deleteClauseSatisfied() bool {
	return g.targetSeen && g.clauseSeen
}

func (g *gucCheck) deleteTargetToken() bool {
	if !g.isIdentifier() {
		return false
	}
	return !strings.EqualFold(g.word(), "only")
}

func (g *gucCheck) isDeleteClauseWord() bool {
	switch strings.ToLower(g.word()) {
	case "where", "using", "returning":
		return true
	}
	return false
}

// explainAllowsGUCWrite consumes optional EXPLAIN options and requires a
// nested statement starter before crediting a write.
func (g *gucCheck) explainAllowsGUCWrite() bool {
	g.step()
	for !g.atEnd() && g.isExplainOption() {
		g.step()
	}
	if !g.skipExplainOptionGroup() {
		return false
	}
	if g.atEnd() {
		return false
	}
	return g.allowsGUCWrite()
}

func (g *gucCheck) isExplainOption() bool {
	switch strings.ToLower(g.word()) {
	case "analyze", "analyse", "verbose":
		return true
	}
	return false
}

func (g *gucCheck) skipExplainOptionGroup() bool {
	if !g.isExplainOptionGroup() {
		return true
	}
	g.depth = 0
	return g.skipBalancedGroup()
}

func (g *gucCheck) isExplainOptionGroup() bool {
	if g.punct() != "(" {
		return false
	}
	return !g.nextWordIsStatementStarter()
}

func (g *gucCheck) nextWordIsStatementStarter() bool {
	switch strings.ToLower(g.next().word()) {
	case "select", "with", "values", "table", "insert", "update", "delete":
		return true
	}
	return false
}

func (g *gucCheck) skipBalancedGroup() bool {
	for !g.atEnd() {
		g.adjustParenDepth()
		reachedEnd := g.depth == 0
		g.step()
		if reachedEnd {
			return true
		}
	}
	return false
}

func (c sqlCursor) startsAllowedStatement() bool {
	switch strings.ToLower(c.word()) {
	case "select":
		return true
	case "values":
		return c.next().punct() == "("
	case "with":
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
