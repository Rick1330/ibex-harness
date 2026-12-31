import {
  clausesForValues,
  createPredicate,
  emptyRangeReason,
  groupingReason,
  queryStateFromSearchParams,
  queryStateToSearchParams,
  rangePresetReason,
  sortReason,
  timestampReason,
  type PredicateOptions,
  type QueryClause,
  type QuerySort,
  type QueryState,
} from "@/lib/query"
import {
  formatGovernNumber,
  formatGovernShortDate,
  formatGovernStamp,
} from "@/lib/govern-format"
import { operatorAuthStatus, operatorErrorCode, operatorErrorMessage } from "@/lib/operator-error"
import { operatorRequestId } from "@/lib/session-read"
import {
  defaultLiveDirectiveListQuery,
  parseLiveDirectiveListQuery,
  serializeLiveDirectiveListQuery,
  type DirectiveStateFilter,
  type LiveDirectiveListQuery,
} from "~~/shared/operator/directive-query"
import type { PublicOperatorDirectivePage } from "~~/shared/operator/public"

/**
 * View model for the v2 Directives index (board 31, with boards 03/04/05
 * behaviour).
 *
 * Two layers share one URL, exactly as the Sessions index does:
 *
 * - **request layer** — `state`, `agent_id`, `cursor`, `limit`, the four fields
 *   `operator.directives.read.v1` accepts. The codec is the frozen
 *   `shared/operator/directive-query` one, so an existing link keeps filtering
 *   the read and the BFF receives the same parameters it always did.
 * - **query layer** — `q`, `range`, `from`, `to`, `sort`, `group`, `view` from
 *   `app/lib/query`. Every one of those is applied to the page that was loaded:
 *   the contract has no server-side equivalent, so the panel says "Filtered
 *   locally · N loaded" rather than implying an organization total.
 *
 * The state filter exists in both layers, so it is kept in step: a link's
 * `state` parameter is mirrored as a `state:` clause (visible as a token) and a
 * clause edit rewrites the request field when it names exactly one value.
 *
 * Everything here is pure. The page owns the URL, the view owns rendering.
 */

export const DIRECTIVE_LIST_CONTRACT = "operator.directives.read.v1"
export const DIRECTIVE_DETAIL_CONTRACT = "operator.directives.get.v1"

export type DirectivesViewState = {
  live: LiveDirectiveListQuery
  query: QueryState
}

/** The usage window the detail read accepts; the list has no window of its own. */
export const DIRECTIVE_RANGE_PRESETS = ["24h", "7d", "30d"] as const
export type DirectiveRangePreset = (typeof DIRECTIVE_RANGE_PRESETS)[number]

const LIVE_KEYS = ["state", "agent_id", "cursor", "limit"] as const
const QUERY_KEYS = ["q", "range", "from", "to", "sort", "group", "view"] as const

const STATE_VALUES: Exclude<DirectiveStateFilter, "all">[] = ["active", "inactive"]

/**
 * The `state:` clause vocabulary.
 *
 * The served request field is `active`/`inactive`, and the query language matches
 * a text field by substring, so a clause value of `inactive` would also match
 * `active` (and the reverse). The clause therefore uses `live` — the word board
 * 31's token shows — and `off`, which collide with neither each other nor
 * `active`. The mapping to the request field lives here and nowhere else.
 */
export const DIRECTIVE_STATE_CLAUSE_VALUES = ["live", "off"] as const
export type DirectiveStateClauseValue = (typeof DIRECTIVE_STATE_CLAUSE_VALUES)[number]

export const DIRECTIVE_STATE_CLAUSE_LABELS: Record<DirectiveStateClauseValue, string> = {
  live: "Active",
  off: "Inactive",
}

export function stateClauseValue(value: Exclude<DirectiveStateFilter, "all">): DirectiveStateClauseValue {
  return value === "active" ? "live" : "off"
}

