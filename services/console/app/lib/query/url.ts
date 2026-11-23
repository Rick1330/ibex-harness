import type { QueryState } from "./types"
import { EMPTY_QUERY_STATE } from "./types"
import { parseQuery, serialiseClause } from "./parse"

/**
 * URL state for the query language (spec §7).
 *
 * The URL is the permalink: `?q=…&range=…&from=…&to=…&sort=…&group=…&view=…`.
 * Parameters are emitted in a fixed order, only when set, so the same state always
 * produces the same URL and a copied link reproduces the view.
 */

export const QUERY_PARAMS = ["q", "range", "from", "to", "sort", "group", "view"] as const

function readParam(params: URLSearchParams, key: string): string | null {
  const value = params.get(key)
  return value === null || value.trim() === "" ? null : value
}

export function queryStateToSearchParams(state: QueryState): URLSearchParams {
  const params = new URLSearchParams()
  const clauses = state.clauses.map(serialiseClause).join(" ")
  if (clauses) params.set("q", clauses)
  if (state.range.preset) params.set("range", state.range.preset)
  if (state.range.from) params.set("from", state.range.from)
  if (state.range.to) params.set("to", state.range.to)
  if (state.sort) params.set("sort", `${state.sort.direction === "desc" ? "-" : ""}${state.sort.field}`)
  if (state.group) params.set("group", state.group)
  if (state.view) params.set("view", state.view)
  return params
}

export function queryStateFromSearchParams(params: URLSearchParams): {
  state: QueryState
  errors: ReturnType<typeof parseQuery>["errors"]
} {
  const q = readParam(params, "q") ?? ""
  const parsed = parseQuery(q)

  const state: QueryState = {
    clauses: parsed.state.clauses,
    range: {
      preset: readParam(params, "range"),
      from: readParam(params, "from"),
      to: readParam(params, "to"),
    },
    sort: null,
    group: readParam(params, "group"),
    view: readParam(params, "view"),
  }

  const sort = readParam(params, "sort")
  if (sort) {
    state.sort = sort.startsWith("-")
      ? { field: sort.slice(1), direction: "desc" }
      : { field: sort, direction: "asc" }
  }

  // Reserved keys may also arrive inside `q`. The explicit parameter wins, so the
  // address bar is authoritative when both are present.
  const explicitRange = state.range.preset
  const explicitSort = state.sort
  if (parsed.state.range.preset && !explicitRange) state.range.preset = parsed.state.range.preset
  if (parsed.state.range.from && !state.range.from) state.range.from = parsed.state.range.from
  if (parsed.state.range.to && !state.range.to) state.range.to = parsed.state.range.to
  if (parsed.state.sort && !explicitSort) state.sort = parsed.state.sort
  if (parsed.state.group && !state.group) state.group = parsed.state.group
  if (parsed.state.view && !state.view) state.view = parsed.state.view

  return { state, errors: parsed.errors }
}

export function toQueryString(state: QueryState): string {
  return queryStateToSearchParams(state).toString()
}

export function fromQueryString(queryString: string): ReturnType<typeof queryStateFromSearchParams> {
  const normalised = queryString.startsWith("?") ? queryString.slice(1) : queryString
  return queryStateFromSearchParams(new URLSearchParams(normalised))
}

export function emptyQueryState(): QueryState {
  return {
    clauses: [],
    range: { ...EMPTY_QUERY_STATE.range },
    sort: null,
    group: null,
    view: null,
  }
}
