import type { AgentActivityRow } from "@/lib/agent-content"
import { formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import {
  queryStateFromSearchParams,
  queryStateToSearchParams,
  type QueryState,
} from "@/lib/query"
import { compactCount } from "@/lib/session-view"
import {
  defaultLiveAgentQuery,
  parseLiveAgentQuery,
  serializeLiveAgentUrlQuery,
  type LiveAgentQuery,
  type LiveAgentStatus,
} from "~~/shared/operator/agent-query"
import type {
  OperatorAgent,
  OperatorDirectiveSummary,
  OperatorOverview,
} from "~~/shared/operator/contracts"

/**
 * View model for the v2 Agents index (board 25) and the URL state of the five
 * agent tabs (boards 26–30).
 *
 * The list has two layers in one URL, the same split the Sessions and Memories
 * indexes use:
 *
 * - **request layer** — `search`, `status`, `tags`, `cursor`, `limit`, the five
 *   fields `operator.agents.read.v1` accepts. It is the existing codec, so a link
 *   written before the redesign keeps narrowing the read.
 * - **presentation layer** — `group` and `view`, which only reorder or label the
 *   rows that were read. They never imply a filter the API applied.
 *
 * The tabs apply the same codec to a single agent: the agent is fixed by the
 * route, and only `cursor`, `limit` and the query language travel in the address
 * bar. `return` is preserved by the pages, not by this module, because it belongs
 * to navigation rather than to the view.
 */

export const AGENT_LIST_GROUPS = ["provider", "status", "none"] as const
export type AgentListGroup = (typeof AGENT_LIST_GROUPS)[number]

export const AGENT_LIST_GROUP_LABELS: Record<AgentListGroup, string> = {
  provider: "provider",
  status: "status",
  none: "none",
}

export type AgentListState = {
  live: LiveAgentQuery
  group: AgentListGroup
  view: string | null
}

const LIVE_KEYS = ["search", "status", "tags", "cursor", "limit"] as const
const LIST_KEYS = ["group", "view"] as const
const AGENT_STATUSES: LiveAgentStatus[] = ["active", "paused", "suspended", "archived"]

export const AGENT_STATUS_LABELS: Record<LiveAgentStatus, string> = {
  active: "Active",
  paused: "Paused",
  suspended: "Suspended",
  archived: "Archived",
}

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

/** Why a hand-edited list link is not a state this page can reproduce, or null. */
export function unacceptableAgentListReason(query: Record<string, unknown>): string | null {
  const params = toSearchParams(query)
  const known = new Set<string>([...LIVE_KEYS, ...LIST_KEYS])
  for (const key of params.keys()) {
    if (!known.has(key)) return `unknown field “${key}”`
  }
  const status = params.get("status")
  if (status !== null && !(AGENT_STATUSES as string[]).includes(status)) return `unknown status “${status}”`
  const limit = params.get("limit")
  if (limit !== null && (!/^\d+$/.test(limit) || Number(limit) < 1 || Number(limit) > 100)) {
    return "limit must be an integer between 1 and 100"
  }
  const group = params.get("group")
  if (group !== null && !(AGENT_LIST_GROUPS as readonly string[]).includes(group)) {
    return `unknown grouping “${group}”`
  }
  const view = params.get("view")
  if (view !== null && !AGENT_SAVED_VIEWS.some((entry) => entry.id === view)) {
    return `unknown view “${view}”`
  }
  return null
}

export function isAcceptableAgentListUrl(query: Record<string, unknown>): boolean {
  return unacceptableAgentListReason(query) === null
}

function liveOnly(params: URLSearchParams): URLSearchParams {
  const copy = new URLSearchParams()
  for (const key of LIVE_KEYS) {
    const value = params.get(key)
    if (value !== null) copy.set(key, value)
  }
  return copy
}

/**
 * Parse the address bar. `strict` refuses anything the page cannot reproduce;
 * `lenient` keeps the request fields that parse on their own, so a stale link
 * narrows the read instead of silently widening it.
 */
export function parseAgentListState(query: Record<string, unknown>, strict = false): AgentListState {
  const params = toSearchParams(query)
  const reason = unacceptableAgentListReason(query)
  if (strict && reason) throw new Error(reason)

  let live: LiveAgentQuery
  try {
    live = parseLiveAgentQuery(liveOnly(params))
  } catch (error) {
    if (strict) throw error
    live = lenientLive(liveOnly(params))
  }

  const group = params.get("group")
  const rawView = params.get("view")
  return {
    live,
    group: group !== null && (AGENT_LIST_GROUPS as readonly string[]).includes(group) ? (group as AgentListGroup) : "provider",
    view: rawView !== null && AGENT_SAVED_VIEWS.some((entry) => entry.id === rawView) ? rawView : null,
  }
}

/** Keep every request field that parses on its own; drop the rest. */
function lenientLive(params: URLSearchParams): LiveAgentQuery {
  const defaults = defaultLiveAgentQuery()
  const single = (key: string): URLSearchParams => {
    const copy = new URLSearchParams()
    const value = params.get(key)
    if (value !== null) copy.set(key, value)
    return copy
  }
  const attempt = <T>(read: () => T, fallback: T): T => {
    try {
      return read()
    } catch {
      return fallback
    }
  }
  return {
    search: attempt(() => parseLiveAgentQuery(single("search")).search, defaults.search),
    status: attempt(() => parseLiveAgentQuery(single("status")).status, defaults.status),
    tags: defaults.tags,
    cursor: attempt(() => parseLiveAgentQuery(single("cursor")).cursor, defaults.cursor),
    limit: attempt(() => parseLiveAgentQuery(single("limit")).limit, defaults.limit),
  }
}

export function serializeAgentListState(state: AgentListState): URLSearchParams {
  // Browser form: one comma-separated `tags` parameter, so the address bar stays
  // readable. The read uses the API form (`serializeLiveAgentQuery`) elsewhere.
  const params = serializeLiveAgentUrlQuery(state.live)
  if (state.group !== "provider") params.set("group", state.group)
  if (state.view) params.set("view", state.view)
  return params
}

export function agentListViewString(state: AgentListState): string {
  return serializeAgentListState(state).toString()
}

/** The tags that occur on the loaded page, for the list's filter builder. */
export function agentTagOptions(agents: OperatorAgent[]): string[] {
  return [...new Set(agents.flatMap((agent) => agent.tags))].sort((left, right) => left.localeCompare(right))
}

/* ------------------------------------------------------------------ */
/* Rows                                                                */
/* ------------------------------------------------------------------ */

export type AgentRow = {
  id: string
  name: string
  slug: string
  initial: string
  status: LiveAgentStatus
  /** `openai`, or why it is not set. */
  provider: string
  model: string
  providerLabel: string
  totalSessions: number
  totalMemories: number
  totalTokens: number
  tokensLabel: string
  lastActiveAt: string | null
  createdAt: string
  updatedAt: string
  tags: string[]
  /** The live directive pointer for this agent, when the directives read carries one. */
  directiveVersion: number | null
  /** The proposed 24-hour figures, only for an agent the proposed contract models. */
  activity: AgentActivityRow | null
}

export const AGENT_PROVIDER_UNSET = "Not set"

export type AgentColumnId = "tokens" | "directive" | "provider" | "model"

export type AgentColumnOption = { id: AgentColumnId; label: string }

export const AGENT_OPTIONAL_COLUMNS: AgentColumnOption[] = [
  { id: "tokens", label: "Tokens" },
  { id: "directive", label: "Dir." },
  { id: "provider", label: "Provider" },
  { id: "model", label: "Model" },
]

/**
 * The served columns shown by default. All four are optional in the Columns
 * menu and default on so the live table keeps every served field and the demo's
 * column order; turning one off removes only its cell.
 */
export const DEFAULT_AGENT_COLUMNS: AgentColumnId[] = AGENT_OPTIONAL_COLUMNS.map((column) => column.id)

export function agentColumnVisible(columns: AgentColumnId[], id: AgentColumnId): boolean {
  return columns.includes(id)
}

export function toggleAgentColumn(columns: AgentColumnId[], id: AgentColumnId): AgentColumnId[] {
  if (columns.includes(id)) return columns.filter((column) => column !== id)
  return AGENT_OPTIONAL_COLUMNS.map((column) => column.id).filter(
    (column) => column === id || columns.includes(column),
  )
}

export type AgentPreviewFact = { label: string; value: string; mono: boolean }

/**
 * The served fields the preview inspector shows for one row.
 *
 * Nothing from the proposed activity contract is included: the preview is the
 * live inventory record, not telemetry. The directive pointer keeps the same
 * three-way honesty as the table cell: a failed directive read is not "none".
 */
export function agentPreviewFacts(row: AgentRow, directiveReadFailed: boolean): AgentPreviewFact[] {
  const directive = directiveReadFailed
    ? "read unavailable"
    : row.directiveVersion !== null
      ? `v${row.directiveVersion}`
      : "none"
  return [
    { label: "Provider", value: row.provider, mono: false },
    { label: "Model", value: row.model, mono: true },
    { label: "Tags", value: row.tags.length > 0 ? row.tags.join(", ") : "none", mono: false },
    { label: "Sessions", value: formatGovernNumber(row.totalSessions), mono: true },
    { label: "Memories", value: formatGovernNumber(row.totalMemories), mono: true },
    { label: "Tokens", value: formatGovernNumber(row.totalTokens), mono: true },
    {
      label: "Last active",
      value: row.lastActiveAt ? formatGovernStamp(row.lastActiveAt) : "Never",
      mono: true,
    },
    { label: "Directive", value: directive, mono: true },
  ]
}

/**
 * A UUID no agent can hold.
 *
 * The tab views mount under the shell's `v-if="read.agent"`, but a client
 * navigation can create the child before the parent's read resolves. Sending
 * `agent_id` = null in that window would turn a scoped read into an
 * organization-wide one, so the request is aimed at a value that matches nothing
 * and the view renders no rows until the agent is known.
 */
export const AGENT_EMPTY_SCOPE = "00000000-0000-4000-8000-000000000000"

export function providerLabel(provider: string | null, model: string | null): string {
  if (!provider) return AGENT_PROVIDER_UNSET
  return model ? `${provider} · ${model}` : provider
}

export function buildAgentRows(
  agents: OperatorAgent[],
  directives: OperatorDirectiveSummary[],
  activityForSlug: (slug: string) => AgentActivityRow | null,
): AgentRow[] {
  const directiveByAgent = new Map<string, OperatorDirectiveSummary>()
  for (const directive of directives) directiveByAgent.set(directive.agent_id, directive)
  return agents.map((agent) => {
    const directive = directiveByAgent.get(agent.id)
    return {
      id: agent.id,
      name: agent.name,
      slug: agent.slug,
      initial: agent.name.trim().slice(0, 1).toUpperCase() || "?",
      status: agent.status,
      provider: agent.default_provider ?? AGENT_PROVIDER_UNSET,
      model: agent.default_model ?? AGENT_PROVIDER_UNSET,
      providerLabel: providerLabel(agent.default_provider, agent.default_model),
      totalSessions: agent.total_sessions,
      totalMemories: agent.total_memories,
      totalTokens: agent.total_tokens_used,
      tokensLabel: compactCount(agent.total_tokens_used),
      lastActiveAt: agent.last_active_at,
      createdAt: agent.created_at,
      updatedAt: agent.updated_at,
      tags: agent.tags,
      directiveVersion: directive?.active_version_num ?? null,
      activity: activityForSlug(agent.slug),
    }
  })
}

export type AgentGroup = { key: string; label: string; rows: AgentRow[] }

/**
 * Group the page. The board shows a flat table with "Group by: provider" set, so
 * the grouping reorders the rows and adds a header only when the group has a name
 * a reader would want repeated; `none` keeps the API order.
 */
export function groupAgentRows(rows: AgentRow[], group: AgentListGroup): AgentGroup[] {
  if (group === "none") return [{ key: "all", label: "All agents", rows }]
  const groups = new Map<string, AgentGroup>()
  for (const row of rows) {
    const key = group === "provider" ? row.provider : row.status
    const label =
      group === "provider"
        ? row.provider
        : AGENT_STATUS_LABELS[row.status]
    const existing = groups.get(key)
    if (existing) existing.rows.push(row)
    else groups.set(key, { key, label, rows: [row] })
  }
  return [...groups.values()].sort((left, right) => left.label.localeCompare(right.label))
}

/* ------------------------------------------------------------------ */
/* List key figures and saved views                                    */
/* ------------------------------------------------------------------ */

export type AgentKpiTone = "neutral" | "ok" | "warn" | "crit"

export type AgentListKpi = {
  id: string
  label: string
  value: string
  delta?: string
  deltaTone?: AgentKpiTone
  helper?: string
  /**
   * The figure and its sparkline come from the proposed activity contract, not a
   * served read. The row renders the "Proposed contract" chip so a sample number
   * is never read as live activity.
   */
  proposed?: boolean
  /** A 24-hour sparkline from the proposed activity contract, when modelled. */
  spark?: number[]
  sparkLabel?: string
}


/**
 * The five figures above the list.
 *
 * Three are live: the organization's agent counts from the overview read, or the
 * page's own counts when that read is unavailable. Two — sessions and tokens over
 * 24 hours — have no served field, so their figures and sparklines come from the
 * proposed activity contract and carry `proposed`, which the row renders as its
 * dashed "Proposed contract" chip.
 */
export function buildAgentListKpis(options: {
  agents: OperatorAgent[]
  overview: Pick<OperatorOverview, "counts"> | null
  orgSpark: {
    sessionsLabel: string
    sessionsDelta: string
    tokensLabel: string
    tokensDelta: string
    sessionsSpark: number[]
    tokensSpark: number[]
  }
}): AgentListKpi[] {
  const { agents, overview, orgSpark } = options
  const pageActive = agents.filter((agent) => agent.status === "active").length
  const agentsValue = overview ? overview.counts.agents : agents.length
  const activeValue = overview ? overview.counts.active_agents : pageActive
  const notActiveValue = overview ? Math.max(0, overview.counts.agents - overview.counts.active_agents) : agents.length - pageActive
  return [
    {
      id: "agents",
      label: "Agents",
      value: formatGovernNumber(agentsValue),
      helper: `${formatGovernNumber(activeValue)} active`,
    },
    {
      id: "active_users",
      label: "Active users",
      value: overview ? formatGovernNumber(overview.counts.active_users) : "Not exposed",
      helper: overview ? "with a session" : "not exposed",
    },
    {
      id: "sessions",
      label: "Sessions, 24 h",
      value: orgSpark.sessionsLabel,
      delta: orgSpark.sessionsDelta,
      proposed: true,
      spark: orgSpark.sessionsSpark,
      sparkLabel: "Sessions over the proposed 24-hour window",
    },
    {
      id: "tokens",
      label: "Tokens, 24 h",
      value: orgSpark.tokensLabel,
      delta: orgSpark.tokensDelta,
      proposed: true,
      spark: orgSpark.tokensSpark,
      sparkLabel: "Tokens over the proposed 24-hour window",
    },
    {
      id: "not_active",
      label: "Not active",
      value: formatGovernNumber(notActiveValue),
      helper: "paused, suspended, archived",
    },
  ]
}

export type AgentSavedView = {
  id: string
  label: string
  apply: (state: AgentListState) => AgentListState
}

export const AGENT_SAVED_VIEWS: AgentSavedView[] = [
  {
    id: "all",
    label: "All agents",
    apply: (state) => ({
      ...state,
      live: { ...state.live, search: null, status: null, tags: [], cursor: null },
      view: "all",
    }),
  },
  {
    id: "active",
    label: "Active",
    apply: (state) => ({
      ...state,
      live: { ...state.live, search: null, status: "active", tags: [], cursor: null },
      view: "active",
    }),
  },
  {
    id: "paused",
    label: "Paused",
    apply: (state) => ({
      ...state,
      live: { ...state.live, search: null, status: "paused", tags: [], cursor: null },
      view: "paused",
    }),
  },
  {
    id: "archived",
    label: "Archived",
    apply: (state) => ({
      ...state,
      live: { ...state.live, search: null, status: "archived", tags: [], cursor: null },
      view: "archived",
    }),
  },
]

export function agentSavedViewById(id: string | null): AgentSavedView | null {
  if (!id) return null
  return AGENT_SAVED_VIEWS.find((view) => view.id === id) ?? null
}

/** The saved view whose state matches, or null after a manual edit. */
export function activeAgentSavedView(state: AgentListState): string | null {
  const declared = agentSavedViewById(state.view)
  if (!declared) return null
  if (state.live.search !== null || state.live.cursor !== null) return null
  const applied = declared.apply({ ...state, live: defaultLiveAgentQuery(), view: null })
  if (applied.live.status !== state.live.status) return null
  return applied.live.tags.join(",") === state.live.tags.join(",") ? declared.id : null
}

/* ------------------------------------------------------------------ */
/* Tab URL state                                                       */
/* ------------------------------------------------------------------ */

export const AGENT_TAB_LIMIT = 50
export const AGENT_TAB_QUERY_KEYS = ["q", "range", "from", "to", "sort", "group", "view"] as const
const TAB_LIVE_KEYS = ["cursor", "limit"] as const
const TAB_IGNORED_KEYS = ["return"] as const

export type AgentTabLive = { cursor: string | null; limit: number }
export type AgentTabState = { live: AgentTabLive; query: QueryState }

export type AgentTabVocabulary = {
  sorts: readonly string[]
  groups: readonly string[]
  /** The grouping a fresh tab uses. */
  defaultGroup: string | null
}

function parseTabLive(params: URLSearchParams, strict: boolean): AgentTabLive {
  const rawLimit = params.get("limit")
  if (rawLimit !== null) {
    if (!/^\d+$/.test(rawLimit) || Number(rawLimit) < 1 || Number(rawLimit) > 100) {
      if (strict) throw new Error("limit must be an integer between 1 and 100")
    }
  }
  const limit = rawLimit !== null && /^\d+$/.test(rawLimit) ? Math.min(100, Math.max(1, Number(rawLimit))) : AGENT_TAB_LIMIT
  const cursor = params.get("cursor")
  return { cursor: cursor !== null && !/\s/.test(cursor) ? cursor : null, limit }
}

/**
 * Parse a tab's address bar.
 *
 * The agent is not a query field here: it is the route. A `agent_id` in the URL
 * would be a second source of truth, so it is rejected rather than silently
 * ignored, and the page keeps the fixed scope it was opened with.
 */
export function parseAgentTabState(
  query: Record<string, unknown>,
  vocabulary: AgentTabVocabulary,
  strict = false,
): AgentTabState {
  const params = toSearchParams(query)
  const known = new Set<string>([...TAB_LIVE_KEYS, ...AGENT_TAB_QUERY_KEYS, ...TAB_IGNORED_KEYS])
  const reason = [...params.keys()].find((key) => !known.has(key))
  if (reason) {
    if (strict) throw new Error(`unknown field “${reason}”`)
  }
  const group = params.get("group")
  if (group !== null && group !== "none" && !vocabulary.groups.includes(group) && strict) {
    throw new Error(`unknown grouping “${group}”`)
  }
  const sort = params.get("sort")
  if (sort !== null && !vocabulary.sorts.includes(sort.replace(/^-/, "")) && strict) {
    throw new Error(`unknown sort “${sort}”`)
  }
  const limit = params.get("limit")
  if (limit !== null && strict && (!/^\d+$/.test(limit) || Number(limit) < 1 || Number(limit) > 100)) {
    throw new Error("limit must be an integer between 1 and 100")
  }

  const queryParams = new URLSearchParams()
  for (const key of AGENT_TAB_QUERY_KEYS) {
    const value = params.get(key)
    if (value !== null) queryParams.set(key, value)
  }
  const parsed = queryStateFromSearchParams(queryParams)
  const nextGroup = group !== null && vocabulary.groups.includes(group) ? group : vocabulary.defaultGroup
  return {
    live: parseTabLive(params, strict),
    query: {
      clauses: [...parsed.state.clauses],
      range: { ...parsed.state.range },
      sort: parsed.state.sort,
      group: nextGroup,
      view: parsed.state.view,
    },
  }
}

export function serializeAgentTabState(state: AgentTabState): URLSearchParams {
  const params = queryStateToSearchParams(state.query)
  for (const key of TAB_LIVE_KEYS) params.delete(key)
  params.set("limit", String(state.live.limit))
  if (state.live.cursor) params.set("cursor", state.live.cursor)
  return params
}

export function agentTabQueryString(state: AgentTabState): string {
  return serializeAgentTabState(state).toString()
}

/** The sessions tab's vocabulary: the same fields the Sessions index filters on. */
export const AGENT_SESSIONS_TAB: AgentTabVocabulary = {
  sorts: ["last_activity", "turns", "tokens", "latency", "conversation", "agent"],
  groups: ["status"],
  defaultGroup: null,
}

/** The memories tab is flat by default; grouping is opt-in. */
export const AGENT_MEMORIES_TAB: AgentTabVocabulary = {
  sorts: ["created", "last_retrieved", "confidence", "retrievals", "tokens", "memory", "category", "status"],
  groups: ["category", "status", "source"],
  defaultGroup: "none",
}

export function parseAgentSessionsTab(query: Record<string, unknown>, strict = false): AgentTabState {
  return parseAgentTabState(query, AGENT_SESSIONS_TAB, strict)
}

export function parseAgentMemoriesTab(query: Record<string, unknown>, strict = false): AgentTabState {
  return parseAgentTabState(query, AGENT_MEMORIES_TAB, strict)
}