export function stateFilterValue(value: DirectiveStateClauseValue): Exclude<DirectiveStateFilter, "all"> {
  return value === "live" ? "active" : "inactive"
}

export const DIRECTIVE_SORT_FIELDS = ["updated", "agent", "versions", "live"] as const
export type DirectiveSortField = (typeof DIRECTIVE_SORT_FIELDS)[number]

export const DIRECTIVE_SORT_LABELS: Record<DirectiveSortField, string> = {
  updated: "last update",
  agent: "agent",
  versions: "versions",
  live: "live version",
}

export const DIRECTIVE_GROUP_FIELDS = ["state", "injection", "agent"] as const
export type DirectiveGroupField = (typeof DIRECTIVE_GROUP_FIELDS)[number]

export const DIRECTIVE_GROUP_LABELS: Record<DirectiveGroupField, string> = {
  state: "state",
  injection: "injection mode",
  agent: "agent",
}

export const INJECTION_MODE_LABELS = {
  system_first: "System, before history",
  system_append: "System, after history",
  user_prepend: "Prepend to the user turn",
} as const

export const INJECTION_MODE_SHORT: Record<string, string> = {
  system_first: "system_first",
  system_append: "system_append",
  user_prepend: "user_prepend",
}

/** Structural copy of `IxFacet`/`IxFacetValue`, so this pure module needs no SFC import. */
export type DirectiveFacetValue = { value: string; label: string; count: number; selected?: boolean }
export type DirectiveFacet = { field: string; label: string; values: DirectiveFacetValue[]; bars?: boolean }

/** Optional columns: the board shows both, so both start visible. */
export const DIRECTIVE_OPTIONAL_COLUMNS = [
  { id: "sessions", label: "Sessions, 7 d" },
  { id: "latency", label: "p95 on live version" },
] as const
export type DirectiveColumnId = (typeof DIRECTIVE_OPTIONAL_COLUMNS)[number]["id"]

export function directiveColumnVisible(columns: DirectiveColumnId[], id: DirectiveColumnId): boolean {
  return columns.includes(id)
}

export function toggleDirectiveColumn(columns: DirectiveColumnId[], id: DirectiveColumnId): DirectiveColumnId[] {
  return columns.includes(id) ? columns.filter((entry) => entry !== id) : [...columns, id]
}

/** The directive detail route, carrying the list it was opened from. */
export function directiveHref(id: string, returnTo: string): string {
  return `/directives/${encodeURIComponent(id)}?return=${encodeURIComponent(returnTo)}`
}

export type DirectiveRow = {
  id: string
  agentId: string
  agentName: string
  agentSlug: string
  isActive: boolean
  injectionMode: string
  injectionLabel: string
  /** The version the pointer names, or null when no version is published. */
  activeVersionNum: number | null
  versionCount: number
  lastVersionAt: string | null
  updatedAt: string
  updatedLabel: string
  updatedTitle: string
  lastVersionLabel: string
  /** `live` / `off`, the value the `state:` clause and the facet match. */
  state: DirectiveStateClauseValue
  /** `yes` / `no`, the value the `published:` clause and the facet match. */
  published: "yes" | "no"
}

/** The flat object the query predicate reads. */
export type DirectivePredicateRow = {
  id: string
  agent: string[]
  state: string
  published: string
  injection: string
  version: number
  versions: number
  updated: string
}

const PREDICATE_FIELDS: PredicateOptions = {
  fields: {
    state: "text",
    agent: "text",
    published: "text",
    injection: "text",
    version: "count",
    versions: "count",
  },
  textFields: ["id", "agent"],
}

export type DirectivePredicateRows = Map<string, DirectivePredicateRow>

function predicateRow(row: DirectiveRow): DirectivePredicateRow {
  return {
    id: row.id,
    agent: [row.agentName, row.agentSlug, row.agentId],
    state: row.state,
    published: row.published,
    injection: row.injectionMode,
    version: row.activeVersionNum ?? 0,
    versions: row.versionCount,
    updated: row.updatedAt,
  }
}

