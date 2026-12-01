import type {
  CompareOperator,
  IxQueryTokenView,
  ParseResult,
  QueryClause,
  QueryError,
  QueryState,
} from "./types"
import { EMPTY_QUERY_STATE } from "./types"

/**
 * Parse and serialise the console query language (spec §7, board 03).
 *
 * Grammar, all parts optional and combined with implicit AND:
 *
 *   clause     := '-'? ( field-spec | phrase | term )
 *   field-spec := 'has:' identifier
 *                | 'range:' value | 'from:' value | 'to:' value
 *                | 'sort:' ['-'] identifier
 *                | 'group:' identifier
 *                | 'view:' identifier
 *                | identifier ':' ( '(' value (' OR ' value)* ')' | comparison | value )
 *   comparison := ('>=' | '<=' | '>' | '<') number unit?
 *   value      := quoted | bare
 *
 * Values containing whitespace or parentheses must be quoted. A value containing
 * `*` is a wildcard. An invalid clause is reported in `errors` and kept as free
 * text, so a typo narrows the result instead of silently widening it.
 */

const FIELD_PATTERN = /^[A-Za-z_][\w.-]*$/
const COMPARE_PATTERN = /^(>=|<=|>|<)(\d+(?:\.\d+)?)([a-z%]*)$/

/** Reserved keys that live in `QueryState` rather than in a filter clause. */
const SPECIAL_KEYS = new Set(["range", "from", "to", "sort", "group", "view"])

function unquote(value: string): string {
  const trimmed = value.trim()
  if (trimmed.length >= 2 && trimmed.startsWith('"') && trimmed.endsWith('"')) {
    return trimmed.slice(1, -1)
  }
  return trimmed
}

