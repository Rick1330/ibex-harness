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

function quoteIfNeeded(value: string): string {
  return needsQuoting(value) ? `"${value.replaceAll('"', '\\"')}"` : value
}

/** Split a query into clauses on whitespace, respecting quotes and parentheses. */
function splitClauses(input: string): { clauses: string[]; errors: QueryError[] } {
  const clauses: string[] = []
  const errors: QueryError[] = []
  let current = ""
  let quote = false
  let depth = 0

  for (const character of input) {
    if (character === '"') {
      quote = !quote
      current += character
      continue
    }
    if (!quote && character === "(") depth += 1
    if (!quote && character === ")") depth -= 1
    if (!quote && depth === 0 && /\s/.test(character)) {
      if (current) clauses.push(current)
      current = ""
      continue
    }
    current += character
  }

  if (current) clauses.push(current)
  if (depth < 0) errors.push({ raw: input.trim(), reason: "Unbalanced parentheses" })

  return { clauses, errors }
}

function parseGroupValues(inner: string): string[] {
  return inner
    .split(/\s+OR\s+/i)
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

function parseClause(raw: string, state: QueryState): ClauseResult {
  const negated = raw.startsWith("-") && raw.length > 1
  const body = negated ? raw.slice(1) : raw

  if (body.startsWith('"')) {
    if (!body.endsWith('"') || body.length < 2) {
      return { error: { raw, reason: "Unterminated quote" } }
    }
    return { clause: { type: "text", value: body.slice(1, -1), phrase: true, negated } }
  }

  const colon = body.indexOf(":")
  if (colon <= 0) {
    return { clause: { type: "text", value: body, phrase: false, negated } }
  }

  const field = body.slice(0, colon)
  const rest = body.slice(colon + 1)

  if (!FIELD_PATTERN.test(field)) {
    return { clause: { type: "text", value: body, phrase: false, negated } }
  }

  if (!negated && SPECIAL_KEYS.has(field) && !rest.startsWith("(") && applySpecial(field, rest, state)) {
    return { special: true }
  }

  if (field === "has") {
    const target = unquote(rest)
    if (!FIELD_PATTERN.test(target)) {
      return { error: { raw, reason: `has: needs a field name, got “${target}”` } }
    }
    return { clause: { type: "has", field: target, negated } }
  }

  if (rest.startsWith("(")) {
    if (!rest.endsWith(")")) {
      return { error: { raw, reason: "Unclosed group" } }
    }
    const values = parseGroupValues(rest.slice(1, -1))
    if (values.length === 0) {
      return { error: { raw, reason: `Empty group for field “${field}”` } }
    }
    return { clause: { type: "any", field, values, negated } }
  }

  const comparison = COMPARE_PATTERN.exec(rest)
  if (comparison) {
    const [, op, amount, unit] = comparison
    return {
      clause: {
        type: "compare",
        field,
        op: op as CompareOperator,
        amount: Number(amount),
        unit: unit ? unit : null,
        negated,
      },
    }
  }

  if (rest === "") {
    return { error: { raw, reason: `Missing value after “${field}:”` } }
  }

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