/**
 * Build the list rows. Every field comes from `operator.directives.read.v1`;
 * nothing is synthesised, and a missing timestamp stays "Not recorded".
 */
export function toDirectiveRows(page: PublicOperatorDirectivePage): {
  rows: DirectiveRow[]
  predicates: DirectivePredicateRows
} {
  const rows = page.data.map((directive) => {
    const row: DirectiveRow = {
      id: directive.id,
      agentId: directive.agent_id,
      agentName: directive.agent_name,
      agentSlug: directive.agent_slug,
      isActive: directive.is_active,
      injectionMode: directive.injection_mode,
      injectionLabel: INJECTION_MODE_SHORT[directive.injection_mode] ?? directive.injection_mode,
      activeVersionNum: directive.active_version_num,
      versionCount: directive.version_count,
      lastVersionAt: directive.last_version_at,
      updatedAt: directive.updated_at,
      updatedLabel: formatGovernShortDate(directive.updated_at),
      updatedTitle: formatGovernStamp(directive.updated_at),
      lastVersionLabel: directive.last_version_at
        ? formatGovernShortDate(directive.last_version_at)
        : "No version",
      state: directive.is_active ? "live" : "off",
      // Published means the pointer names a version. That is the only signal
      // the contract carries; a version count alone does not imply a pointer.
      published: directive.active_version_num !== null ? "yes" : "no",
    }
    return row
  })
  return { rows, predicates: new Map(rows.map((row) => [row.id, predicateRow(row)])) }
}

/** The verdict for the header strip and the preview, in one place. */
export function directiveStateLabel(row: Pick<DirectiveRow, "isActive" | "activeVersionNum">): string {
  if (!row.isActive) return "Inactive"
  if (row.activeVersionNum === null) return "Active, no version published"
  return `Live v${row.activeVersionNum}`
}

export function directiveStateTone(row: Pick<DirectiveRow, "isActive" | "activeVersionNum">): "ok" | "warn" | "neutral" {
  if (!row.isActive) return "neutral"
  return row.activeVersionNum === null ? "warn" : "ok"
}

/* ------------------------------------------------------------------ */
/* URL state                                                           */
/* ------------------------------------------------------------------ */

function toSearchParams(query: Record<string, unknown>): URLSearchParams {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) {
      const first = value.find((entry): entry is string => typeof entry === "string")
      if (first !== undefined) params.set(key, first)
    } else if (typeof value === "string") {
      params.set(key, value)
    }
  }
  return params
}

const KNOWN_KEYS = new Set<string>([...LIVE_KEYS, ...QUERY_KEYS])
const KNOWN_SORT = new Set<string>(DIRECTIVE_SORT_FIELDS)
const KNOWN_GROUP = new Set<string>(DIRECTIVE_GROUP_FIELDS)
const KNOWN_STATE = new Set<string>(["all", ...STATE_VALUES])
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function unknownFieldReason(params: URLSearchParams): string | null {
  for (const key of params.keys()) {
    if (!KNOWN_KEYS.has(key)) return `unknown field “${key}”`
  }
  return null
}

function stateReason(params: URLSearchParams): string | null {
  const state = params.get("state")
  if (state !== null && !KNOWN_STATE.has(state)) return `unknown state “${state}”`
  return null
}

function agentReason(params: URLSearchParams): string | null {
  const agentId = params.get("agent_id")
  if (agentId !== null && !UUID_RE.test(agentId)) return "agent_id is not a UUID"
  return null
}

function limitReason(params: URLSearchParams): string | null {
  const limit = params.get("limit")
  if (limit !== null && !/^\d+$/.test(limit)) return "limit is not a number"
  return null
}

function viewReason(params: URLSearchParams): string | null {
  const view = params.get("view")
  if (view !== null && !savedViewById(view)) return `unknown view “${view}”`
  return null
}

