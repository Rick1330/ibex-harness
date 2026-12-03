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
  type QueryState,
  type QuerySort,
} from "@/lib/query"
import { formatGovernClock, formatGovernNumber, formatGovernShortDate } from "@/lib/govern-format"
import { refreshReads, type ReadRefresher } from "@/lib/refresh-reads"
import {
  formatSessionLatency,
  shortId,
  toSessionListRows,
  type SessionListRow,
} from "@/lib/session-list"
import {
  defaultLiveSessionQuery,
  parseLiveSessionQuery,
  serializeLiveSessionQuery,
  type LiveSessionQuery,
} from "~~/shared/operator/session-query"
import type { OperatorAgent, OperatorSessionRecord, SessionStatus } from "~~/shared/operator/contracts"

/**
 * View model for the v2 Sessions index (boards 14, 03, 04, 05).
 *
 * Two layers share one URL:
 *
 * - **request layer** — `agent_id`, `status`, `cursor`, `limit`, the four fields
 *   `operator.sessions.read.v1` accepts. It is the same codec the page used
 *   before, so an existing link keeps filtering the read.
 * - **query layer** — `q`, `range`, `from`, `to`, `sort`, `group`, `view` from
 *   `app/lib/query`. Every one of those is applied to the page that was loaded,
 *   because the contract has no server-side equivalent; the panel says
 *   "Filtered locally · N loaded" rather than implying an organization total.
 *
 * The status filter exists in both layers, so it is kept in step: a link's
 * `status` parameter is mirrored as a `status:` clause (the filter is visible as
 * a token) and a clause edit rewrites the request field when the clause is
 * expressible server-side.
 */

export type SessionsViewState = {
  live: LiveSessionQuery
  query: QueryState
}

export const SESSION_RANGE_PRESETS = ["15m", "1h", "24h", "7d", "30d"] as const
export type SessionRangePreset = (typeof SESSION_RANGE_PRESETS)[number]

const LIVE_KEYS = ["agent_id", "status", "cursor", "limit"] as const
const QUERY_KEYS = ["q", "range", "from", "to", "sort", "group", "view"] as const
const SESSION_STATUSES: SessionStatus[] = ["active", "completed", "abandoned", "error"]

export const SESSION_SORT_FIELDS = [
  "last_activity",
  "turns",
  "tokens",
  "latency",
  "conversation",
  "agent",
] as const
export type SessionSortField = (typeof SESSION_SORT_FIELDS)[number]

export const SESSION_SORT_LABELS: Record<SessionSortField, string> = {
  last_activity: "last activity",
  turns: "turns",
  tokens: "tokens",
  latency: "latency",
  conversation: "conversation",
  agent: "agent",
}

export const SESSION_GROUP_FIELDS = ["agent", "status"] as const
export type SessionGroupField = (typeof SESSION_GROUP_FIELDS)[number]

/** Board 14's facet vocabulary for the outcome of a session. */
export const SESSION_STATUS_FACET_LABELS: Record<SessionStatus, string> = {
  completed: "Completed",
  active: "Active",
  error: "Errored",
  abandoned: "Abandoned",
}

export type SessionMemoryActivity = "extracted" | "recalled" | "neither"
export type SessionLatencyBucket = "under-1s" | "1s-to-10s" | "over-10s"

export const SESSION_MEMORY_LABELS: Record<SessionMemoryActivity, string> = {
  extracted: "Extracted ≥ 1",
  recalled: "Recalled ≥ 1",
  neither: "Neither",
}

export const SESSION_LATENCY_LABELS: Record<SessionLatencyBucket, string> = {
  "under-1s": "Under 1 s",
  "1s-to-10s": "1–10 s",
  "over-10s": "10 s or more",
}

/** Structural copy of `IxFacet`/`IxFacetValue`, so this pure module needs no SFC import. */
export type SessionFacetValue = { value: string; label: string; count: number; selected?: boolean }
export type SessionFacet = { field: string; label: string; values: SessionFacetValue[]; bars?: boolean }

