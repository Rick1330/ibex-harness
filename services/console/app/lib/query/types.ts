/**
 * The console query language: types.
 *
 * One state, three editors (bar, facet panel, filter builder) and one URL. This
 * module is pure: no DOM, no Vue, no data access. See `parse.ts` for the grammar,
 * `predicate.ts` for matching and `url.ts` for URL state.
 */

export type CompareOperator = ">" | ">=" | "<" | "<="

export type QueryClause =
  /** `field:value`, `-field:value`; `wildcard` when the value contains `*`. */
  | { type: "filter"; field: string; value: string; wildcard: boolean; negated: boolean }
  /** `field:(a OR b)` */
  | { type: "any"; field: string; values: string[]; negated: boolean }
  /** `has:field`, `-has:field` */
  | { type: "has"; field: string; negated: boolean }
  /** `latency:>5s` */
  | { type: "compare"; field: string; op: CompareOperator; amount: number; unit: string | null; negated: boolean }
  /** Free text or a quoted phrase. */
  | { type: "text"; value: string; phrase: boolean; negated: boolean }

export type QueryRange = {
  /** Preset identifier, e.g. `24h`. */
  preset: string | null
  /** Explicit bounds, ISO-8601, used when the reader brushes a chart. */
  from: string | null
  to: string | null
}

export type QuerySort = {
  field: string
  direction: "asc" | "desc"
}

export type QueryState = {
  clauses: QueryClause[]
  range: QueryRange
  sort: QuerySort | null
  group: string | null
  view: string | null
}

export type QueryError = {
  /** The clause text that could not be parsed. */
  raw: string
  /** Why it failed, phrased for a reader. */
  reason: string
}

/** One rendered token. `field` is empty for free text and phrases. */
export type IxQueryTokenView = {
  field: string
  value: string
  negated: boolean
  kind: QueryClause["type"]
}

export type ParseResult = {
  state: QueryState
  /** Rendering tokens, one per clause, in input order. */
  tokens: IxQueryTokenView[]
  errors: QueryError[]
}

export const EMPTY_QUERY_STATE: QueryState = {
  clauses: [],
  range: { preset: null, from: null, to: null },
  sort: null,
  group: null,
  view: null,
}
