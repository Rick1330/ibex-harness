package bootstrap

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strings"

	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
)

// The per-agent memory credential map mirrors
// packages/ibex_credentials/src/ibex_credentials/memory.py so the bootstrap
// command and the Python consumers accept and reject exactly the same values.
// Errors name only the env var, the 0-based entry index and the field; the raw
// JSON and the token value never appear in a message.
const (
	memoryCredentialsEnvVar       = "IBEX_BOOTSTRAP_MEMORY_CREDENTIALS"
	maxMemoryCredentialEntries    = 1024
	maxMemoryCredentialTokenBytes = 128
	maxMemoryCredentialsRawBytes  = 512 * 1024

	// credentialWhitespaceCutset is exactly the rune set Python str.strip()
	// treats as whitespace: Unicode White_Space plus U+001C..U+001F.
	credentialWhitespaceCutset = "\t\n\v\f\r \x1c\x1d\x1e\x1f\u0085\u00a0\u1680" +
		"\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a" +
		"\u2028\u2029\u202f\u205f\u3000"
)

var memoryCredentialPATPattern = regexp.MustCompile(
	`^ibex_pat_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_[A-Za-z0-9_-]{16,128}$`,
)

// memoryCredentialEntry is one validated map entry. The prefix is derived from
// the token after the strict pattern check, so callers never re-parse.
type memoryCredentialEntry struct {
	orgID   uuid.UUID
	agentID uuid.UUID
	token   string
	prefix  string
}

type credentialField struct {
	key   string
	label string
}

var (
	credentialFieldOrgID   = credentialField{key: "org_id", label: "org_id"}
	credentialFieldAgentID = credentialField{key: "agent_id", label: "agent_id"}
)

// memoryCredentialParser carries the env var name and trimmed text so
// validation helpers do not each take a label string argument.
type memoryCredentialParser struct {
	envVar string
	text   string
}

type credentialIssue struct {
	parser memoryCredentialParser
	index  int
	field  credentialField
}

func (i credentialIssue) shapeError() error {
	return fmt.Errorf(
		"%s entry %d must contain exactly org_id, agent_id, and token",
		i.parser.envVar, i.index,
	)
}

func (i credentialIssue) uuidError() error {
	return fmt.Errorf(
		"%s entry %d %s must be a canonical UUID",
		i.parser.envVar, i.index, i.field.label,
	)
}

func (i credentialIssue) tokenStringError() error {
	return fmt.Errorf(
		"%s entry %d token must be a string", i.parser.envVar, i.index,
	)
}

func (i credentialIssue) patError() error {
	return fmt.Errorf(
		"%s entry %d token must be a PAT-shaped ibex_pat_<uuid>_<secret> value",
		i.parser.envVar, i.index,
	)
}

// parseMemoryCredentials decodes and validates the JSON credential list for
// envVar. An empty or whitespace-only value is an empty map.
func parseMemoryCredentials(raw, envVar string) ([]memoryCredentialEntry, error) {
	p := memoryCredentialParser{
		envVar: envVar,
		text:   strings.Trim(raw, credentialWhitespaceCutset),
	}
	return p.parse()
}

func (p memoryCredentialParser) parse() ([]memoryCredentialEntry, error) {
	if p.text == "" {
		return nil, nil
	}
	if len(p.text) > maxMemoryCredentialsRawBytes {
		return nil, fmt.Errorf("%s exceeds the maximum size", p.envVar)
	}
	items, err := p.decodeList()
	if err != nil {
		return nil, err
	}
	return p.validateEntries(items)
}

func (p memoryCredentialParser) decodeList() ([]any, error) {
	var payload any
	if err := json.Unmarshal([]byte(p.text), &payload); err != nil {
		return nil, fmt.Errorf("%s must be valid JSON", p.envVar)
	}
	items, ok := payload.([]any)
	if !ok {
		return nil, fmt.Errorf("%s must be a JSON list", p.envVar)
	}
	return p.checkEntryCount(items)
}

func (p memoryCredentialParser) checkEntryCount(items []any) ([]any, error) {
	if len(items) > maxMemoryCredentialEntries {
		return nil, fmt.Errorf("%s must contain at most %d entries", p.envVar, maxMemoryCredentialEntries)
	}
	return items, nil
}

type credentialAccumulator struct {
	entries    []memoryCredentialEntry
	seenKeys   map[[2]uuid.UUID]bool
	seenTokens map[string]bool
}

func newCredentialAccumulator(items []any) *credentialAccumulator {
	capacity := len(items)
	return &credentialAccumulator{
		entries:    make([]memoryCredentialEntry, 0, capacity),
		seenKeys:   make(map[[2]uuid.UUID]bool, capacity),
		seenTokens: make(map[string]bool, capacity),
	}
}