const LATENCY_BUCKET_CLAUSES: Record<SessionLatencyBucket, QueryClause[]> = {
  "under-1s": [{ type: "compare", field: "latency", op: "<", amount: 1, unit: "s", negated: false }],
  "1s-to-10s": [
    { type: "compare", field: "latency", op: ">=", amount: 1, unit: "s", negated: false },
    { type: "compare", field: "latency", op: ">", amount: 10, unit: "s", negated: true },
  ],
  "over-10s": [{ type: "compare", field: "latency", op: ">", amount: 10, unit: "s", negated: false }],
}

/** The proposed conversation for one session. `null` means none was proposed. */
export type SessionRowContent = {
  sessionId: string
  title: string
  snippet: string | null
  tools: string[]
  /** Retrieval references across the captured turns (the board's `↓`). */
  recalledCount: number
  /** Each retrieval reference, for the preview's memory-activity rows. */
  recalls: { turnIndex: number; memoryId: string; rank: number; injected: boolean }[]
  /** Each tool call, for the preview's tool row. */
  calls: { turnIndex: number; name: string; status: "ok" | "error" }[]
  firstUserMessage: { content: string; at: string; redacted: boolean } | null
  lastAssistantMessage: { content: string; at: string; redacted: boolean } | null
  contentMode: "full_content" | "metadata_only"
  audited: boolean
}

export type SessionRow = SessionListRow & {
  /** Input + output tokens, the figure the board's Tokens column shows. */
  totalTokens: number
  tokensLabelShort: string
  /** Board `When`: a clock for the newest day, a short date for older rows. */
  whenLabel: string
  whenTitle: string
  content: SessionRowContent | null
  /** The capture policy that applies to this row's agent. */
  contentMode: "full_content" | "metadata_only"
  agentSecondary: string
}

/** The flat object the query predicate reads. Declared fields are below. */
export type SessionPredicateRow = {
  id: string
  external_id: string | null
  status: SessionStatus
  agent: string[]
  model: string
  provider: string
  tool: string[]
  title: string
  snippet: string
  turns: number
  tokens: number
  latency: number
  recalled: number
  content: boolean
  memory_recalled: boolean
  memory_extracted: boolean
  error: boolean
  when: string
}

const PREDICATE_FIELDS: PredicateOptions = {
  fields: {
    status: "text",
    agent: "text",
    tool: "text",
    model: "text",
    provider: "text",
    turns: "count",
    tokens: "count",
    latency: "duration",
    recalled: "count",
  },
  textFields: ["title", "snippet", "external_id", "id", "agent"],
}

export type SessionPredicateRows = Map<string, SessionPredicateRow>

function predicateRow(row: SessionRow): SessionPredicateRow {
  return {
    id: row.id,
    external_id: row.externalId,
    status: row.status,
    agent: [row.agentName, row.agentSlug, row.agentId].filter(
      (value): value is string => typeof value === "string" && value.length > 0,
    ),
    model: row.model,
    provider: row.provider,
    tool: row.content?.tools ?? [],
    title: row.content?.title ?? "",
    snippet: row.content?.snippet ?? "",
    turns: Number(row.turnsLabel.replaceAll(",", "")) || 0,
    tokens: row.totalTokens,
    latency: row.latencyMs,
    recalled: row.content?.recalledCount ?? 0,
    content: row.content !== null,
    memory_recalled: (row.content?.recalledCount ?? 0) > 0,
    // Extraction is not in the proposed conversation contract, so no row claims it.
    memory_extracted: false,
    error: row.status === "error",
    when: row.activityAt,
  }
}

export function buildSessionRows(
  sessions: OperatorSessionRecord[],
  agents: OperatorAgent[],
  contentBySession: Map<string, SessionRowContent>,
  orgDefaultMode: "full_content" | "metadata_only",
  agentOverrides: Record<string, "full_content" | "metadata_only">,
  agentReadFailed = false,
): { rows: SessionRow[]; predicates: SessionPredicateRows } {
  const base = toSessionListRows(sessions, agents)
  const times = base.map((row) => Date.parse(row.activityAt)).filter((value) => Number.isFinite(value)) as number[]
  const newest = times.length > 0 ? Math.max(...times) : null
  const predicates: SessionPredicateRows = new Map()

  const rows = base.map((row) => {
    const content = contentBySession.get(row.id) ?? null
    const totalTokens = inputPlusOutput(row.tokensLabel)
    const when = whenLabels(row.activityAt, newest)
    const view: SessionRow = {
      ...row,
      totalTokens,
      tokensLabelShort: compactCount(totalTokens),
      ...when,
      content,
      contentMode: content?.contentMode ?? agentOverrides[row.agentId] ?? orgDefaultMode,
      agentSecondary: secondaryAgentLabel(row, agentReadFailed),
    }
    predicates.set(row.id, predicateRow(view))
    return view
  })

  return { rows, predicates }
}

