import {
  createPredicate,
  queryStateFromSearchParams,
  queryStateToSearchParams,
  type PredicateOptions,
  type QueryClause,
  type QueryState,
  type QuerySort,
} from "@/lib/query"
import { formatGovernShortDate } from "@/lib/govern-format"
import {
  MEMORY_CATEGORY_LABELS,
  MEMORY_CATEGORY_ORDER,
  MEMORY_CONFIDENCE_BUCKETS,
  MEMORY_CONFIDENCE_LABELS,
  MEMORY_FLAGS,
  MEMORY_FLAG_LABELS,
  MEMORY_SOURCE_LABELS,
  MEMORY_SOURCE_ORDER,
  MEMORY_STATUS_LABELS,
  MEMORY_STATUS_ORDER,
  memoryAgentSecondary,
  toMemoryListRows,
  type MemoryConfidenceBucket,
  type MemoryFlag,
  type MemoryListRow,
} from "@/lib/memory-list"
import { shortId } from "@/lib/session-list"
import {
  parseLiveMemoryQuery,
  parseLiveMemoryQueryLenient,
  serializeLiveMemoryQuery,
  type LiveMemoryQuery,
} from "~~/shared/operator/memory-query"
import type {
  MemoryCategory,
  MemoryStatus,
  OperatorAgent,
  OperatorMemory,
} from "~~/shared/operator/contracts"
import type { ProposedMemoryEvent, ProposedRetrieval } from "@/lib/v2-contracts"

/**
 * View model for the v2 Memories index (board 20, with boards 03/04/05 behaviour).
 *
 * Two layers share one URL:
 *
 * - **request layer** — `agent_id`, `session_id`, `status`, `category`, `cursor`,
 *   `limit`, the six fields `operator.memories.read.v1` accepts. It is the same
 *   codec the page used before, so an existing link keeps filtering the read.
 * - **query layer** — `q`, `range`, `from`, `to`, `sort`, `group`, `view` from
 *   `app/lib/query`. Every one of those is applied to the page that was loaded,
 *   because the contract has no server-side equivalent; the panel says
 *   "Filtered locally · N loaded" rather than implying an organization total.
 *
 * Status and category exist in both layers, so they are kept in step: a link's
 * field is mirrored as a visible clause, and a clause edit rewrites the request
 * field when the clause is expressible server-side.
 */

export type MemoriesViewState = {
  live: LiveMemoryQuery
  query: QueryState
}

export const MEMORY_RANGE_PRESETS = ["15m", "1h", "24h", "7d", "30d"] as const
export type MemoryRangePreset = (typeof MEMORY_RANGE_PRESETS)[number]

const LIVE_KEYS = ["agent_id", "session_id", "status", "category", "cursor", "limit"] as const
const QUERY_KEYS = ["q", "range", "from", "to", "sort", "group", "view"] as const

export const MEMORY_SORT_FIELDS = [
  "created",
  "last_retrieved",
  "confidence",
  "retrievals",
  "tokens",
  "memory",
  "category",
  "status",
] as const
export type MemorySortField = (typeof MEMORY_SORT_FIELDS)[number]

export const MEMORY_SORT_LABELS: Record<MemorySortField, string> = {
  created: "created",
  last_retrieved: "last retrieved",
  confidence: "confidence",
  retrievals: "retrievals",
  tokens: "content tokens",
  memory: "memory",
  category: "category",
  status: "status",
}

export const MEMORY_GROUP_FIELDS = ["category", "status", "agent", "source", "none"] as const
export type MemoryGroupField = (typeof MEMORY_GROUP_FIELDS)[number]

/** Structural copy of `IxFacet`/`IxFacetValue`, so this pure module needs no SFC import. */
export type MemoryFacetValue = { value: string; label: string; count: number; selected?: boolean }
export type MemoryFacet = { field: string; label: string; values: MemoryFacetValue[]; bars?: boolean }

/** The proposed memory contract for one row. `null` means the index has no content. */
export type MemoryRowContent = {
  memoryId: string
  text: string | null
  redactionNote: string | null
  captured: boolean
  kind: MemoryCategory
  state: MemoryStatus
  confidence: number
  createdAt: string
  updatedAt: string
  events: ProposedMemoryEvent[]
  retrievalCount: number
  retrievals: ProposedRetrieval[]
}

