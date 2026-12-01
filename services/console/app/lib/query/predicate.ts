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

function wildcardToRegExp(pattern: string): RegExp {
  const escaped = pattern.replace(/[.+?^${}()|[\]\\]/g, String.raw`\$&`).replaceAll("*", ".*")
  return new RegExp(`^${escaped}$`, "i")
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

function textMatches(candidate: unknown, value: string, wildcard: boolean): boolean {
  if (Array.isArray(candidate)) {
    return candidate.some((entry) => textMatches(entry, value, wildcard))
  }
  if (candidate === null || candidate === undefined) return false
  const text = searchableText(candidate)
  if (wildcard) return wildcardToRegExp(value).test(text)
  return text.toLowerCase().includes(value.toLowerCase())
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
    return fields.some((field) => textMatches(readPath(row, field), clause.value, false))
  }

  const key = options.aliases?.[clause.field] ?? clause.field

  if (clause.type === "has") {
    return presence(readPath(row, key))
  }

  const declared = options.fields?.[clause.field]
  if (declared === undefined) return false

  const raw = readPath(row, key)

  if (clause.type === "filter") {
    return asArray(raw).some((entry) => textMatches(entry, clause.value, clause.wildcard))
  }

  if (clause.type === "any") {
    return asArray(raw).some((entry) =>
      clause.values.some((value) => textMatches(entry, value, value.includes("*"))),
    )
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