/** Every check, in the order the page evaluates them. */
const URL_CHECKS: ((params: URLSearchParams) => string | null)[] = [
  unknownFieldReason,
  stateReason,
  agentReason,
  limitReason,
  (params) => rangePresetReason(params, DIRECTIVE_RANGE_PRESETS),
  timestampReason,
  emptyRangeReason,
  (params) => groupingReason(params, KNOWN_GROUP),
  (params) => sortReason(params, KNOWN_SORT),
  viewReason,
]

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function unacceptableDirectiveReason(query: Record<string, unknown>): string | null {
  const params = toSearchParams(query)
  for (const check of URL_CHECKS) {
    const reason = check(params)
    if (reason !== null) return reason
  }
  return null
}

function liveOnly(params: URLSearchParams): URLSearchParams {
  const copy = new URLSearchParams()
  for (const key of LIVE_KEYS) {
    const value = params.get(key)
    if (value !== null) copy.set(key, value)
  }
  return copy
}

function queryOnly(params: URLSearchParams): URLSearchParams {
  const copy = new URLSearchParams(params)
  for (const key of LIVE_KEYS) copy.delete(key)
  return copy
}

/** Keep every request field that parses on its own; drop the rest. */
function lenientLive(params: URLSearchParams): LiveDirectiveListQuery {
  const defaults = defaultLiveDirectiveListQuery()
  const read = <T>(key: string): T | null => {
    try {
      const single = new URLSearchParams()
      const value = params.get(key)
      if (value !== null) single.set(key, value)
      const parsed = parseLiveDirectiveListQuery(single)
      return (parsed as unknown as Record<string, unknown>)[keyToProperty(key)] as T
    } catch {
      return null
    }
  }
  return {
    state: read<DirectiveStateFilter>("state") ?? defaults.state,
    agentId: read<string | null>("agent_id") ?? defaults.agentId,
    cursor: read<string | null>("cursor") ?? defaults.cursor,
    limit: read<number>("limit") ?? defaults.limit,
  }
}

function keyToProperty(key: string): keyof LiveDirectiveListQuery {
  if (key === "state") return "state"
  if (key === "agent_id") return "agentId"
  if (key === "cursor") return "cursor"
  return "limit"
}

/**
 * Parse the address bar. `strict` refuses anything this page cannot reproduce;
 * `lenient` keeps the fields that parse, so a stale link narrows the read
 * instead of silently widening it.
 */
export function parseDirectivesView(query: Record<string, unknown>, strict = false): DirectivesViewState {
  const params = toSearchParams(query)
  const reason = unacceptableDirectiveReason(query)
  if (strict && reason) throw new Error(reason)

  let live: LiveDirectiveListQuery
  try {
    live = parseLiveDirectiveListQuery(liveOnly(params))
  } catch (error) {
    if (strict) throw error
    live = lenientLive(params)
  }

  const parsed = queryStateFromSearchParams(queryOnly(params))
  const next: QueryState = {
    clauses: [...parsed.state.clauses],
    range: { ...parsed.state.range },
    sort: parsed.state.sort,
    group: parsed.state.group,
    view: parsed.state.view,
  }
  if (live.state !== "all" && !hasStateClause(next, stateClauseValue(live.state))) {
    next.clauses = [stateClause(stateClauseValue(live.state)), ...next.clauses]
  }
  return { live, query: next }
}

export function serializeDirectivesView(state: DirectivesViewState): URLSearchParams {
  const params = queryStateToSearchParams(state.query)
  for (const key of LIVE_KEYS) params.delete(key)
  for (const [key, value] of serializeLiveDirectiveListQuery(state.live).entries()) params.set(key, value)
  return params
}

export function directivesViewQueryString(state: DirectivesViewState): string {
  return serializeDirectivesView(state).toString()
}

/* ------------------------------------------------------------------ */
/* Clauses                                                             */
/* ------------------------------------------------------------------ */

export function stateClause(state: DirectiveStateClauseValue): QueryClause {
  return { type: "filter", field: "state", value: state, wildcard: false, negated: false }
}

