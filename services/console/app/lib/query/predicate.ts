import type { CompareOperator, QueryClause, QueryState } from "./types"

/**
 * The predicate half of the query language (spec §7).
 *
 * Pure and framework-free: a state and a row in, a boolean out. Three honesty
 * rules are enforced here rather than in the pages:
 *
 * - A field the caller did not declare never matches, so an unsupported filter
 *   narrows the result instead of silently widening it.
 * - A unit that does not fit the declared field kind never matches, instead of
 *   being coerced into a plausible comparison.
 * - Negation inverts the clause, so `-status:error` is the complement of
 *   `status:error` over the same rows.
 *
 * `*` is matched by a linear glob, never by a generated regular expression: the
 * pattern comes from the address bar and the session list evaluates it during
 * render. See `compileWildcard`.
 */

export type QueryFieldKind = "text" | "number" | "count" | "duration"

export type PredicateOptions = {
  /** Declared fields and their kinds. Unlisted fields never match. */
  fields?: Record<string, QueryFieldKind>
  /** Keys searched by free text, in order. */
  textFields?: string[]
  /** Query field name -> record property, when they differ. */
  aliases?: Record<string, string>
}

const DEFAULT_TEXT_FIELDS = ["title", "snippet", "text"]

const DURATION_MS: Record<string, number> = { ms: 1, s: 1000, m: 60_000, h: 3_600_000, d: 86_400_000 }
const COUNT_MULTIPLIER: Record<string, number> = { k: 1_000, m: 1_000_000, b: 1_000_000_000 }

/** A compiled pattern: interpreted once, applied to every row's text. */
export type TextMatcher = (text: string) => boolean

const STAR = "*"
const LINE_BREAK = "\n"

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null
}

function readPath(row: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((current, key) => (isRecord(current) ? current[key] : undefined), row)
}

function asArray(value: unknown): unknown[] {
  if (Array.isArray(value)) return value
  return value === undefined || value === null ? [] : [value]
}

function presence(value: unknown): boolean {
  if (value === undefined || value === null || value === false || value === "") return false
  if (Array.isArray(value)) return value.length > 0
  return true
}

/**
 * One anchored glob match, in linear time and constant space.
 *
 * Split the pattern on `*`: the first segment must be a prefix, the last a
 * suffix, and every middle segment must appear in order between them. Each
 * search starts where the previous match ended, so the scans never overlap and
 * the whole match is bounded by the text length plus one pass over the pattern.
 *
 * `*` matches any run that does not contain a newline, which is what the `.*`
 * the old implementation generated did — `.` does not cross a line break, and
 * the pattern is anchored at both ends. A gap that holds one therefore fails the
 * match, exactly as the generated expression failed it.
 */
function segmentsMatch(segments: string[], text: string): boolean {
  const first = segments[0]!
  const last = segments[segments.length - 1]!
  if (!text.startsWith(first) || !text.endsWith(last)) return false
  const limit = text.length - last.length
  let cursor = first.length
  if (cursor > limit) return false
  const broken = text.includes(LINE_BREAK)
  for (let index = 1; index < segments.length - 1; index += 1) {
    const segment = segments[index]!
    if (segment === "") continue
    const at = text.indexOf(segment, cursor)
    // The first occurrence is the earliest one, so a match past the suffix
    // boundary means every later occurrence is past it too.
    if (at === -1 || at + segment.length > limit) return false
    if (broken && text.slice(cursor, at).includes(LINE_BREAK)) return false
    cursor = at + segment.length
  }
  if (broken && text.slice(cursor, limit).includes(LINE_BREAK)) return false
  return cursor <= limit
}

/**
 * Compile `*`-wildcard matching without building a regular expression.
 *
 * A `.*` per `*` is the defect this replaces: `.test()` backtracks, so a short
 * pattern with many stars followed by a suffix that does not match explores an
 * exponential number of paths against an ordinary value, and a crafted `q` in
 * the address bar freezes the page. Matching the segments directly is linear.
 */
export function compileWildcard(pattern: string): TextMatcher {
  const segments = pattern.toLowerCase().split(STAR)
  if (segments.length === 1) {
    const literal = segments[0]!
    return (text) => text.toLowerCase() === literal
  }
  return (text) => segmentsMatch(segments, text.toLowerCase())
}