function inputPlusOutput(tokensLabel: string): number {
  const [input, output] = tokensLabel.split(" / ")
  const total = Number(String(input).replaceAll(",", "")) + Number(String(output).replaceAll(",", ""))
  return Number.isFinite(total) ? total : 0
}

function secondaryAgentLabel(row: SessionListRow, readFailed: boolean): string {
  if (row.agentSlug) return row.agentSlug
  return readFailed ? "Agent read unavailable" : "Name not in this agent page"
}

/** `49,400` → `49.4k`, matching the board's compact column. */
export function compactCount(value: number): string {
  if (!Number.isFinite(value)) return "—"
  if (Math.abs(value) < 1_000) return formatGovernNumber(Math.round(value))
  if (Math.abs(value) < 1_000_000) {
    const thousands = value / 1_000
    return `${thousands >= 100 ? Math.round(thousands) : Number(thousands.toFixed(1))}k`
  }
  const millions = value / 1_000_000
  return `${millions >= 100 ? Math.round(millions) : Number(millions.toFixed(1))}m`
}

/**
 * The board prints a clock for the current day and a short date for older rows.
 * The reference is the newest activity on the page, not the wall clock, so the
 * server and the browser render the same string and a page of historical rows
 * does not read "all today".
 */
function whenLabels(at: string, newest: number | null): { whenLabel: string; whenTitle: string } {
  const time = Date.parse(at)
  if (!Number.isFinite(time)) return { whenLabel: "—", whenTitle: "No timestamp recorded" }
  const reference = newest ?? time
  const sameDay = new Date(time).toISOString().slice(0, 10) === new Date(reference).toISOString().slice(0, 10)
  return sameDay
    ? { whenLabel: formatGovernClock(at).replace(" UTC", ""), whenTitle: at }
    : { whenLabel: formatGovernShortDate(at), whenTitle: at }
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
const KNOWN_SORT = new Set<string>(SESSION_SORT_FIELDS)
const KNOWN_GROUP = new Set<string>(SESSION_GROUP_FIELDS)

function unknownFieldReason(params: URLSearchParams): string | null {
  for (const key of params.keys()) {
    if (!KNOWN_KEYS.has(key)) return `unknown field “${key}”`
  }
  return null
}

function statusReason(params: URLSearchParams): string | null {
  const status = params.get("status")
  if (status !== null && !(SESSION_STATUSES as string[]).includes(status)) return `unknown status “${status}”`
  return null
}

function limitReason(params: URLSearchParams): string | null {
  const limit = params.get("limit")
  if (limit !== null && !/^\d+$/.test(limit)) return "limit is not a number"
  return null
}

function agentReason(params: URLSearchParams): string | null {
  const agentId = params.get("agent_id")
  if (agentId !== null && !/^[0-9a-f-]{36}$/i.test(agentId)) return "agent_id is not a UUID"
  return null
}

/** Every check, in the order the page evaluates them. */
const URL_CHECKS: ((params: URLSearchParams) => string | null)[] = [
  unknownFieldReason,
  (params) => rangePresetReason(params, SESSION_RANGE_PRESETS),
  timestampReason,
  emptyRangeReason,
  (params) => groupingReason(params, KNOWN_GROUP),
  (params) => sortReason(params, KNOWN_SORT),
  statusReason,
  limitReason,
  agentReason,
]

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function unacceptableReason(query: Record<string, unknown>): string | null {
  const params = toSearchParams(query)
  for (const check of URL_CHECKS) {
    const reason = check(params)
    if (reason !== null) return reason
  }
  return null
}

export function isAcceptableSessionsUrl(query: Record<string, unknown>): boolean {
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
export function parseSessionsView(query: Record<string, unknown>, strict = false): SessionsViewState {
  const params = toSearchParams(query)
  const reason = unacceptableReason(query)
  if (strict && reason) throw new Error(reason)

  let live: LiveSessionQuery
  try {
    live = parseLiveSessionQuery(liveOnly(params))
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
  if (live.status !== null && !hasStatusClause(next, live.status)) {
    next.clauses = [statusClause(live.status), ...next.clauses]
  }
  return { live, query: next }
}

/** Keep every request field that parses on its own; drop the rest. */
function lenientLive(params: URLSearchParams): LiveSessionQuery {
  const defaults = defaultLiveSessionQuery()
  const read = <T>(key: string): T | null => {
    try {
      const single = new URLSearchParams()
      const value = params.get(key)
      if (value !== null) single.set(key, value)
      const parsed = parseLiveSessionQuery(single)
      return (parsed as unknown as Record<string, unknown>)[keyToProperty(key)] as T
    } catch {
      return null
    }
  }
  return {
    agentId: read<string | null>("agent_id") ?? defaults.agentId,
    status: read<SessionStatus | null>("status") ?? defaults.status,
    cursor: read<string | null>("cursor") ?? defaults.cursor,
    limit: read<number>("limit") ?? defaults.limit,
  }
}

function keyToProperty(key: string): keyof LiveSessionQuery {
  if (key === "agent_id") return "agentId"
  if (key === "status") return "status"
  if (key === "cursor") return "cursor"
  return "limit"
}

export function serializeSessionsView(state: SessionsViewState): URLSearchParams {
  const params = queryStateToSearchParams(state.query)
  for (const key of LIVE_KEYS) params.delete(key)
  for (const [key, value] of serializeLiveSessionQuery(state.live).entries()) params.set(key, value)
  return params
}

export function sessionsViewQueryString(state: SessionsViewState): string {
  return serializeSessionsView(state).toString()
}

/* ------------------------------------------------------------------ */
/* Clauses                                                             */
/* ------------------------------------------------------------------ */

export function statusClause(status: SessionStatus): QueryClause {
  return { type: "filter", field: "status", value: status, wildcard: false, negated: false }
}

export function hasStatusClause(state: QueryState, status: SessionStatus): boolean {
  return state.clauses.some(
    (clause) =>
      !clause.negated &&
      clause.type !== "text" &&
      clause.field === "status" &&
      ((clause.type === "filter" && clause.value === status) ||
        (clause.type === "any" && clause.values.includes(status))),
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

/* ------------------------------------------------------------------ */
/* Request layer transitions                                           */
/* ------------------------------------------------------------------ */

const SESSION_STATUS_VALUES = new Set<string>(SESSION_STATUSES)

/** The one status the request layer can express, or null when it cannot. */
export function requestStatusOf(state: QueryState): SessionStatus | null {
  const statuses = facetSelection(state, "status").filter((value) => SESSION_STATUS_VALUES.has(value))
  return statuses.length === 1 ? (statuses[0] as SessionStatus) : null
}

/**
 * The live request a query edit implies.
 *
 * The status facet exists in both layers: `status=` is what the API reads, and
 * the `status:` clause is what the token bar renders. A cursor names a position
 * in the result of *one* request, so an edit that changes the request's status
 * has to drop it — paginating to a page of errors and then selecting `active`
 * would otherwise skip every active session newer than the error cursor. A
 * page-local edit (`q`, sort, group) reads the same request and keeps it.
 */
export function liveAfterQuery(
  previous: LiveSessionQuery,
  next: QueryState,
  options: { resetCursor?: boolean } = {},
): LiveSessionQuery {
  const status = requestStatusOf(next)
  const cursor = options.resetCursor === true || status !== previous.status ? null : previous.cursor
  return { ...previous, status, cursor }
}

/**
 * The state after removing the status filter in both layers.
 *
 * Removing the request field alone leaves the mirrored `status:` clause behind,
 * so `/sessions?status=error` → "Remove the linked outcome filter" cleared the
 * read and the page still hid every row the clause excluded. Both are one
 * filter, so both are removed in one update.
 */
export function clearStatusFilter(
  live: LiveSessionQuery,
  query: QueryState,
): { live: LiveSessionQuery; query: QueryState } {
  return {
    live: { ...live, status: null, cursor: null },
    query: setFieldValues(query, "status", []),
  }
}

/** The memory-activity facets and the clause list each one selects. */
const MEMORY_ACTIVITY_CLAUSES: Record<SessionMemoryActivity, QueryClause[]> = {
  extracted: [{ type: "has", field: "memory_extracted", negated: false }],
  recalled: [{ type: "has", field: "memory_recalled", negated: false }],
  neither: [
    { type: "has", field: "memory_extracted", negated: true },
    { type: "has", field: "memory_recalled", negated: true },
  ],
}

function isMemoryActivityClause(clause: QueryClause): boolean {
  return clause.type === "has" && (clause.field === "memory_extracted" || clause.field === "memory_recalled")
}

export function toggleMemoryActivity(state: QueryState, value: SessionMemoryActivity): QueryState {
  const alreadySelected = memoryActivityOf(state) === value
  const kept = state.clauses.filter((clause) => !isMemoryActivityClause(clause))
  if (alreadySelected) return { ...state, clauses: kept, view: null }
  return { ...state, clauses: [...kept, ...MEMORY_ACTIVITY_CLAUSES[value]], view: null }
}

export function memoryActivityOf(state: QueryState): SessionMemoryActivity | null {
  const has = (field: string, negated: boolean): boolean =>
    state.clauses.some((clause) => clause.type === "has" && clause.field === field && clause.negated === negated)
  if (has("memory_extracted", true) && has("memory_recalled", true)) return "neither"
  if (has("memory_extracted", false)) return "extracted"
  if (has("memory_recalled", false)) return "recalled"
  return null
}

export function toggleLatencyBucket(state: QueryState, bucket: SessionLatencyBucket): QueryState {
  const alreadySelected = latencyBucketOf(state) === bucket
  const kept = state.clauses.filter((clause) => clauseField(clause) !== "latency")
  if (alreadySelected) return { ...state, clauses: kept, view: null }
  return { ...state, clauses: [...kept, ...LATENCY_BUCKET_CLAUSES[bucket]], view: null }
}

/** The clause's serialised form, so a bucket is recognised exactly. */
function latencyClauseText(clause: QueryClause): string {
  if (clause.type !== "compare") return ""
  const sign = clause.negated ? "-" : ""
  return `${sign}${clause.op}${clause.amount}${clause.unit ?? ""}`
}

export function latencyBucketOf(state: QueryState): SessionLatencyBucket | null {
  const latency = state.clauses.filter((clause) => clauseField(clause) === "latency")
  if (latency.length === 0) return null
  const text = latency.map(latencyClauseText).join(" ")
  if (text === "<1s") return "under-1s"
  if (text === ">=1s ->10s") return "1s-to-10s"
  if (text === ">10s") return "over-10s"
  return null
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

export type SessionSavedView = {
  id: string
  label: string
  apply: (state: QueryState) => QueryState
  note?: string
}

export const SESSION_SAVED_VIEWS: SessionSavedView[] = [
  { id: "all", label: "All sessions", apply: (state) => ({ ...state, clauses: [], view: "all" }) },
  {
    id: "errored",
    label: "Errored",
    apply: (state) => ({ ...state, clauses: [statusClause("error")], view: "errored" }),
  },
  {
    id: "slow",
    label: "Slow (> 10 s)",
    apply: (state) => ({
      ...state,
      clauses: [{ type: "compare", field: "latency", op: ">", amount: 10, unit: "s", negated: false }],
      view: "slow",
    }),
  },
  {
    id: "memory_extracted",
    label: "Memory extracted",
    apply: (state) => ({
      ...state,
      clauses: [{ type: "has", field: "memory_extracted", negated: false }],
      view: "memory_extracted",
    }),
  },
  {
    id: "no_memory_recalled",
    label: "No memory recalled",
    apply: (state) => ({
      ...state,
      clauses: [{ type: "has", field: "memory_recalled", negated: true }],
      view: "no_memory_recalled",
    }),
  },
  {
    id: "mine",
    label: "Mine",
    // There is no operator identity in the contract, so the view sets `user:me`
    // (a field the predicate does not declare, which matches nothing) and the
    // page states why rather than guessing who "me" is.
    apply: (state) => ({
      ...state,
      clauses: [{ type: "filter", field: "user", value: "me", wildcard: false, negated: false }],
      view: "mine",
    }),
    note: "Mine needs an operator identity, which operator.sessions.read.v1 does not carry. The view sets user:me and matches nothing until a contract supplies it.",
  },
]

export function savedViewById(id: string | null): SessionSavedView | null {
  if (!id) return null
  return SESSION_SAVED_VIEWS.find((view) => view.id === id) ?? null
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

export function predicateFor(state: QueryState): (row: SessionPredicateRow) => boolean {
  return createPredicate<SessionPredicateRow>(state, PREDICATE_FIELDS)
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

export function filterSessionRowsByQuery(
  rows: SessionRow[],
  predicates: SessionPredicateRows,
  state: QueryState,
): SessionRow[] {
  const predicate = predicateFor(state)
  return rows.filter((row) => {
    const predicateRow = predicates.get(row.id)
    if (!predicateRow) return false
    return predicate(predicateRow) && inRange(row.activityAt, state)
  })
}

export function sortSessionRows(rows: SessionRow[], sort: QuerySort | null): SessionRow[] {
  const field = (sort?.field ?? "last_activity") as SessionSortField
  const factor = (sort?.direction ?? "desc") === "asc" ? 1 : -1
  const value = (row: SessionRow): number | string => {
    switch (field) {
      case "turns":
        return Number(row.turnsLabel.replaceAll(",", "")) || 0
      case "tokens":
        return row.totalTokens
      case "latency":
        return row.latencyMs
      case "conversation":
        return row.content?.title ?? row.externalId ?? row.id
      case "agent":
        return row.agentName ?? row.agentSlug ?? row.agentId
      default:
        return Date.parse(row.activityAt) || 0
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

export type SessionGroup = { key: string; label: string; rows: SessionRow[] }

export function groupSessionRows(rows: SessionRow[], group: string | null | undefined): SessionGroup[] {
  if (group === "status") {
    return SESSION_STATUSES.map((status) => ({
      key: status,
      label: SESSION_STATUS_FACET_LABELS[status],
      rows: rows.filter((row) => row.status === status),
    })).filter((entry) => entry.rows.length > 0)
  }
  if (group === "agent") {
    const groups = new Map<string, SessionGroup>()
    for (const row of rows) {
      const label = row.agentName ?? row.agentSlug ?? shortId(row.agentId)
      const existing = groups.get(row.agentId)
      if (existing) existing.rows.push(row)
      else groups.set(row.agentId, { key: row.agentId, label, rows: [row] })
    }
    return [...groups.values()].sort((left, right) => right.rows.length - left.rows.length)
  }
  return [{ key: "all", label: "All sessions", rows }]
}

/* ------------------------------------------------------------------ */
/* Facets                                                              */
/* ------------------------------------------------------------------ */

function rowsForFacet(
  rows: SessionRow[],
  predicates: SessionPredicateRows,
  state: QueryState,
  ignoredFields: string[],
): SessionRow[] {
  const without = {
    ...state,
    clauses: state.clauses.filter((clause) => !ignoredFields.includes(clauseField(clause))),
  }
  return filterSessionRowsByQuery(rows, predicates, without)
}

export function buildSessionFacets(
  rows: SessionRow[],
  predicates: SessionPredicateRows,
  state: QueryState,
): SessionFacet[] {
  const statusRows = rowsForFacet(rows, predicates, state, ["status"])
  const selectedStatus = facetSelection(state, "status")
  const statusValues = SESSION_STATUSES.map((status) => ({
    value: status,
    label: SESSION_STATUS_FACET_LABELS[status],
    count: statusRows.filter((row) => row.status === status).length,
    selected: selectedStatus.includes(status),
  })).filter((entry) => entry.count > 0 || entry.selected)

  const agentRows = rowsForFacet(rows, predicates, state, ["agent"])
  const selectedAgents = facetSelection(state, "agent")
  const agentCounts = new Map<string, { label: string; count: number }>()
  for (const row of agentRows) {
    const value = row.agentName ?? row.agentSlug ?? row.agentId
    const entry = agentCounts.get(value) ?? { label: row.agentName ?? row.agentSlug ?? shortId(row.agentId), count: 0 }
    entry.count += 1
    agentCounts.set(value, entry)
  }
  for (const value of selectedAgents) if (!agentCounts.has(value)) agentCounts.set(value, { label: value, count: 0 })
  const agentValues = [...agentCounts.entries()]
    .sort((left, right) => right[1].count - left[1].count)
    .slice(0, 8)
    .map(([value, entry]) => ({ value, label: entry.label, count: entry.count, selected: selectedAgents.includes(value) }))

  const memoryRows = rowsForFacet(rows, predicates, state, ["memory_extracted", "memory_recalled"])
  const selectedMemory = memoryActivityOf(state)
  const memoryValues = (["extracted", "recalled", "neither"] as SessionMemoryActivity[]).map((value) => ({
    value,
    label: SESSION_MEMORY_LABELS[value],
    count: memoryRows.filter((row) => memoryActivityForRow(row) === value).length,
    selected: selectedMemory === value,
  }))

  const toolRows = rowsForFacet(rows, predicates, state, ["tool"])
  const selectedTools = facetSelection(state, "tool")
  const toolCounts = new Map<string, number>()
  for (const row of toolRows) {
    for (const tool of new Set(row.content?.tools ?? [])) toolCounts.set(tool, (toolCounts.get(tool) ?? 0) + 1)
  }
  for (const tool of selectedTools) if (!toolCounts.has(tool)) toolCounts.set(tool, 0)
  const toolValues = [...toolCounts.entries()]
    .sort((left, right) => right[1] - left[1])
    .slice(0, 8)
    .map(([value, count]) => ({ value, label: value, count, selected: selectedTools.includes(value) }))

  return [
    { field: "status", label: "Status", values: statusValues },
    { field: "agent", label: "Agent", values: agentValues },
    { field: "memory", label: "Memory activity", values: memoryValues },
    { field: "tool", label: "Tool called", values: toolValues },
  ].filter((facet) => facet.values.length > 0)
}

/**
 * Extracted vs recalled vs neither, from what the proposed conversation carries.
 * Extraction is not in that contract, so no row reports "extracted" yet; the
 * facet stays visible with its zero count rather than disappearing.
 */
export function memoryActivityForRow(row: SessionRow): SessionMemoryActivity {
  if ((row.content?.recalledCount ?? 0) > 0) return "recalled"
  // `extracted` is unreachable while the conversation contract carries no
  // extraction event; `neither` is the honest label for a row that recalls
  // nothing and cannot prove an extraction.
  return "neither"
}

export function latencyFacet(
  rows: SessionRow[],
  predicates: SessionPredicateRows,
  state: QueryState,
): {
  values: { value: SessionLatencyBucket; label: string; count: number; selected: boolean }[]
  rangeLabel: string
} {
  const scoped = rowsForFacet(rows, predicates, state, ["latency"])
  const observed = rows.map((row) => row.latencyMs).filter((value) => Number.isFinite(value))
  const rangeLabel =
    observed.length === 0
      ? "—"
      : `${formatSessionLatency(Math.min(...observed))} – ${formatSessionLatency(Math.max(...observed))}`
  const selected = latencyBucketOf(state)
  const buckets: SessionLatencyBucket[] = ["under-1s", "1s-to-10s", "over-10s"]
  return {
    rangeLabel,
    values: buckets.map((bucket) => ({
      value: bucket,
      label: SESSION_LATENCY_LABELS[bucket],
      count: scoped.filter((row) => bucketOf(row.latencyMs) === bucket).length,
      selected: selected === bucket,
    })),
  }
}

function bucketOf(ms: number): SessionLatencyBucket {
  if (ms < 1_000) return "under-1s"
  if (ms <= 10_000) return "1s-to-10s"
  return "over-10s"
}

/** How many rows would remain if this clause were removed (board 05). */
export function countWithoutClause(
  rows: SessionRow[],
  predicates: SessionPredicateRows,
  state: QueryState,
  index: number,
): number {
  const without = { ...state, clauses: state.clauses.filter((_, cursor) => cursor !== index) }
  return filterSessionRowsByQuery(rows, predicates, without).length
}

export type SessionListReads = {
  sessions: ReadRefresher
  agents: ReadRefresher
  series: ReadRefresher
}

/**
 * The Sessions index Re-read control: the session page, the agent-name join and
 * the sessions-over-time series. The series is required so a refresh cannot
 * leave the chart on an older window than the table it sits above.
 */
export function refreshSessionListReads(reads: SessionListReads): Promise<void> {
  return refreshReads([reads.sessions, reads.agents, reads.series])
}