export function hasStateClause(state: QueryState, value: string): boolean {
  return state.clauses.some(
    (clause) =>
      !clause.negated &&
      clause.type !== "text" &&
      clause.field === "state" &&
      ((clause.type === "filter" && clause.value === value) ||
        (clause.type === "any" && clause.values.includes(value))),
  )
}

function clauseField(clause: QueryClause): string {
  return clause.type === "text" ? "" : clause.field
}

/** Replace every positive clause for `field` with the value list (empty clears). */
export function setFieldValues(state: QueryState, field: string, values: string[]): QueryState {
  const kept = state.clauses.filter((clause) => clauseField(clause) !== field || clause.negated)
  return { ...state, clauses: [...kept, ...clausesForValues(field, values)], view: null }
}

export function facetSelection(state: QueryState, field: string): string[] {
  const values: string[] = []
  for (const clause of state.clauses) {
    if (clause.negated || clause.type === "text" || clause.field !== field) continue
    if (clause.type === "filter") values.push(clause.value)
    if (clause.type === "any") values.push(...clause.values)
  }
  return values
}

export function toggleFacetValue(state: QueryState, field: string, value: string, selected: boolean): QueryState {
  const current = facetSelection(state, field)
  return setFieldValues(state, field, selected ? [...current, value] : current.filter((entry) => entry !== value))
}

/** Replace the free-text clause (the live search field); keep structured clauses. */
export function setSearchText(state: QueryState, value: string): QueryState {
  const kept = state.clauses.filter((clause) => clause.type !== "text")
  const trimmed = value.trim()
  return {
    ...state,
    clauses: trimmed
      ? [...kept, { type: "text", value: trimmed, phrase: trimmed.includes(" "), negated: false }]
      : kept,
    view: null,
  }
}

/* ------------------------------------------------------------------ */
/* Saved views                                                         */
/* ------------------------------------------------------------------ */

export type DirectiveSavedView = {
  id: string
  label: string
  apply: (state: QueryState) => QueryState
  note?: string
}

export const DIRECTIVE_SAVED_VIEWS: DirectiveSavedView[] = [
  { id: "all", label: "All directives", apply: (state) => ({ ...state, clauses: [], view: "all" }) },
  {
    id: "active",
    label: "Active now",
    apply: (state) => ({ ...state, clauses: [stateClause("live")], view: "active" }),
  },
  {
    id: "inactive",
    label: "Inactive",
    apply: (state) => ({ ...state, clauses: [stateClause("off")], view: "inactive" }),
  },
  {
    id: "unpublished",
    label: "No published version",
    apply: (state) => ({
      ...state,
      clauses: [{ type: "filter", field: "published", value: "no", wildcard: false, negated: false }],
      view: "unpublished",
    }),
  },
]

export function savedViewById(id: string | null): DirectiveSavedView | null {
  if (!id) return null
  return DIRECTIVE_SAVED_VIEWS.find((view) => view.id === id) ?? null
}

/** The saved view whose state matches, or null after a manual edit. */
export function activeSavedView(state: QueryState): string | null {
  const declared = savedViewById(state.view)
  if (!declared) return null
  const applied = declared.apply({ ...state, clauses: [] })
  return sameClauses(applied.clauses, state.clauses) ? declared.id : null
}

function sameClauses(left: QueryClause[], right: QueryClause[]): boolean {
  if (left.length !== right.length) return false
  return left.every((clause, index) => JSON.stringify(clause) === JSON.stringify(right[index]))
}

/* ------------------------------------------------------------------ */
/* Filtering, sorting, grouping                                        */
/* ------------------------------------------------------------------ */

export function directivePredicateFor(state: QueryState): (row: DirectivePredicateRow) => boolean {
  return createPredicate<DirectivePredicateRow>(state, PREDICATE_FIELDS)
}