/**
 * A compiled matcher for one clause value: a case-insensitive substring, or an
 * anchored wildcard match when the value carries a `*`.
 */
export function compileTextMatcher(value: string, wildcard: boolean): TextMatcher {
  if (wildcard) return compileWildcard(value)
  const needle = value.toLowerCase()
  return (text) => text.toLowerCase().includes(needle)
}

/**
 * The text a row value contributes to matching: the value itself for a string,
 * its JSON form for a record, and its own string form for a primitive. Written
 * as explicit branches so no non-string is coerced by `String()`, which is how
 * a record would silently become `[object Object]`.
 */
function searchableText(value: unknown): string {
  if (typeof value === "string") return value
  if (typeof value === "object") return JSON.stringify(value)
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") {
    return value.toString()
  }
  if (typeof value === "symbol") return value.toString()
  if (typeof value === "function") return Function.prototype.toString.call(value)
  return ""
}

function textMatches(candidate: unknown, matches: TextMatcher): boolean {
  if (Array.isArray(candidate)) {
    return candidate.some((entry) => textMatches(entry, matches))
  }
  if (candidate === null || candidate === undefined) return false
  return matches(searchableText(candidate))
}

/** Coerce a record value into a comparable number, or `null` when it is not one. */
function toNumber(value: unknown, kind: QueryFieldKind): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null
  if (typeof value !== "string") return null
  const text = value.trim().replaceAll(",", "")
  if (/^\d+(?:\.\d+)?$/.test(text)) return Number(text)
  if (kind === "duration") {
    const duration = /^(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)$/i.exec(text)
    if (duration) return Number(duration[1]!) * (DURATION_MS[duration[2]!.toLowerCase()] ?? 1)
  }
  return null
}

/** Scale a comparison amount into the field's base unit, or `null` if the unit cannot. */
function scaleAmount(amount: number, unit: string | null, kind: QueryFieldKind): number | null {
  if (!unit) return amount
  const normalised = unit.toLowerCase()
  if (kind === "duration") {
    const factor = DURATION_MS[normalised]
    return factor === undefined ? null : amount * factor
  }
  if (kind === "count" || kind === "number") {
    const factor = COUNT_MULTIPLIER[normalised]
    return factor === undefined ? null : amount * factor
  }
  return null
}

function compare(left: number, op: CompareOperator, right: number): boolean {
  if (op === ">") return left > right
  if (op === ">=") return left >= right
  if (op === "<") return left < right
  return left <= right
}

function clauseMatches(clause: QueryClause, row: unknown, options: PredicateOptions): boolean {
  if (clause.type === "text") {
    const fields = options.textFields ?? DEFAULT_TEXT_FIELDS
    const matches = compileTextMatcher(clause.value, false)
    return fields.some((field) => textMatches(readPath(row, field), matches))
  }

  const key = options.aliases?.[clause.field] ?? clause.field

  if (clause.type === "has") {
    return presence(readPath(row, key))
  }

  const declared = options.fields?.[clause.field]
  if (declared === undefined) return false

  const raw = readPath(row, key)

  if (clause.type === "filter") {
    const matches = compileTextMatcher(clause.value, clause.wildcard)
    return asArray(raw).some((entry) => textMatches(entry, matches))
  }

  if (clause.type === "any") {
    const matchers = clause.values.map((value) => compileTextMatcher(value, value.includes(STAR)))
    return asArray(raw).some((entry) => matchers.some((matches) => textMatches(entry, matches)))
  }

  const expected = scaleAmount(clause.amount, clause.unit, declared)
  if (expected === null) return false
  const actual = toNumber(raw, declared)
  if (actual === null) return false
  return compare(actual, clause.op, expected)
}

export function createPredicate<T>(state: QueryState, options: PredicateOptions = {}): (row: T) => boolean {
  const clauses = state.clauses
  return (row: T): boolean =>
    clauses.every((clause) => {
      const matched = clauseMatches(clause, row, options)
      return clause.negated ? !matched : matched
    })
}