func (p memoryCredentialParser) validateEntries(items []any) ([]memoryCredentialEntry, error) {
	acc := newCredentialAccumulator(items)
	walker := credentialWalker{parser: p, acc: acc, items: items}
	if err := walker.walk(); err != nil {
		return nil, err
	}
	return acc.entries, nil
}

type credentialWalker struct {
	parser memoryCredentialParser
	acc    *credentialAccumulator
	items  []any
	index  int
}

func (w credentialWalker) walk() error {
	if w.index >= len(w.items) {
		return nil
	}
	entryParser := credentialEntryParser{
		parser: w.parser,
		index:  w.index,
		item:   w.items[w.index],
	}
	entry, err := entryParser.parse()
	if err != nil {
		return err
	}
	record := credentialRecord{
		parser: w.parser, acc: w.acc, entry: entry, index: w.index,
	}
	if err := record.record(); err != nil {
		return err
	}
	next := w
	next.index++
	return next.walk()
}

type credentialRecord struct {
	parser memoryCredentialParser
	acc    *credentialAccumulator
	entry  memoryCredentialEntry
	index  int
}

func (r credentialRecord) record() error {
	key := [2]uuid.UUID{r.entry.orgID, r.entry.agentID}
	if r.acc.seenKeys[key] {
		return fmt.Errorf("%s entry %d repeats an org_id/agent_id pair", r.parser.envVar, r.index)
	}
	if r.acc.seenTokens[r.entry.token] {
		return fmt.Errorf("%s entry %d repeats a token value", r.parser.envVar, r.index)
	}
	r.acc.seenKeys[key] = true
	r.acc.seenTokens[r.entry.token] = true
	r.acc.entries = append(r.acc.entries, r.entry)
	return nil
}

type credentialEntryParser struct {
	parser memoryCredentialParser
	index  int
	item   any
}

func (e credentialEntryParser) parse() (memoryCredentialEntry, error) {
	object, ok := e.item.(map[string]any)
	if !ok {
		return memoryCredentialEntry{}, e.issue().shapeError()
	}
	if !hasExactCredentialKeys(object) {
		return memoryCredentialEntry{}, e.issue().shapeError()
	}
	fields := credentialEntryFields{parser: e.parser, index: e.index, object: object}
	return fields.parse()
}

func (e credentialEntryParser) issue() credentialIssue {
	return credentialIssue{parser: e.parser, index: e.index}
}

func hasExactCredentialKeys(object map[string]any) bool {
	if len(object) != 3 {
		return false
	}
	if _, ok := object["org_id"]; !ok {
		return false
	}
	if _, ok := object["agent_id"]; !ok {
		return false
	}
	_, ok := object["token"]
	return ok
}

type credentialEntryFields struct {
	parser memoryCredentialParser
	index  int
	object map[string]any
}

func (f credentialEntryFields) parse() (memoryCredentialEntry, error) {
	orgID, err := f.parseUUIDField(credentialFieldOrgID)
	if err != nil {
		return memoryCredentialEntry{}, err
	}
	agentID, err := f.parseUUIDField(credentialFieldAgentID)
	if err != nil {
		return memoryCredentialEntry{}, err
	}
	bearer, prefix, err := f.parseToken()
	if err != nil {
		return memoryCredentialEntry{}, err
	}
	return memoryCredentialEntry{orgID: orgID, agentID: agentID, token: bearer, prefix: prefix}, nil
}

func (f credentialEntryFields) parseUUIDField(field credentialField) (uuid.UUID, error) {
	issue := credentialIssue{parser: f.parser, index: f.index, field: field}
	text, ok := f.object[field.key].(string)
	if !ok {
		return uuid.Nil, issue.uuidError()
	}
	parser := credentialUUIDParser{issue: issue, text: text}
	return parser.parse()
}

func (f credentialEntryFields) parseToken() (string, string, error) {
	issue := credentialIssue{parser: f.parser, index: f.index}
	text, ok := f.object["token"].(string)
	if !ok {
		return "", "", issue.tokenStringError()
	}
	parser := credentialTokenParser{issue: issue, text: text}
	return parser.parse()
}

type credentialUUIDParser struct {
	issue credentialIssue
	text  string
}

func (u credentialUUIDParser) parse() (uuid.UUID, error) {
	parsed, err := uuid.Parse(u.text)
	if err != nil {
		return uuid.Nil, u.issue.uuidError()
	}
	if parsed.String() != u.text {
		return uuid.Nil, u.issue.uuidError()
	}
	return parsed, nil
}

type credentialTokenParser struct {
	issue credentialIssue
	text  string
}

func (t credentialTokenParser) parse() (string, string, error) {
	if len(t.text) > maxMemoryCredentialTokenBytes {
		return "", "", t.issue.patError()
	}
	if !memoryCredentialPATPattern.MatchString(t.text) {
		return "", "", t.issue.patError()
	}
	parsed, err := token.ParsePAT(t.text)
	if err != nil {
		return "", "", t.issue.patError()
	}
	return t.text, parsed.Prefix, nil
}