export function inDirectiveRange(updatedAt: string, state: QueryState): boolean {
  const { from, to } = state.range
  if (!from && !to) return true
  const time = Date.parse(updatedAt)
  if (!Number.isFinite(time)) return false
  if (from && time < Date.parse(from)) return false
  if (to && time > Date.parse(to)) return false
  return true
}

export function filterDirectiveRows(
  rows: DirectiveRow[],
  predicates: DirectivePredicateRows,
  state: QueryState,
): DirectiveRow[] {
  const predicate = directivePredicateFor(state)
  return rows.filter((row) => {
    const predicateRow = predicates.get(row.id)
    if (!predicateRow) return false
    return predicate(predicateRow) && inDirectiveRange(row.updatedAt, state)
  })
}

export function sortDirectiveRows(rows: DirectiveRow[], sort: QuerySort | null): DirectiveRow[] {
  const field = (sort?.field ?? "updated") as DirectiveSortField
  const factor = (sort?.direction ?? "desc") === "asc" ? 1 : -1
  const value = (row: DirectiveRow): number | string => {
    switch (field) {
      case "agent":
        return row.agentName || row.agentSlug || row.agentId
      case "versions":
        return row.versionCount
      case "live":
        return row.activeVersionNum ?? 0
      default:
        return Date.parse(row.updatedAt) || 0
    }
  }
  return [...rows].sort((left, right) => {
    const a = value(left)
    const b = value(right)
    return typeof a === "number" && typeof b === "number"
      ? (a - b) * factor
      : String(a).localeCompare(String(b)) * factor
  })
}

export type DirectiveGroup = { key: string; label: string; rows: DirectiveRow[] }

export function groupDirectiveRows(rows: DirectiveRow[], group: string | null | undefined): DirectiveGroup[] {
  if (group === "state") {
    return DIRECTIVE_STATE_CLAUSE_VALUES.map((value) => ({
      key: value,
      label: DIRECTIVE_STATE_CLAUSE_LABELS[value],
      rows: rows.filter((row) => row.state === value),
    })).filter((entry) => entry.rows.length > 0)
  }
  if (group === "injection") {
    const groups = new Map<string, DirectiveGroup>()
    for (const row of rows) {
      const existing = groups.get(row.injectionMode)
      if (existing) existing.rows.push(row)
      else {
        groups.set(row.injectionMode, {
          key: row.injectionMode,
          label: INJECTION_MODE_LABELS[row.injectionMode as keyof typeof INJECTION_MODE_LABELS] ?? row.injectionMode,
          rows: [row],
        })
      }
    }
    return [...groups.values()].sort((left, right) => right.rows.length - left.rows.length)
  }
  if (group === "agent") {
    const groups = new Map<string, DirectiveGroup>()
    for (const row of rows) {
      const existing = groups.get(row.agentId)
      if (existing) existing.rows.push(row)
      else groups.set(row.agentId, { key: row.agentId, label: row.agentName || row.agentSlug, rows: [row] })
    }
    return [...groups.values()].sort((left, right) => right.rows.length - left.rows.length)
  }
  return [{ key: "all", label: "All directives", rows }]
}

/* ------------------------------------------------------------------ */
/* Facets                                                              */
/* ------------------------------------------------------------------ */

function rowsForFacet(
  rows: DirectiveRow[],
  predicates: DirectivePredicateRows,
  state: QueryState,
  ignoredFields: string[],
): DirectiveRow[] {
  const without: QueryState = {
    ...state,
    clauses: state.clauses.filter((clause) => !ignoredFields.includes(clauseField(clause))),
  }
  return filterDirectiveRows(rows, predicates, without)
}

/**
 * The three facets the served metadata can fill: agent, injection mode and
 * whether the pointer names a version. Each count is computed with that field's
 * own clause removed, so a click never lands on zero.
 */