export type MemoryRow = MemoryListRow & {
  content: MemoryRowContent | null
  createdAtLabel: string
  lastRetrievedLabel: string
  agentSecondary: string
}

/** The flat object the query predicate reads. */
export type MemoryPredicateRow = {
  id: string
  text: string
  tags: string[]
  category: MemoryCategory
  status: MemoryStatus
  agent: string[]
  source: string
  confidence: number
  retrievals: number
  tokens: number
  created: string
  pinned: boolean
  pii: boolean
  never_retrieved: boolean
  quarantined: boolean
}

const PREDICATE_FIELDS: PredicateOptions = {
  fields: {
    category: "text",
    status: "text",
    agent: "text",
    source: "text",
    tag: "text",
    confidence: "number",
    retrievals: "count",
    tokens: "count",
  },
  textFields: ["id", "text", "tags", "agent", "category", "status", "source"],
}

export type MemoryPredicateRows = Map<string, MemoryPredicateRow>

function predicateRow(row: MemoryRow): MemoryPredicateRow {
  return {
    id: row.id,
    text: row.content?.text ?? "",
    tags: row.tags,
    category: row.category,
    status: row.status,
    agent: [row.agentName, row.agentSlug, row.agentId].filter(
      (value): value is string => typeof value === "string" && value.length > 0,
    ),
    source: row.source,
    confidence: row.confidence,
    retrievals: row.retrievalCount,
    tokens: row.contentTokens,
    created: row.createdAt,
    pinned: row.pinned,
    pii: row.piiDetected,
    never_retrieved: row.neverRetrieved,
    quarantined: row.status === "quarantined",
  }
}