function needsQuoting(value: string): boolean {
  return value === "" || /[\s"()]/.test(value)
}

/** A backslash and a quote, for the one place a value is re-escaped. */
const ESCAPED_QUOTE = String.raw`\"`

function quoteIfNeeded(value: string): string {
  return needsQuoting(value) ? `"${value.replaceAll('"', ESCAPED_QUOTE)}"` : value
}

function isSpace(character: string | undefined): boolean {
  return character !== undefined && /\s/.test(character)
}

/** The clause scanner's state: one transition per character. */
type ClauseScan = {
  clauses: string[]
  current: string
  quote: boolean
  depth: number
}

/** Split a query into clauses on whitespace, respecting quotes and parentheses. */
function splitClauses(input: string): { clauses: string[]; errors: QueryError[] } {
  const scan: ClauseScan = { clauses: [], current: "", quote: false, depth: 0 }
  for (const character of input) stepClause(scan, character)
  if (scan.current) scan.clauses.push(scan.current)

  const errors: QueryError[] = []
  if (scan.depth < 0) errors.push({ raw: input.trim(), reason: "Unbalanced parentheses" })

  return { clauses: scan.clauses, errors }
}

/**
 * One character of the scanner, in the grammar's order: a quote toggles quoting,
 * parentheses move the group depth only outside a quote, and whitespace
 * separates clauses only between groups.
 */
function stepClause(scan: ClauseScan, character: string): void {
  if (character === '"') {
    scan.quote = !scan.quote
    scan.current += character
    return
  }
  if (scan.quote) {
    scan.current += character
    return
  }
  if (character === "(") scan.depth += 1
  else if (character === ")") scan.depth -= 1
  else if (scan.depth === 0 && isSpace(character)) {
    if (scan.current) scan.clauses.push(scan.current)
    scan.current = ""
    return
  }
  scan.current += character
}

/**
 * Split a group's inner text on the `OR` keyword.
 *
 * This runs on the raw query string, so it scans once and never backtracks. The
 * regular expression it replaces (`\s+OR\s+`, case-insensitive) was quadratic on
 * a long run of whitespace: every start position inside the run re-scanned the
 * remainder of the run before failing, which made the parser a denial-of-service
 * surface. Here a whitespace run is measured once (`skipSpaces`), the `OR` test
 * runs once against its end, and the cursor either jumps past the separator or
 * past the whole run, so the split is linear in the input.
 */
function splitOnOr(inner: string): string[] {
  const parts: string[] = []
  let start = 0
  let cursor = 0

  while (cursor < inner.length) {
    if (!isSpace(inner[cursor])) {
      cursor += 1
      continue
    }
    // A separator can only start at the beginning of a whitespace run: every
    // position inside the run reaches the same keyword, so one test per run is
    // enough and the shared run is never re-scanned.
    const runEnd = skipSpaces(inner, cursor)
    const afterSeparator = orSeparatorEnd(inner, runEnd)
    if (afterSeparator === null) {
      cursor = runEnd
      continue
    }
    parts.push(inner.slice(start, cursor))
    start = afterSeparator
    cursor = afterSeparator
  }

  parts.push(inner.slice(start))
  return parts
}

/** The index just past `OR` and the whitespace after it, when they start at `at`. */
function orSeparatorEnd(text: string, at: number): number | null {
  if (text.slice(at, at + 2).toLowerCase() !== "or") return null
  const trailing = at + 2
  if (!isSpace(text[trailing])) return null
  return skipSpaces(text, trailing)
}

function skipSpaces(text: string, from: number): number {
  let index = from
  while (isSpace(text[index])) index += 1
  return index
}

function parseGroupValues(inner: string): string[] {
  return splitOnOr(inner)
    .map((part) => unquote(part))
    .filter((part) => part.length > 0)
}

function applySpecial(key: string, value: string, state: QueryState): boolean {
  const raw = unquote(value)
  if (raw === "") return false
  if (key === "range") {
    state.range.preset = raw
    return true
  }
  if (key === "from" || key === "to") {
    state.range[key] = raw
    return true
  }
  if (key === "sort") {
    state.sort = raw.startsWith("-")
      ? { field: raw.slice(1), direction: "desc" }
      : { field: raw, direction: "asc" }
    return true
  }
  if (key === "group") {
    state.group = raw
    return true
  }
  if (key === "view") {
    state.view = raw
    return true
  }
  return false
}

type ClauseResult = { clause: QueryClause } | { error: QueryError } | { special: true }

function textClause(value: string, phrase: boolean, negated: boolean): ClauseResult {
  return { clause: { type: "text", value, phrase, negated } }
}

/** A clause that opens with `"`: a phrase, and a phrase only when it closes. */
function parsePhrase(raw: string, body: string, negated: boolean): ClauseResult {
  if (!body.endsWith('"') || body.length < 2) {
    return { error: { raw, reason: "Unterminated quote" } }
  }
  return { clause: { type: "text", value: body.slice(1, -1), phrase: true, negated } }
}

function parseHas(raw: string, rest: string, negated: boolean): ClauseResult {
  const target = unquote(rest)
  if (!FIELD_PATTERN.test(target)) {
    return { error: { raw, reason: `has: needs a field name, got “${target}”` } }
  }
  return { clause: { type: "has", field: target, negated } }
}

/** `field:(a OR b)`. */
function parseGroup(raw: string, field: string, rest: string, negated: boolean): ClauseResult {
  if (!rest.endsWith(")")) {
    return { error: { raw, reason: "Unclosed group" } }
  }
  const values = parseGroupValues(rest.slice(1, -1))
  if (values.length === 0) {
    return { error: { raw, reason: `Empty group for field “${field}”` } }
  }
  return { clause: { type: "any", field, values, negated } }
}

/** `field:>=5s`, or null when the value is not a comparison. */
function parseComparisonClause(field: string, rest: string, negated: boolean): ClauseResult | null {
  const comparison = COMPARE_PATTERN.exec(rest)
  if (!comparison) return null
  const [, op, amount, unit] = comparison
  return {
    clause: {
      type: "compare",
      field,
      op: op as CompareOperator,
      amount: Number(amount),
      unit: unit || null,
      negated,
    },
  }
}

/** A reserved key is special only as a positive clause and never as a group. */
function isSpecialKey(field: string, negated: boolean, rest: string): boolean {
  return !negated && SPECIAL_KEYS.has(field) && !rest.startsWith("(")
}

function parseClause(raw: string, state: QueryState): ClauseResult {
  const negated = raw.startsWith("-") && raw.length > 1
  const body = negated ? raw.slice(1) : raw

  if (body.startsWith('"')) return parsePhrase(raw, body, negated)

  const colon = body.indexOf(":")
  if (colon <= 0) return textClause(body, false, negated)

  const field = body.slice(0, colon)
  const rest = body.slice(colon + 1)
  if (!FIELD_PATTERN.test(field)) return textClause(body, false, negated)

  if (isSpecialKey(field, negated, rest) && applySpecial(field, rest, state)) {
    return { special: true }
  }

  if (field === "has") return parseHas(raw, rest, negated)
  if (rest.startsWith("(")) return parseGroup(raw, field, rest, negated)

  const comparison = parseComparisonClause(field, rest, negated)
  if (comparison) return comparison

  if (rest === "") return { error: { raw, reason: `Missing value after “${field}:”` } }

  const value = unquote(rest)
  return { clause: { type: "filter", field, value, wildcard: value.includes("*"), negated } }
}

export function parseQuery(input: string): ParseResult {
  const state: QueryState = {
    clauses: [],
    range: { ...EMPTY_QUERY_STATE.range },
    sort: null,
    group: null,
    view: null,
  }
  const errors: QueryError[] = []

  const split = splitClauses(input.trim())
  errors.push(...split.errors)

  for (const raw of split.clauses) {
    const result = parseClause(raw, state)
    if ("clause" in result) {
      state.clauses.push(result.clause)
    } else if ("error" in result) {
      errors.push(result.error)
      // Keep the text so an invalid clause narrows the result rather than being
      // silently dropped; the page renders the error beside the bar.
      state.clauses.push({ type: "text", value: raw, phrase: false, negated: false })
    }
  }

  return { state, tokens: toTokens(state), errors }
}

export function toTokens(state: QueryState): IxQueryTokenView[] {
  return state.clauses.map((clause) => {
    if (clause.type === "text") {
      return { field: "", value: clause.value, negated: clause.negated, kind: clause.type }
    }
    if (clause.type === "any") {
      return { field: clause.field, value: clause.values.join(" OR "), negated: clause.negated, kind: clause.type }
    }
    if (clause.type === "compare") {
      return {
        field: clause.field,
        value: `${clause.op}${clause.amount}${clause.unit ?? ""}`,
        negated: clause.negated,
        kind: clause.type,
      }
    }
    if (clause.type === "has") {
      return { field: "has", value: clause.field, negated: clause.negated, kind: clause.type }
    }
    return { field: clause.field, value: clause.value, negated: clause.negated, kind: clause.type }
  })
}

export function serialiseClause(clause: QueryClause): string {
  const prefix = clause.negated ? "-" : ""
  if (clause.type === "text") {
    return `${prefix}${clause.phrase ? quoteIfNeeded(clause.value) : clause.value}`
  }
  if (clause.type === "has") {
    return `${prefix}has:${clause.field}`
  }
  if (clause.type === "any") {
    return `${prefix}${clause.field}:(${clause.values.map(quoteIfNeeded).join(" OR ")})`
  }
  if (clause.type === "compare") {
    return `${prefix}${clause.field}:${clause.op}${clause.amount}${clause.unit ?? ""}`
  }
  return `${prefix}${clause.field}:${quoteIfNeeded(clause.value)}`
}

/** Canonical full text, including the reserved keys. */
export function serialiseQuery(state: QueryState): string {
  const parts = state.clauses.map(serialiseClause)
  if (state.range.preset) parts.push(`range:${state.range.preset}`)
  if (state.range.from) parts.push(`from:${state.range.from}`)
  if (state.range.to) parts.push(`to:${state.range.to}`)
  if (state.sort) parts.push(`sort:${state.sort.direction === "desc" ? "-" : ""}${state.sort.field}`)
  if (state.group) parts.push(`group:${state.group}`)
  if (state.view) parts.push(`view:${state.view}`)
  return parts.join(" ")
}