export function buildDirectiveFacets(
  rows: DirectiveRow[],
  predicates: DirectivePredicateRows,
  state: QueryState,
): DirectiveFacet[] {
  const agentRows = rowsForFacet(rows, predicates, state, ["agent"])
  const selectedAgents = facetSelection(state, "agent")
  const agentCounts = new Map<string, { label: string; count: number }>()
  for (const row of agentRows) {
    // The slug is the stable, URL-safe value; the name is the label. A link then
    // reproduces the same selection the facet shows.
    const value = row.agentSlug || row.agentName
    const entry = agentCounts.get(value) ?? { label: row.agentName || row.agentSlug, count: 0 }
    entry.count += 1
    agentCounts.set(value, entry)
  }
  for (const value of selectedAgents) if (!agentCounts.has(value)) agentCounts.set(value, { label: value, count: 0 })
  const agentValues = [...agentCounts.entries()]
    .sort((left, right) => right[1].count - left[1].count)
    .slice(0, 8)
    .map(([value, entry]) => ({ value, label: entry.label, count: entry.count, selected: selectedAgents.includes(value) }))

  const injectionRows = rowsForFacet(rows, predicates, state, ["injection"])
  const selectedInjection = facetSelection(state, "injection")
  const injectionValues = Object.entries(INJECTION_MODE_LABELS)
    .map(([value, label]) => ({
      value,
      label,
      count: injectionRows.filter((row) => row.injectionMode === value).length,
      selected: selectedInjection.includes(value),
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  const publishedRows = rowsForFacet(rows, predicates, state, ["published"])
  const selectedPublished = facetSelection(state, "published")
  const publishedValues = [
    { value: "yes", label: "Published" },
    { value: "no", label: "No published version" },
  ].map((entry) => ({
    ...entry,
    count: publishedRows.filter((row) => row.published === entry.value).length,
    selected: selectedPublished.includes(entry.value),
  }))

  const stateRows = rowsForFacet(rows, predicates, state, ["state"])
  const selectedState = facetSelection(state, "state")
  const stateValues = DIRECTIVE_STATE_CLAUSE_VALUES.map((value) => ({
    value,
    label: DIRECTIVE_STATE_CLAUSE_LABELS[value],
    count: stateRows.filter((row) => row.state === value).length,
    selected: selectedState.includes(value),
  })).filter((entry) => entry.count > 0 || entry.selected)

  return [
    { field: "state", label: "State", values: stateValues },
    { field: "agent", label: "Agent", values: agentValues },
    { field: "injection", label: "Injection mode", values: injectionValues },
    { field: "published", label: "Published version", values: publishedValues },
  ].filter((facet) => facet.values.length > 0)
}

/** How many rows would remain if this clause were removed (board 05). */
export function countWithoutClause(
  rows: DirectiveRow[],
  predicates: DirectivePredicateRows,
  state: QueryState,
  index: number,
): number {
  const without = { ...state, clauses: state.clauses.filter((_, cursor) => cursor !== index) }
  return filterDirectiveRows(rows, predicates, without).length
}

/* ------------------------------------------------------------------ */
/* Figures                                                             */
/* ------------------------------------------------------------------ */

export type DirectiveKpi = {
  label: string
  value: string
  helper: string
  /** The board draws a figure here, but the read that would fill it is not served. */
  unserved?: boolean
}

/**
 * Board 31's five figures, in the board's order and wording.
 *
 * The first three are sums over the rows this page loaded. The last two — the
 * share of sessions that resolved to the live pointer, and the sessions that
 * resolved at start — need a session-side join the list contract does not carry,
 * so they keep the board's label and helper and say `Not exposed` instead of a
 * number.
 */
export function directiveKpis(rows: DirectiveRow[], observedAt: string | null): DirectiveKpi[] {
  const versions = rows.reduce((sum, row) => sum + row.versionCount, 0)
  const reference = observedAt ? Date.parse(observedAt) : null
  const week = 7 * 24 * 60 * 60_000
  const updatedThisWeek =
    reference === null
      ? 0
      : rows.filter((row) => {
          if (!row.lastVersionAt) return false
          const time = Date.parse(row.lastVersionAt)
          return Number.isFinite(time) && reference - time <= week && reference - time >= 0
        }).length
  return [
    { label: "Directives", value: formatGovernNumber(rows.length), helper: "one per agent" },
    { label: "Versions", value: formatGovernNumber(versions), helper: "all agents" },
    { label: "Updated, 7 d", value: formatGovernNumber(updatedThisWeek), helper: "agents with a new version" },
    { label: "Sessions on live", value: "Not exposed", helper: "7 d", unserved: true },
    { label: "Unpinned sessions", value: "Not exposed", helper: "resolve to live at start", unserved: true },
  ]
}

export const DIRECTIVE_RANGE_LABELS: Record<DirectiveRangePreset, string> = {
  "24h": "Last 24 h",
  "7d": "Last 7 d",
  "30d": "Last 30 d",
}

export function directiveRangeLabel(range: { preset: string | null; from: string | null; to: string | null }): string {
  if (!range.preset && !range.from && !range.to) return "All updates"
  if (range.preset && !range.from && !range.to) {
    return DIRECTIVE_RANGE_LABELS[range.preset as DirectiveRangePreset] ?? range.preset
  }
  return "Custom range"
}

/** The window a preset means, anchored on the newest update the page loaded. */
export function presetWindow(latestUpdate: string | null, preset: DirectiveRangePreset): { from: string; to: string } | null {
  if (!latestUpdate) return null
  const end = Date.parse(latestUpdate)
  if (!Number.isFinite(end)) return null
  const spans: Record<DirectiveRangePreset, number> = {
    "24h": 24 * 60 * 60_000,
    "7d": 7 * 24 * 60 * 60_000,
    "30d": 30 * 24 * 60 * 60_000,
  }
  return { from: new Date(end - spans[preset]).toISOString(), to: new Date(end).toISOString() }
}

/* ------------------------------------------------------------------ */
/* Read failure                                                        */
/* ------------------------------------------------------------------ */

/**
 * What the directives read failed with, kept apart from the reader-facing
 * message so the page can tell a refusal (401/403) from an unavailable
 * dependency (503) without parsing prose.
 *
 * `useSurfaceData` reduces an error to its message, so the page records this
 * shape in `useState`: it is serialised with the SSR payload, so server and
 * hydrated browser classify the same failure and render the same verdict.
 */
export type DirectiveReadFailure = {
  status: number | null
  code: string | null
  requestId: string | null
  message: string | null
}

function statusOf(error: unknown): number | null {
  const candidate = error as { statusCode?: unknown; status?: unknown } | null
  if (typeof candidate?.statusCode === "number") return candidate.statusCode
  if (typeof candidate?.status === "number") return candidate.status
  return null
}

export function describeDirectiveReadFailure(error: unknown): DirectiveReadFailure {
  return {
    status: operatorAuthStatus(error) ?? statusOf(error),
    code: operatorErrorCode(error),
    requestId: operatorRequestId(error),
    message: operatorErrorMessage(error),
  }
}

/** The mono line board 05 shows: contract · status · request id. */
export function directiveFailureMeta(failure: DirectiveReadFailure | null): string {
  const contract = DIRECTIVE_LIST_CONTRACT
  if (!failure) return contract
  const parts = [contract]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
}

/** The same line for the detail read, whose contract is different. */
export function directiveDetailFailureMeta(failure: DirectiveReadFailure | null): string {
  const contract = DIRECTIVE_DETAIL_CONTRACT
  if (!failure) return contract
  const parts = [contract]
  if (failure.status !== null) parts.push(String(failure.status))
  parts.push(failure.requestId ?? "request id not returned")
  return parts.join(" · ")
}

/** 401 and 403 are one classification with two different remedies. */
export function directiveAuthStatus(failure: DirectiveReadFailure | null): 401 | 403 | null {
  return failure?.status === 401 || failure?.status === 403 ? failure.status : null
}