export function buildMemoryRows(
  memories: OperatorMemory[],
  agents: OperatorAgent[],
  contentByMemory: Map<string, MemoryRowContent>,
  agentReadFailed = false,
): { rows: MemoryRow[]; predicates: MemoryPredicateRows } {
  const base = toMemoryListRows(memories, agents)
  const predicates: MemoryPredicateRows = new Map()
  const rows = base.map((row) => {
    const content = contentByMemory.get(row.id) ?? null
    const view: MemoryRow = {
      ...row,
      content,
      createdAtLabel: formatGovernShortDate(row.createdAt),
      lastRetrievedLabel: row.lastRetrievedAt ? formatGovernShortDate(row.lastRetrievedAt) : "—",
      agentSecondary: memoryAgentSecondary(row, agentReadFailed),
    }
    predicates.set(row.id, predicateRow(view))
    return view
  })
  return { rows, predicates }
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
const KNOWN_SORT = new Set<string>(MEMORY_SORT_FIELDS)
const KNOWN_GROUP = new Set<string>(MEMORY_GROUP_FIELDS)
const KNOWN_STATUS = new Set<string>(MEMORY_STATUS_ORDER)
const KNOWN_CATEGORY = new Set<string>(MEMORY_CATEGORY_ORDER)
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function unacceptableReason(query: Record<string, unknown>): string | null {
  const params = toSearchParams(query)
  for (const key of params.keys()) {
    if (!KNOWN_KEYS.has(key)) return `unknown field “${key}”`
  }
  const range = params.get("range")
  if (range !== null && range !== "custom" && !(MEMORY_RANGE_PRESETS as readonly string[]).includes(range)) {
    return `unknown range “${range}”`
  }
  for (const key of ["from", "to"]) {
    const value = params.get(key)
    if (value !== null && !Number.isFinite(Date.parse(value))) return `“${key}” is not a timestamp`
  }
  const from = params.get("from")
  const to = params.get("to")
  if (from !== null && to !== null && Date.parse(from) >= Date.parse(to)) return "the range is empty"
  const group = params.get("group")
  if (group !== null && !KNOWN_GROUP.has(group)) return `unknown grouping “${group}”`
  const sort = params.get("sort")
  if (sort !== null && !KNOWN_SORT.has(sort.replace(/^-/, ""))) return `unknown sort “${sort}”`
  const status = params.get("status")
  if (status !== null && !KNOWN_STATUS.has(status)) return `unknown status “${status}”`
  const category = params.get("category")
  if (category !== null && !KNOWN_CATEGORY.has(category)) return `unknown category “${category}”`
  const limit = params.get("limit")
  if (limit !== null && (!/^\d+$/.test(limit) || Number(limit) < 1 || Number(limit) > 100)) {
    return "limit must be an integer between 1 and 100"
  }
  for (const key of ["agent_id", "session_id"]) {
    const value = params.get(key)
    if (value !== null && !UUID_RE.test(value)) return `${key} is not a UUID`
  }
  return null
}

export function isAcceptableMemoriesUrl(query: Record<string, unknown>): boolean {
  return unacceptableReason(query) === null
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

/**
 * Parse the address bar. `strict` refuses anything this page cannot reproduce;
 * `lenient` keeps the fields that parse, so a stale link narrows the read
 * instead of silently widening it.
 */
export function parseMemoriesView(query: Record<string, unknown>, strict = false): MemoriesViewState {
  const params = toSearchParams(query)
  const reason = unacceptableReason(query)
  if (strict && reason) throw new Error(reason)

  let live: LiveMemoryQuery
  try {
    live = parseLiveMemoryQuery(liveOnly(params))
  } catch (error) {
    if (strict) throw error
    live = parseLiveMemoryQueryLenient(liveOnly(params))
  }

  const parsed = queryStateFromSearchParams(queryOnly(params))
  const next: QueryState = {
    clauses: [...parsed.state.clauses],
    range: { ...parsed.state.range },
    sort: parsed.state.sort,
    group: parsed.state.group,
    view: parsed.state.view,
  }
  if (live.status !== null && !hasFieldClause(next, "status", live.status)) {
    next.clauses = [memoryStatusClause(live.status), ...next.clauses]
  }
  if (live.category !== null && !hasFieldClause(next, "category", live.category)) {
    next.clauses = [memoryCategoryClause(live.category), ...next.clauses]
  }
  return { live, query: next }
}

export function serializeMemoriesView(state: MemoriesViewState): URLSearchParams {
  const params = queryStateToSearchParams(state.query)
  for (const key of LIVE_KEYS) params.delete(key)
  for (const [key, value] of serializeLiveMemoryQuery(state.live).entries()) params.set(key, value)
  return params
}

export function memoriesViewQueryString(state: MemoriesViewState): string {
  return serializeMemoriesView(state).toString()
}

/* ------------------------------------------------------------------ */
/* Clauses                                                             */
/* ------------------------------------------------------------------ */

export function memoryStatusClause(status: MemoryStatus): QueryClause {
  return { type: "filter", field: "status", value: status, wildcard: false, negated: false }
}

export function memoryCategoryClause(category: MemoryCategory): QueryClause {
  return { type: "filter", field: "category", value: category, wildcard: false, negated: false }
}

export function hasFieldClause(state: QueryState, field: string, value: string): boolean {
  return state.clauses.some(
    (clause) =>
      !clause.negated &&
      clause.type !== "text" &&
      clause.field === field &&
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
  const unique = [...new Set(values)]
  const added: QueryClause[] =
    unique.length === 0
      ? []
      : unique.length === 1
        ? [{ type: "filter", field, value: unique[0]!, wildcard: unique[0]!.includes("*"), negated: false }]
        : [{ type: "any", field, values: unique, negated: false }]
  return { ...state, clauses: [...kept, ...added], view: null }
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

function hasClause(field: string, negated: boolean): QueryClause {
  return { type: "has", field, negated }
}

export function toggleFlag(state: QueryState, flag: MemoryFlag): QueryState {
  const alreadySelected = flagOf(state, flag)
  const kept = state.clauses.filter((clause) => !(clause.type === "has" && clause.field === flag))
  return { ...state, clauses: alreadySelected ? kept : [...kept, hasClause(flag, false)], view: null }
}

export function flagOf(state: QueryState, flag: MemoryFlag): boolean {
  return state.clauses.some((clause) => clause.type === "has" && clause.field === flag && !clause.negated)
}

const CONFIDENCE_BUCKET_CLAUSES: Record<MemoryConfidenceBucket, QueryClause[]> = {
  "0.00-0.50": [{ type: "compare", field: "confidence", op: "<", amount: 0.5, unit: null, negated: false }],
  "0.50-0.80": [
    { type: "compare", field: "confidence", op: ">=", amount: 0.5, unit: null, negated: false },
    { type: "compare", field: "confidence", op: "<", amount: 0.8, unit: null, negated: false },
  ],
  "0.80-1.00": [{ type: "compare", field: "confidence", op: ">=", amount: 0.8, unit: null, negated: false }],
}

export function toggleConfidenceBucket(state: QueryState, bucket: MemoryConfidenceBucket): QueryState {
  const alreadySelected = confidenceBucketOf(state) === bucket
  const kept = state.clauses.filter((clause) => clauseField(clause) !== "confidence")
  if (alreadySelected) return { ...state, clauses: kept, view: null }
  return { ...state, clauses: [...kept, ...CONFIDENCE_BUCKET_CLAUSES[bucket]], view: null }
}

export function confidenceBucketOf(state: QueryState): MemoryConfidenceBucket | null {
  const clauses = state.clauses.filter(
    (clause) => clauseField(clause) === "confidence" && clause.type === "compare" && !clause.negated,
  )
  const text = clauses
    .map((clause) => (clause.type === "compare" ? `${clause.op}${clause.amount}` : ""))
    .join(" ")
  if (text === "<0.5") return "0.00-0.50"
  if (text === ">=0.5 <0.8") return "0.50-0.80"
  if (text === ">=0.8") return "0.80-1.00"
  return null
}

export function bucketOfConfidence(value: number): MemoryConfidenceBucket {
  if (value < 0.5) return "0.00-0.50"
  if (value < 0.8) return "0.50-0.80"
  return "0.80-1.00"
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

export function searchTextOf(state: QueryState): string {
  return state.clauses
    .filter((clause): clause is Extract<QueryClause, { type: "text" }> => clause.type === "text" && !clause.negated)
    .map((clause) => clause.value)
    .join(" ")
}

/* ------------------------------------------------------------------ */
/* Saved views                                                         */
/* ------------------------------------------------------------------ */

export type MemorySavedView = {
  id: string
  label: string
  apply: (state: QueryState) => QueryState
  note?: string
}

export const MEMORY_SAVED_VIEWS: MemorySavedView[] = [
  { id: "all", label: "All memories", apply: (state) => ({ ...state, clauses: [], view: "all" }) },
  {
    id: "never_retrieved",
    label: "Never retrieved",
    apply: (state) => ({ ...state, clauses: [hasClause("never_retrieved", false)], view: "never_retrieved" }),
  },
  {
    id: "quarantined",
    label: "Quarantined",
    apply: (state) => ({ ...state, clauses: [memoryStatusClause("quarantined")], view: "quarantined" }),
  },
  {
    id: "pii",
    label: "Contains PII",
    apply: (state) => ({ ...state, clauses: [hasClause("pii", false)], view: "pii" }),
  },
  {
    id: "pinned",
    label: "Pinned",
    apply: (state) => ({ ...state, clauses: [hasClause("pinned", false)], view: "pinned" }),
  },
  {
    id: "superseded_week",
    label: "Superseded this week",
    apply: (state) => ({ ...state, clauses: [memoryStatusClause("superseded")], view: "superseded_week" }),
    note: "The week is the last 7 days before the newest loaded record, because the read takes no time window.",
  },
  {
    id: "imported",
    label: "Created by import",
    apply: (state) => ({
      ...state,
      clauses: [{ type: "filter", field: "source", value: "imported", wildcard: false, negated: false }],
      view: "imported",
    }),
  },
]

export function savedViewById(id: string | null): MemorySavedView | null {
  if (!id) return null
  return MEMORY_SAVED_VIEWS.find((view) => view.id === id) ?? null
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

export function predicateFor(state: QueryState): (row: MemoryPredicateRow) => boolean {
  return createPredicate<MemoryPredicateRow>(state, PREDICATE_FIELDS)
}

export function inRange(at: string, state: QueryState): boolean {
  const { from, to } = state.range
  if (!from && !to) return true
  const time = Date.parse(at)
  if (!Number.isFinite(time)) return false
  if (from && time < Date.parse(from)) return false
  if (to && time > Date.parse(to)) return false
  return true
}

export function filterMemoryRowsByQuery(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
): MemoryRow[] {
  const predicate = predicateFor(state)
  return rows.filter((row) => {
    const predicateRow = predicates.get(row.id)
    if (!predicateRow) return false
    return predicate(predicateRow) && inRange(row.createdAt, state)
  })
}

export function sortMemoryRows(rows: MemoryRow[], sort: QuerySort | null): MemoryRow[] {
  const field = (sort?.field ?? "created") as MemorySortField
  const factor = (sort?.direction ?? "desc") === "asc" ? 1 : -1
  const value = (row: MemoryRow): number | string => {
    switch (field) {
      case "last_retrieved":
        return row.lastRetrievedAt ? Date.parse(row.lastRetrievedAt) || 0 : 0
      case "confidence":
        return row.confidence
      case "retrievals":
        return row.retrievalCount
      case "tokens":
        return row.contentTokens
      case "memory":
        return row.content?.text ?? row.id
      case "category":
        return MEMORY_CATEGORY_LABELS[row.category]
      case "status":
        return MEMORY_STATUS_LABELS[row.status]
      default:
        return Date.parse(row.createdAt) || 0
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

export type MemoryGroup = { key: string; label: string; rows: MemoryRow[] }

export function groupMemoryRows(rows: MemoryRow[], group: string | null | undefined): MemoryGroup[] {
  if (group === "category") {
    return MEMORY_CATEGORY_ORDER.map((category) => ({
      key: category,
      label: MEMORY_CATEGORY_LABELS[category],
      rows: rows.filter((row) => row.category === category),
    })).filter((entry) => entry.rows.length > 0)
  }
  if (group === "status") {
    return MEMORY_STATUS_ORDER.map((status) => ({
      key: status,
      label: MEMORY_STATUS_LABELS[status],
      rows: rows.filter((row) => row.status === status),
    })).filter((entry) => entry.rows.length > 0)
  }
  if (group === "source") {
    return MEMORY_SOURCE_ORDER.map((source) => ({
      key: source,
      label: MEMORY_SOURCE_LABELS[source],
      rows: rows.filter((row) => row.source === source),
    })).filter((entry) => entry.rows.length > 0)
  }
  if (group === "agent") {
    const groups = new Map<string, MemoryGroup>()
    for (const row of rows) {
      const label = row.agentName ?? row.agentSlug ?? shortId(row.agentId)
      const existing = groups.get(row.agentId)
      if (existing) existing.rows.push(row)
      else groups.set(row.agentId, { key: row.agentId, label, rows: [row] })
    }
    return [...groups.values()].sort((left, right) => right.rows.length - left.rows.length)
  }
  return [{ key: "all", label: "All memories", rows }]
}

/* ------------------------------------------------------------------ */
/* Facets                                                              */
/* ------------------------------------------------------------------ */

function rowsForFacet(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
  ignoredFields: string[],
): MemoryRow[] {
  const without = {
    ...state,
    clauses: state.clauses.filter((clause) => !ignoredFields.includes(clauseField(clause))),
  }
  return filterMemoryRowsByQuery(rows, predicates, without)
}

export function buildMemoryFacets(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
): MemoryFacet[] {
  const categoryRows = rowsForFacet(rows, predicates, state, ["category"])
  const selectedCategories = facetSelection(state, "category")
  const categoryValues = MEMORY_CATEGORY_ORDER.map((category) => ({
    value: category,
    label: MEMORY_CATEGORY_LABELS[category],
    count: categoryRows.filter((row) => row.category === category).length,
    selected: selectedCategories.includes(category),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const statusRows = rowsForFacet(rows, predicates, state, ["status"])
  const selectedStatuses = facetSelection(state, "status")
  const statusValues = MEMORY_STATUS_ORDER.map((status) => ({
    value: status,
    label: MEMORY_STATUS_LABELS[status],
    count: statusRows.filter((row) => row.status === status).length,
    selected: selectedStatuses.includes(status),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const agentRows = rowsForFacet(rows, predicates, state, ["agent"])
  const selectedAgents = facetSelection(state, "agent")
  const agentCounts = new Map<string, { label: string; count: number }>()
  for (const row of agentRows) {
    const entry = agentCounts.get(row.agentId) ?? {
      label: row.agentName ?? row.agentSlug ?? shortId(row.agentId),
      count: 0,
    }
    entry.count += 1
    agentCounts.set(row.agentId, entry)
  }
  for (const value of selectedAgents) if (!agentCounts.has(value)) agentCounts.set(value, { label: value, count: 0 })
  const agentValues = [...agentCounts.entries()]
    .sort((left, right) => right[1].count - left[1].count)
    .slice(0, 8)
    .map(([value, entry]) => ({ value, label: entry.label, count: entry.count, selected: selectedAgents.includes(value) }))

  const sourceRows = rowsForFacet(rows, predicates, state, ["source"])
  const selectedSources = facetSelection(state, "source")
  const sourceValues = MEMORY_SOURCE_ORDER.map((source) => ({
    value: source,
    label: MEMORY_SOURCE_LABELS[source],
    count: sourceRows.filter((row) => row.source === source).length,
    selected: selectedSources.includes(source),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const tagRows = rowsForFacet(rows, predicates, state, ["tag"])
  const selectedTags = facetSelection(state, "tag")
  const tagCounts = new Map<string, number>()
  for (const row of tagRows) {
    for (const tag of new Set(row.tags)) tagCounts.set(tag, (tagCounts.get(tag) ?? 0) + 1)
  }
  for (const tag of selectedTags) if (!tagCounts.has(tag)) tagCounts.set(tag, 0)
  const tagValues = [...tagCounts.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, 8)
    .map(([value, count]) => ({ value, label: value, count, selected: selectedTags.includes(value) }))

  return [
    { field: "category", label: "Category", values: categoryValues },
    { field: "status", label: "Status", values: statusValues },
    { field: "agent", label: "Agent", values: agentValues },
    { field: "source", label: "Source", values: sourceValues },
    { field: "tag", label: "Tag", values: tagValues },
  ].filter((facet) => facet.values.length > 0)
}

export function memoryFlagsFacet(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
): { field: string; label: string; values: MemoryFacetValue[] } {
  const valueFor = (row: MemoryRow, flag: MemoryFlag): boolean => {
    if (flag === "pii") return row.piiDetected
    if (flag === "pinned") return row.pinned
    return row.neverRetrieved
  }
  return {
    field: "flags",
    label: "Flags",
    values: MEMORY_FLAGS.map((flag) => {
      const scoped = rowsForFacet(rows, predicates, state, [flag])
      return {
        value: flag,
        label: MEMORY_FLAG_LABELS[flag],
        count: scoped.filter((row) => valueFor(row, flag)).length,
        selected: flagOf(state, flag),
      }
    }),
  }
}

export function confidenceFacet(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
): {
  values: { value: MemoryConfidenceBucket; label: string; count: number; selected: boolean }[]
  rangeLabel: string
} {
  const scoped = rowsForFacet(rows, predicates, state, ["confidence"])
  const observed = rows.map((row) => row.confidence).filter((value) => Number.isFinite(value))
  const rangeLabel =
    observed.length === 0
      ? "—"
      : `${Math.min(...observed).toFixed(2)} – ${Math.max(...observed).toFixed(2)}`
  const selected = confidenceBucketOf(state)
  return {
    rangeLabel,
    values: MEMORY_CONFIDENCE_BUCKETS.map((bucket) => ({
      value: bucket,
      label: MEMORY_CONFIDENCE_LABELS[bucket],
      count: scoped.filter((row) => bucketOfConfidence(row.confidence) === bucket).length,
      selected: selected === bucket,
    })),
  }
}

/** How many rows would remain if this clause were removed (board 05). */
export function countWithoutClause(
  rows: MemoryRow[],
  predicates: MemoryPredicateRows,
  state: QueryState,
  index: number,
): number {
  const without = { ...state, clauses: state.clauses.filter((_, cursor) => cursor !== index) }
  return filterMemoryRowsByQuery(rows, predicates, without).length
}
