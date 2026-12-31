import { computed } from "vue"
import type { AgentActivityRow, AgentOutcomeRow, ProposedAgentActivity } from "@/lib/agent-content"
import { AGENT_ACTIVITY_CONTRACT, AGENT_DIRECTIVE_CONTRACT } from "@/lib/agent-content"
import { describeAgentReadFailure, type AgentReadFailure } from "@/lib/agent-read"
import { formatGovernClock, formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { formatLiveRelative } from "@/lib/live-format"
import { formatSessionLatency, shortId } from "@/lib/session-list"
import { compactCount } from "@/lib/session-view"
import { safeAgentReturn } from "@/lib/return-to"
import { AGENT_EMPTY_SCOPE } from "@/lib/agent-view"
import type { ProposedContentModeState } from "@/lib/v2-contracts"
import type {
  AgentStatus,
  OperatorAgent,
  OperatorDirectiveDetail,
  OperatorDirectiveSummary,
  OperatorDirectiveVersion,
} from "~~/shared/operator/contracts"

/**
 * View model for the agent detail shell and its five tabs (boards 26–30).
 *
 * Two layers, kept apart:
 *
 * - **live** — `operator.agents.read.v1` carries this agent's identity, status,
 *   provider, model, tags and all-time counters. The tabs add the live Sessions,
 *   Memories and Directives reads, each filtered to the fixed agent.
 * - **proposed** — 24-hour series, error rate, latency percentile, directive text,
 *   capture policy and configuration have typed proposed contracts and no served
 *   route. They reach the page through the seam and are labelled wherever shown.
 *
 * The two can describe different agents: the fixture names one agent, a live read
 * returns another. Each tab states that difference rather than letting a reader
 * assume the series is this agent's telemetry.
 */

export type AgentTabId = "behavior" | "sessions" | "memories" | "directive" | "configuration"

export const AGENT_TABS: { id: AgentTabId; label: string; segment: string }[] = [
  { id: "behavior", label: "Behavior", segment: "" },
  { id: "sessions", label: "Sessions", segment: "sessions" },
  { id: "memories", label: "Memories", segment: "memories" },
  { id: "directive", label: "Directive", segment: "directive" },
  { id: "configuration", label: "Configuration", segment: "configuration" },
]

/** The tab a nested route renders, read from the path so the links and the page agree. */
export function agentTabFromPath(path: string): AgentTabId {
  const segments = path.split("/").filter(Boolean)
  const segment = segments.length > 2 ? segments[2] : ""
  return AGENT_TABS.find((tab) => tab.segment === segment)?.id ?? "behavior"
}

/**
 * The route for one tab, carrying the list this agent was opened from.
 *
 * The back link has to survive a tab change, so `return` travels with every tab
 * href and is re-encoded once, not nested inside the previous one.
 */
export function agentTabHrefs(agentId: string, returnTo: string | null): Record<AgentTabId, string> {
  const base = `/agents/${encodeURIComponent(agentId)}`
  const carries = returnTo !== null && returnTo !== "" && returnTo !== "/agents" && returnTo !== base
  const suffix = carries ? `?return=${encodeURIComponent(returnTo)}` : ""
  return {
    behavior: `${base}${suffix}`,
    sessions: `${base}/sessions${suffix}`,
    memories: `${base}/memories${suffix}`,
    directive: `${base}/directive${suffix}`,
    configuration: `${base}/configuration${suffix}`,
  }
}

/** The tab label, with the live directive pointer when the read carries one. */
export function agentTabLabel(tab: AgentTabId, directive: OperatorDirectiveSummary | null): string {
  const label = AGENT_TABS.find((entry) => entry.id === tab)?.label ?? "Behavior"
  if (tab !== "directive") return label
  if (!directive || directive.active_version_num === null) return label
  return `${label} v${directive.active_version_num}`
}

/* ------------------------------------------------------------------ */
/* Header                                                              */
/* ------------------------------------------------------------------ */

export type AgentHeaderChip = { key: string; value: string; mono: boolean; title?: string }

/**
 * The identity chips under the title.
 *
 * Every value is a field `operator.agents.read.v1` returns. Health, budget,
 * environment, owner and drift are not in the contract and are never filled.
 */
export function agentHeaderChips(agent: OperatorAgent): AgentHeaderChip[] {
  const chips: AgentHeaderChip[] = [
    { key: "slug", value: agent.slug, mono: true, title: "Slug" },
    { key: "id", value: agent.id, mono: true, title: "Agent id" },
    {
      key: "model",
      value: agent.default_provider
        ? `${agent.default_provider}${agent.default_model ? ` · ${agent.default_model}` : ""}`
        : "Provider not set",
      mono: false,
    },
  ]
  for (const tag of agent.tags) chips.push({ key: `tag:${tag}`, value: tag, mono: false, title: "Tag" })
  return chips
}

export function agentTokensLabel(agent: OperatorAgent): string {
  return `${formatGovernNumber(agent.total_tokens_used)} tokens`
}

export function agentTokensShort(agent: OperatorAgent): string {
  return compactCount(agent.total_tokens_used)
}

/* ------------------------------------------------------------------ */
/* Behavior figures                                                    */
/* ------------------------------------------------------------------ */

export type AgentKpiTone = "neutral" | "ok" | "warn" | "crit"

export type AgentKpi = {
  id: string
  label: string
  value: string
  delta?: string
  deltaTone?: AgentKpiTone
  helper: string
  spark?: number[]
  sparkLabel?: string
}

const SOURCE_LIVE = "operator.agents.read.v1"
const SOURCE_PROPOSED = `proposed ${AGENT_ACTIVITY_CONTRACT}`

/**
 * The six figures above the Behavior tab.
 *
 * Memories, tokens and last activity are live counters. Sessions, error rate and
 * p95 latency over 24 hours have no served field: they and their sparklines come
 * from the proposed activity contract, and each says so in mono under the value.
 * When the proposed contract does not model this agent, the three 24-hour figures
 * render "Not exposed" rather than a number borrowed from another agent.
 */
export function agentBehaviorKpis(options: {
  agent: OperatorAgent
  activity: AgentActivityRow | null
  nowMs: number | null
}): AgentKpi[] {
  const { agent, activity, nowMs } = options
  const helper = activity ? SOURCE_PROPOSED : `no series for this agent · ${AGENT_ACTIVITY_CONTRACT}`
  const sessionsValue = activity ? formatGovernNumber(activity.sessions_24h) : "Not exposed"
  const errorValue = activity ? `${activity.error_rate_pct.toFixed(1)}%` : "Not exposed"
  const latencyValue = activity ? formatSessionLatency(activity.p95_ms) : "Not exposed"
  return [
    {
      id: "sessions",
      label: "Sessions, 24 h",
      value: sessionsValue,
      delta: activity?.sessions_delta || undefined,
      helper,
      spark: activity?.spark.sessions,
      sparkLabel: activity ? "Sessions over the proposed 24-hour window" : undefined,
    },
    {
      id: "error_rate",
      label: "Error rate",
      value: errorValue,
      delta: activity?.error_delta || undefined,
      deltaTone: activity && activity.error_rate_pct >= 2 ? "warn" : "neutral",
      helper,
      spark: activity?.spark.errors,
      sparkLabel: activity ? "Error rate over the proposed 24-hour window" : undefined,
    },
    {
      id: "latency",
      label: "p95 latency",
      value: latencyValue,
      delta: activity?.latency_delta || undefined,
      helper,
      spark: activity?.spark.latency_ms,
      sparkLabel: activity ? "p95 latency over the proposed 24-hour window" : undefined,
    },
    {
      id: "memories",
      label: "Memories",
      value: formatGovernNumber(agent.total_memories),
      helper: SOURCE_LIVE,
    },
    {
      id: "tokens",
      label: "Tokens, all time",
      value: formatGovernNumber(agent.total_tokens_used),
      helper: SOURCE_LIVE,
    },
    {
      id: "last_active",
      label: "Last active",
      value: formatLiveRelative(agent.last_active_at, nowMs),
      delta: agent.last_active_at ? formatGovernClock(agent.last_active_at) : undefined,
      helper: SOURCE_LIVE,
    },
  ]
}

/* ------------------------------------------------------------------ */
/* Directive                                                           */
/* ------------------------------------------------------------------ */

export type DirectiveVersionState = "live" | "previous" | "retired"

export const DIRECTIVE_STATE_LABELS: Record<DirectiveVersionState, string> = {
  live: "live",
  previous: "previous",
  retired: "retired",
}

/**
 * `live` comes from the version's own `is_live` flag. `previous` is the newest
 * non-live version older than the live pointer, and everything older is
 * `retired`; both are derived from the append-only version order, not invented.
 */
export function directiveVersionState(
  version: OperatorDirectiveVersion,
  detail: Pick<OperatorDirectiveDetail, "active_version_num" | "versions">,
): DirectiveVersionState {
  if (version.is_live) return "live"
  const active = detail.active_version_num
  if (active === null) return "retired"
  const older = detail.versions
    .filter((entry) => !entry.is_live && entry.version_num < active)
    .sort((left, right) => right.version_num - left.version_num)
  return older[0]?.version_num === version.version_num ? "previous" : "retired"
}

export type AgentDirectiveVersionRow = {
  key: string
  versionLabel: string
  state: DirectiveVersionState
  publishedLabel: string
  publishedAt: string
  /** Not in `operator.directives.read.v1`: the contract carries a digest and a size, not a note. */
  changeNote: null
  sessions: number | null
  /** No per-version latency percentile is served. */
  p95: null
}

export function directiveVersionRows(detail: OperatorDirectiveDetail): AgentDirectiveVersionRow[] {
  const usage = new Map(detail.usage.map((entry) => [entry.version_num, entry.sessions]))
  return [...detail.versions]
    .sort((left, right) => right.version_num - left.version_num)
    .map((version) => ({
      key: String(version.version_num),
      versionLabel: `v${version.version_num}`,
      state: directiveVersionState(version, detail),
      publishedLabel: formatGovernStamp(version.created_at),
      publishedAt: version.created_at,
      changeNote: null,
      sessions: usage.get(version.version_num) ?? null,
      p95: null,
    }))
}

/** Per-version session counts in the detail's usage window (live). */
export function directiveUsageBars(detail: OperatorDirectiveDetail): { label: string; value: number }[] {
  return [...detail.usage]
    .sort((left, right) => right.sessions - left.sessions)
    .map((entry) => ({ label: `v${entry.version_num}`, value: entry.sessions }))
}

export const OUTCOME_CAUSALITY_NOTE =
  "correlation only; a model change coincided with the directive promotion"

/** The `.una` row under the outcome compare (board 29). */
export const OUTCOME_CAUSALITY_SOURCE = "time-series"

export type AgentOutcomeCompare = {
  versions: { from: string; to: string }
  rows: AgentOutcomeRow[]
  causality: { label: string; reason: string; source: string }
}

/**
 * The outcome compare is proposed: no served read attributes a metric to a
 * directive version. The causality row is `.una` because a correlation is not a
 * cause, and the design does not let the table imply one.
 */
export function outcomeCompare(activity: ProposedAgentActivity): AgentOutcomeCompare {
  return {
    versions: activity.outcome_versions,
    rows: activity.outcome_compare,
    causality: { label: "Causality", reason: OUTCOME_CAUSALITY_NOTE, source: OUTCOME_CAUSALITY_SOURCE },
  }
}

export const DIRECTIVE_TEXT_SOURCE = `proposed ${AGENT_DIRECTIVE_CONTRACT}`

/* ------------------------------------------------------------------ */
/* Capture policy                                                      */
/* ------------------------------------------------------------------ */

export type EffectiveCapture = {
  orgDefault: "full_content" | "metadata_only"
  effective: "full_content" | "metadata_only"
  /** The override key the proposed contract names, or null when the org default applies. */
  overrideKey: string | null
  audited: boolean
  redacted: boolean
}

/**
 * The effective capture mode for one agent.
 *
 * The proposed contract keys overrides by agent id, slug or the seeded
 * `agt_<slug>` id, so all three are checked; anything else falls back to the
 * organization default and says that it did. A live agent is never assigned an
 * override it does not have.
 */
export function effectiveCaptureMode(
  state: ProposedContentModeState | null,
  agent: Pick<OperatorAgent, "id" | "slug">,
): EffectiveCapture {
  const orgDefault = state?.org_default ?? "metadata_only"
  const overrides = state?.agent_overrides ?? {}
  const seeded = `agt_${agent.slug.replaceAll("-", "_")}`
  const overrideKey = [agent.id, agent.slug, seeded].find((key) => key in overrides) ?? null
  return {
    orgDefault,
    effective: overrideKey ? (overrides[overrideKey] ?? orgDefault) : orgDefault,
    overrideKey,
    audited: state?.reveal_audited ?? false,
    redacted: state?.pii_redacted ?? false,
  }
}

export function captureModeLabel(mode: "full_content" | "metadata_only"): string {
  return mode === "full_content" ? "full_content" : "metadata_only"
}

/* ------------------------------------------------------------------ */
/* The read                                                            */
/* ------------------------------------------------------------------ */

export type AgentDetailRead = {
  agentId: string
  agent: OperatorAgent | null
  loading: boolean
  error: unknown
  failure: AgentReadFailure | null
  notFound: boolean
  authStatus: 401 | 403 | null
  tab: AgentTabId
  returnTo: string
  shortId: string
  status: AgentStatus | null
  retry: () => Promise<void>
  /** Apply the OperatorAgent a mutation returned to the shared detail read. */
  applyAgent: (updated: OperatorAgent) => void
}

/**
 * The one agent read, shared by the shell and its tabs.
 *
 * `useOperatorAgent` keys its `useAsyncData` by the request URL, so the shell and
 * a tab that calls this composable share one read: the server issues one request
 * and the payload is written once.
 */
export function useAgentDetail(): AgentDetailRead {
  const route = useRoute()
  const agentId = computed(() => String(route.params.agentId ?? ""))
  const state = useOperatorAgent(() => agentId.value)
  const agent = computed(() => state.data.value ?? null)
  const failure = computed<AgentReadFailure | null>(() =>
    state.error.value ? describeAgentReadFailure(state.error.value) : null,
  )
  const authStatus = computed<401 | 403 | null>(() =>
    failure.value?.status === 401 || failure.value?.status === 403 ? failure.value.status : null,
  )
  return {
    get agentId(): string {
      return agentId.value
    },
    get agent(): OperatorAgent | null {
      return agent.value
    },
    get loading(): boolean {
      return !agent.value && !failure.value && (state.status.value === "pending" || state.status.value === "idle")
    },
    get error(): unknown {
      return state.error.value
    },
    get failure(): AgentReadFailure | null {
      return failure.value
    },
    get notFound(): boolean {
      return failure.value?.status === 404
    },
    get authStatus(): 401 | 403 | null {
      return authStatus.value
    },
    get tab(): AgentTabId {
      return agentTabFromPath(route.path)
    },
    get returnTo(): string {
      return safeAgentReturn(route.query.return)
    },
    get shortId(): string {
      return shortId(agentId.value)
    },
    get status(): AgentStatus | null {
      return agent.value?.status ?? null
    },
    retry: async () => {
      await state.refresh()
    },
    applyAgent: (updated: OperatorAgent) => {
      state.data.value = updated
    },
  }
}

/* ------------------------------------------------------------------ */
/* The live directive read                                             */
/* ------------------------------------------------------------------ */

/** The Directives list page size. One page is enough to find a single agent's directive. */
export const AGENT_DIRECTIVE_PAGE_QUERY = new URLSearchParams({ limit: "100", state: "all" })

export type AgentDirectiveListRead = {
  summary: OperatorDirectiveSummary | null
  loading: boolean
  failed: boolean
  /** True when the agent has no directive at all (an empty list, not a failure). */
  none: boolean
  retry: () => Promise<void>
}

/**
 * The agent's directive summary: the live list filtered by the fixed agent id.
 *
 * The list is the only way to resolve the directive id from an agent id, because
 * no read carries the reverse mapping. It is shared by the shell (tab label), the
 * Behavior tab (the Directive panel) and the Directive tab through one
 * `useAsyncData` key.
 */
export function useAgentDirectiveList(agentId: () => string): AgentDirectiveListRead {
  const params = computed(() => {
    const query = new URLSearchParams(AGENT_DIRECTIVE_PAGE_QUERY)
    // An empty id would list every directive in the tenant; the sentinel matches
    // nothing, so the read fails closed while the agent record is unresolved.
    const id = agentId()
    query.set("agent_id", id || AGENT_EMPTY_SCOPE)
    return query
  })
  const list = useOperatorDirectives(() => params.value)
  const summary = computed(() => list.data.value?.data?.find((entry) => entry.agent_id === agentId()) ?? null)
  const loading = computed(() => list.status.value === "pending" && !list.data.value && !list.error.value)
  return {
    get summary(): OperatorDirectiveSummary | null {
      return summary.value
    },
    get loading(): boolean {
      return loading.value
    },
    get failed(): boolean {
      return Boolean(list.error.value)
    },
    get none(): boolean {
      return Boolean(list.data.value) && summary.value === null && !list.error.value
    },
    retry: async () => {
      await list.refresh()
    },
  }
}

/**
 * One directive's versions and per-version usage (live).
 *
 * A separate composable so the tab can mount it **after** the summary resolves:
 * calling `useOperatorDirective` with an empty id would be a request to a
 * nonexistent directive, and a conditional composable call is not allowed.
 */
export function useAgentDirectiveDetail(directiveId: () => string) {
  const state = useOperatorDirective(directiveId, () => new URLSearchParams({ range: "7d" }))
  const loading = computed(() => state.status.value === "pending" && !state.data.value && !state.error.value)
  return {
    get detail(): OperatorDirectiveDetail | null {
      return state.data.value ?? null
    },
    get loading(): boolean {
      return loading.value
    },
    get failed(): boolean {
      return Boolean(state.error.value)
    },
    retry: async () => {
      await state.refresh()
    },
  }
}
