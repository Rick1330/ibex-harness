/**
 * Display vocabulary for the Explore surface.
 *
 * Every label here is keyed off a value that `operator.trace-list.v1` actually returns
 * (`~~/shared/operator/contracts`), so a new enum member is a type error rather than a silent
 * `humanize()` of an unknown string.
 */

import type { OperatorTrace, OperatorTraceDetail, UnavailableSection } from "~~/shared/operator/contracts"
import {
  LiveExploreQueryError,
  parseLiveExploreQuery,
  serializeLiveExploreQuery,
  type LiveExploreQuery,
} from "~~/shared/operator/explore-query"
import { QUERY_PARAMS, queryStateFromSearchParams, queryStateToSearchParams, serialiseClause, type QueryClause, type QueryState } from "@/lib/query"
import { formatDuration } from "@/lib/format"
import { formatGovernClock, formatGovernNumber, formatGovernStamp } from "@/lib/govern-format"
import { refreshReads, type ReadRefresher } from "@/lib/refresh-reads"

export type TraceStatus = OperatorTrace["status"]
export type TraceCompleteness = OperatorTrace["evidence"]["completeness"]
export type TracePublication = OperatorTrace["evidence"]["publication_state"]
export type TraceFreshness = OperatorTrace["evidence"]["freshness"]
export type TraceRetention = OperatorTrace["evidence"]["retention"]

export type { UnavailableSection }

export const EXPLORE_TRACE_LIST_CONTRACT = "operator.trace-list.v1"
export const EXPLORE_TRACE_DETAIL_CONTRACT = "operator.trace-detail.v1"
export const EXPLORE_QUERY_GRAMMAR = "operator.trace-query.v1"

export const TRACE_STATUS_LABELS: Record<TraceStatus, string> = {
  ok: "Completed",
  error: "Failed",
}

export const TRACE_STATUS_MEANING: Record<TraceStatus, string> = {
  ok: "The proxy reported no error for this run.",
  error: "The proxy or the provider reported an error for this run.",
}

export const COMPLETENESS_LABELS: Record<TraceCompleteness, string> = {
  complete: "Complete",
  partial: "Partial",
  sampled: "Sampled",
  late: "Late",
  redacted: "Redacted",
  expired: "Expired",
  deleted: "Deleted",
  simulated: "Simulated",
}

export const COMPLETENESS_MEANING: Record<TraceCompleteness, string> = {
  complete: "Every field this capture mode promises is present.",
  partial: "Some spans or fields are missing from the record.",
  sampled: "Only a sample of the run was captured; absence is expected.",
  late: "The record arrived after the collection window closed.",
  redacted: "Content was removed before storage. Metadata remains.",
  expired: "Retention has removed part or all of the record.",
  deleted: "A deletion request removed the underlying content.",
  simulated: "Produced by a simulated run, not live traffic.",
}

/** Completeness values where the record is not all there — these are what an operator scans for. */
export const ATTENTION_COMPLETENESS: TraceCompleteness[] = [
  "partial",
  "late",
  "redacted",
  "expired",
  "deleted",
]

export const PUBLICATION_LABELS: Record<TracePublication, string> = {
  published: "Published",
  partial: "Partially published",
  pending: "Pending",
  failed: "Failed",
  poison: "Poisoned",
  unavailable: "Not readable",
}

export const PUBLICATION_MEANING: Record<TracePublication, string> = {
  published: "The evidence row is fully written.",
  partial: "Some evidence rows for this run did not publish.",
  pending: "Publication has not finished yet.",
  failed: "Publication errored. The record may be missing downstream.",
  poison: "Publication produced an unusable row.",
  unavailable: "The publication state itself could not be read.",
}

/** Publication values that mean the evidence trail is broken, not merely young. */
export const BROKEN_PUBLICATION: TracePublication[] = ["failed", "poison", "unavailable"]

export const FRESHNESS_LABELS: Record<TraceFreshness, string> = {
  fresh: "Fresh",
  stale: "Stale",
  unknown: "Not reported",
}

export const FRESHNESS_MEANING: Record<TraceFreshness, string> = {
  fresh: "Read from the source inside this surface's freshness bound.",
  stale: "Older than the freshness bound for this surface.",
  unknown: "The source did not report a freshness signal.",
}

export const RETENTION_LABELS: Record<TraceRetention, string> = {
  expired: "Expired",
  deleted: "Deleted",
  unknown: "Not recorded",
}

export const RETENTION_MEANING: Record<TraceRetention, string> = {
  expired: "The retention window for this record has passed.",
  deleted: "A deletion has been applied to this record.",
  unknown: "The source did not report a retention state.",
}

export const SECTION_LABELS: Record<UnavailableSection, string> = {
  spans: "Span timings",
  candidates: "Retrieval candidates",
  score_explanation: "Score explanation",
  directives: "Directive version",
  tools: "Tool calls",
  content: "Prompt and completion",
  events: "Event stream",
  assembly: "Context assembly timings",
}

export const SECTION_MEANING: Record<UnavailableSection, string> = {
  spans: "No span rows were returned for this run, so no waterfall or per-operation timing exists.",
  candidates: "The candidate list was not returned, so ranking cannot be shown or reconstructed.",
  score_explanation: "The score schema did not include an explanation payload.",
  directives: "No directive version or content hash was attached to this run.",
  tools: "No tool-call rows were returned for this run.",
  content: "Prompt and completion text is never part of this contract. Absence here is a policy, not a gap.",
  events: "The event stream is not exposed through this contract.",
  assembly: "Context assembly stage timings were not returned for this run.",
}

export function isUnavailableSection(value: string): value is UnavailableSection {
  return Object.prototype.hasOwnProperty.call(SECTION_LABELS, value)
}

export function sectionLabel(value: string): string {
  return isUnavailableSection(value) ? SECTION_LABELS[value] : value
}

/**
 * The assembler's exclusion codes, as declared on the context wire contract
 * (`packages/proto/.../context.proto`, `MemoryUsed.exclusion`) and the evidence column default.
 * A code outside this set is shown exactly as returned rather than folded into one of these buckets.
 */
export type CandidateExclusion = "included" | "budget" | "filter" | "truncated" | "failed" | "unknown"

export const EXCLUSION_LABELS: Record<CandidateExclusion, string> = {
  included: "Packed",
  budget: "Budget",
  filter: "Filtered",
  truncated: "Truncated",
  failed: "Retrieval failed",
  unknown: "Unclassified",
}

export const EXCLUSION_MEANING: Record<CandidateExclusion, string> = {
  included: "The candidate survived packing and went into the assembled context.",
  budget: "Dropped because the remaining token budget could not hold it.",
  filter: "Dropped by a retrieval filter before packing was reached.",
  truncated: "Cut when the assembled context was truncated to fit.",
  failed: "Retrieval for this candidate errored.",
  unknown: "The assembler marked the candidate excluded without classifying why.",
}

const UNRECOGNISED_EXCLUSION = "The assembler returned this code as written; the console has no recorded meaning for it."

export function isCandidateExclusion(value: string): value is CandidateExclusion {
  return Object.prototype.hasOwnProperty.call(EXCLUSION_LABELS, value)
}

export function exclusionLabel(value: string): string {
  return isCandidateExclusion(value) ? EXCLUSION_LABELS[value] : value
}

export function exclusionMeaning(value: string): string {
  return isCandidateExclusion(value) ? EXCLUSION_MEANING[value] : UNRECOGNISED_EXCLUSION
}

/* ------------------------------------------------------------------ tones */

/** Text class for a completeness value. Semantic tokens only. */
export function completenessClass(value: TraceCompleteness): string {
  if (value === "complete") return "text-fg-1"
  if (value === "deleted" || value === "expired") return "text-crit"
  return "text-warn"
}

export function publicationClass(value: TracePublication): string {
  if (value === "published") return "text-fg-2"
  if (BROKEN_PUBLICATION.includes(value)) return "text-crit"
  return "text-warn"
}

export function freshnessClass(value: TraceFreshness): string {
  if (value === "fresh") return "text-fg-2"
  if (value === "stale") return "text-warn"
  return "text-fg-3"
}

/** `included` is the expected state; any other recorded code is something an operator scans for. */
export function exclusionClass(value: string): string {
  if (value === "included") return "text-fg-2"
  if (value === "failed") return "text-crit"
  return "text-warn"
}

/* --------------------------------------------------------------- summaries */

export type ExploreAttention = {
  errors: number
  incomplete: number
  brokenPublication: number
  sampled: number
}

export function exploreAttention(items: OperatorTrace[]): ExploreAttention {
  return items.reduce<ExploreAttention>(
    (totals, trace) => {
      if (trace.status === "error") totals.errors += 1
      if (ATTENTION_COMPLETENESS.includes(trace.evidence.completeness)) totals.incomplete += 1
      if (BROKEN_PUBLICATION.includes(trace.evidence.publication_state)) totals.brokenPublication += 1
      if (trace.evidence.completeness === "sampled") totals.sampled += 1
      return totals
    },
    { errors: 0, incomplete: 0, brokenPublication: 0, sampled: 0 },
  )
}

/**
 * The query language the contract supports. Anything outside this list is refused by the parser
 * rather than guessed at, so it is stated here instead of being invented as a facet.
 */
export const QUERY_FIELDS = [
  { field: "status", values: "ok · error", meaning: "Whether the run reported an error." },
  { field: "completeness", values: "complete · partial · sampled · late · redacted · expired · deleted · simulated", meaning: "How much of the record survived." },
  { field: "capture_mode", values: "as recorded by the proxy", meaning: "Which capture path produced the record." },
  { field: "trace / run / session", values: "an identifier", meaning: "Shorthands for trace_id, run_id and session_id." },
  { field: "request_id · error_code", values: "exact string", meaning: "Matched, not searched." },
  { field: "started_after · started_before", values: "ISO-8601", meaning: "Bounds the server applies before paging." },
  { field: "limit", values: "1–100", meaning: "Page size. Default 50." },
]

/** Copy for the About popover on each Explore surface, kept with the vocabulary it explains. */
export const EXPLORE_LIST_NOTES: { lead: string; body: string }[] = [
  {
    lead: "This page reads metadata, never content.",
    body: "Spans, prompts, completions and retrieved memories are not part of the list contract. A run with no span rows shows as unavailable rather than as a flat timeline.",
  },
  {
    lead: "A tier says what can be re-proved, not how good the run was.",
    body: "Metadata means the evidence row exists and can be re-read. Uncertified means the run was observed in a response without an evidence record behind it.",
  },
  {
    lead: "The query language is closed.",
    body: `${QUERY_FIELDS.map((entry) => entry.field).join(", ")} are the accepted fields. An unknown field is refused before anything is fetched, so a typo never becomes a silently wider search.`,
  },
]

export const EXPLORE_RUN_NOTES: { lead: string; body: string }[] = [
  {
    lead: "A section that is not returned stays empty.",
    body: "The detail contract names the sections it could not supply. Those render as unrecorded rather than being filled with a plausible shape, so an absent waterfall is never read as a fast run.",
  },
  {
    lead: "Span timings are the run's own record.",
    body: "The waterfall places the span rows on the axis the run defines. It computes no duration the proxy did not write, and a span with no end is counted as open rather than drawn as instant.",
  },
  {
    lead: "Content is excluded by policy.",
    body: "Prompts, completions and retrieved memories are outside operator.trace-detail.v1. That is a standing rule of the contract, not a retention outcome for this run.",
  },
]

export const EXPLORE_TRACE_NOTES: { lead: string; body: string }[] = [
  {
    lead: "A trace is a grouping, not a verdict.",
    body: "Runs share a trace because the platform linked them. Whether each one succeeded is read from its own status and evidence row, never inferred from its neighbours.",
  },
  {
    lead: "The filter narrows what was returned.",
    body: "The trace query returns the runs it holds for this organization. Filtering happens over that set and is labelled as such, so a filtered count is never presented as a search result.",
  },
  {
    lead: "An empty trace is not a healthy trace.",
    body: "The identifier can resolve while no run metadata comes back. That is reported as unrecorded rather than as a run that did nothing.",
  },
]

/* ------------------------------------------------------------------ rows */

/**
 * One row of the Explore table.
 *
 * The list contract carries trace, run, status, timing and evidence. It carries
 * no model, no recall count and no tool count, so those columns are declared as
 * not exposed rather than being filled from a second source or estimated. The
 * agent name is joined from the agents page, because a trace row carries an id.
 */
export type ExploreRunRow = {
  id: string
  shortId: string
  traceId: string
  requestId: string
  agentId: string | null
  agentName: string | null
  agentSlug: string | null
  status: TraceStatus
  /** The one-word status the board prints beside the dot. */
  statusLabel: string
  errorCode: string | null
  durationMs: number | null
  durationLabel: string
  /** Bar width for the duration cell, 0–1 against the slowest row on the page. */
  durationShare: number
  completeness: TraceCompleteness
  completenessLabel: string
  completenessTone: "ok" | "warn" | "info" | "memory" | "crit" | "neutral"
  publication: TracePublication
  startedAt: string
  atLabel: string
}

export type ExplorePreviewFact = { label: string; value: string; exposed: boolean }

/**
 * The preview panel's key/value rows for one selected run.
 *
 * Duration is served by `operator.trace-list.v1`, so it renders the helper
 * format used elsewhere and an honest dash only when the row carried null.
 * Model, directive and recall stay not exposed: that contract does not carry
 * them.
 */
export function explorePreviewFacts(row: ExploreRunRow | null): ExplorePreviewFact[] {
  if (!row) return []
  return [
    {
      label: "Agent",
      value: row.agentName ?? (row.agentId ? row.agentId.slice(0, 8) : "—"),
      exposed: Boolean(row.agentName || row.agentId),
    },
    {
      label: "Duration",
      value: row.durationMs === null ? "—" : formatDuration(row.durationMs),
      exposed: row.durationMs !== null,
    },
    { label: "Model", value: "not exposed", exposed: false },
    { label: "Directive", value: "not exposed", exposed: false },
    { label: "Recalled", value: "not exposed", exposed: false },
    { label: "Started", value: formatGovernStamp(row.startedAt), exposed: true },
  ]
}

function durationTone(completeness: TraceCompleteness): ExploreRunRow["completenessTone"] {
  if (completeness === "complete") return "ok"
  if (completeness === "sampled") return "info"
  if (completeness === "redacted") return "memory"
  if (completeness === "expired" || completeness === "deleted") return "crit"
  if (completeness === "simulated") return "neutral"
  return "warn"
}

export type ExploreAgentLabel = { id: string; name: string; slug: string }

/** Fold the trace page into table rows, newest first, with the agent join applied. */
export function exploreRunRows(items: OperatorTrace[], agents: ExploreAgentLabel[]): ExploreRunRow[] {
  const byId = new Map(agents.map((agent) => [agent.id, agent]))
  const slowest = Math.max(1, ...items.map((trace) => trace.duration_ms ?? 0))
  return [...items]
    .sort((left, right) => Date.parse(right.started_at) - Date.parse(left.started_at))
    .map((trace) => {
      const agent = trace.agent_id ? byId.get(trace.agent_id) : undefined
      return {
        id: trace.run_id,
        shortId: trace.run_id.slice(0, 8),
        traceId: trace.trace_id,
        requestId: trace.request_id,
        agentId: trace.agent_id,
        agentName: agent?.name ?? null,
        agentSlug: agent?.slug ?? null,
        status: trace.status,
        statusLabel: trace.status,
        errorCode: trace.error_code,
        durationMs: trace.duration_ms,
        durationLabel: trace.duration_ms === null ? "Not recorded" : formatDuration(trace.duration_ms),
        durationShare: trace.duration_ms === null ? 0 : trace.duration_ms / slowest,
        completeness: trace.evidence.completeness,
        completenessLabel: COMPLETENESS_LABELS[trace.evidence.completeness],
        completenessTone: durationTone(trace.evidence.completeness),
        publication: trace.evidence.publication_state,
        startedAt: trace.started_at,
        atLabel: formatGovernClock(trace.started_at),
      }
    })
}

/* ---------------------------------------------------------------- facets */

export type ExploreFacetValue = { value: string; label: string; count: number }
export type ExploreFacetField = "status" | "agent" | "evidence" | "duration"
export type ExploreFacet = { field: ExploreFacetField; label: string; values: ExploreFacetValue[] }

export type ExploreDurationBucket = "under-1s" | "1s-5s" | "over-5s"

export const EXPLORE_DURATION_BUCKETS: { id: ExploreDurationBucket; label: string; matches: (ms: number | null) => boolean }[] = [
  { id: "under-1s", label: "under 1 s", matches: (ms) => ms !== null && ms < 1_000 },
  { id: "1s-5s", label: "1–5 s", matches: (ms) => ms !== null && ms >= 1_000 && ms <= 5_000 },
  { id: "over-5s", label: "over 5 s", matches: (ms) => ms !== null && ms > 5_000 },
]

/**
 * Facet counts over the rows on the page.
 *
 * A facet is built from what was read, and the panel says "filtered locally" so a
 * count is never mistaken for an organization total. Fields the contract does not
 * carry (model, directive) are declared as not exposed instead of being offered
 * with a count of zero.
 */
export function exploreFacets(rows: ExploreRunRow[]): ExploreFacet[] {
  const count = (predicate: (row: ExploreRunRow) => boolean): number => rows.filter(predicate).length
  const agents = new Map<string, { label: string; count: number }>()
  for (const row of rows) {
    const key = row.agentSlug ?? row.agentId
    if (!key) continue
    const label = row.agentName ?? `${key.slice(0, 8)} · not in this agent page`
    agents.set(key, { label, count: (agents.get(key)?.count ?? 0) + 1 })
  }
  const evidence = new Map<TraceCompleteness, number>()
  for (const row of rows) evidence.set(row.completeness, (evidence.get(row.completeness) ?? 0) + 1)

  return [
    {
      field: "status",
      label: "Status",
      values: [
        { value: "ok", label: "ok", count: count((row) => row.status === "ok") },
        { value: "error", label: "error", count: count((row) => row.status === "error") },
      ],
    },
    {
      field: "agent",
      label: "Agent",
      values: [...agents.entries()]
        .map(([value, entry]) => ({ value, label: entry.label, count: entry.count }))
        .sort((left, right) => right.count - left.count),
    },
    {
      field: "evidence",
      label: "Evidence",
      values: [...evidence.entries()]
        .map(([value, entryCount]) => ({ value, label: COMPLETENESS_LABELS[value], count: entryCount }))
        .sort((left, right) => right.count - left.count),
    },
    {
      field: "duration",
      label: "Duration",
      values: EXPLORE_DURATION_BUCKETS.map((bucket) => ({
        value: bucket.id,
        label: bucket.label,
        count: count((row) => bucket.matches(row.durationMs)),
      })),
    },
  ]
}

/** The fields the table can group by. A group is a page-level view, not a read. */
export type ExploreGroup = "agent" | "evidence" | "status"

export const EXPLORE_GROUPS: { id: ExploreGroup; label: string }[] = [
  { id: "agent", label: "agent" },
  { id: "evidence", label: "evidence" },
  { id: "status", label: "status" },
]

export function isExploreGroup(value: string | null): value is ExploreGroup {
  return value === "agent" || value === "evidence" || value === "status"
}

export type ExploreRowGroup = { key: string; label: string; rows: ExploreRunRow[] }

const NO_AGENT_GROUP = "no agent"

export function groupExploreRows(rows: ExploreRunRow[], group: string | null): ExploreRowGroup[] {
  if (!isExploreGroup(group)) return [{ key: "all", label: "", rows }]
  const buckets = new Map<string, ExploreRunRow[]>()
  for (const row of rows) {
    const key =
      group === "agent"
        ? (row.agentSlug ?? row.agentId ?? NO_AGENT_GROUP)
        : group === "evidence"
          ? row.completeness
          : row.status
    buckets.set(key, [...(buckets.get(key) ?? []), row])
  }
  const order = ([left]: [string, ExploreRunRow[]], [right]: [string, ExploreRunRow[]]): number => {
    // A run with no agent is not an agent: it sorts last rather than among them.
    if (left === NO_AGENT_GROUP) return 1
    if (right === NO_AGENT_GROUP) return -1
    return left.localeCompare(right)
  }
  return [...buckets.entries()]
    .sort(order)
    .map(([key, groupRows]) => ({
      key,
      label:
        group === "agent"
          ? (groupRows[0]?.agentName ?? NO_AGENT_GROUP)
          : group === "evidence"
            ? (COMPLETENESS_LABELS[key as TraceCompleteness] ?? key)
            : key,
      rows: groupRows,
    }))
}

/* --------------------------------------------------------------- sorting */

export type ExploreSortField = "at" | "duration" | "status" | "agent"

export const EXPLORE_SORT_FIELDS: ExploreSortField[] = ["at", "duration", "status", "agent"]

export const EXPLORE_SORT_LABELS: Record<ExploreSortField, string> = {
  at: "Newest first",
  duration: "Slowest first",
  status: "Errors first",
  agent: "Agent A–Z",
}

export function sortExploreRows(rows: ExploreRunRow[], sort: QueryStateSortLike): ExploreRunRow[] {
  const field: ExploreSortField =
    sort && (EXPLORE_SORT_FIELDS as string[]).includes(sort.field) ? (sort.field as ExploreSortField) : "at"
  const direction = sort?.direction ?? "desc"
  const sorted = [...rows].sort((left, right) => {
    if (field === "duration") return (right.durationMs ?? -1) - (left.durationMs ?? -1)
    if (field === "status") return (left.status === right.status ? 0 : left.status === "error" ? -1 : 1)
    if (field === "agent") return (left.agentName ?? left.agentSlug ?? "").localeCompare(right.agentName ?? right.agentSlug ?? "")
    return Date.parse(left.startedAt) - Date.parse(right.startedAt)
  })
  // `at` and `duration` are declared newest/slowest first; only `agent` and a
  // reader-chosen ascending sort reverse.
  if (field === "agent" && direction === "desc") return sorted.reverse()
  if ((field === "at" || field === "duration") && direction === "asc") return sorted.reverse()
  return sorted
}

type QueryStateSortLike = { field: string; direction: "asc" | "desc" } | null

/* ------------------------------------------------------- not-exposed set */

/**
 * The board's columns that the list contract does not carry.
 *
 * Model, recall and tools come from the span and payload payloads, which the run
 * page reads. Rendering a dash here with the reason stated once above the table
 * is the honest form: a value per cell would have to be invented for every row.
 */
export const EXPLORE_NOT_EXPOSED_COLUMNS = [
  { key: "model", header: "Model", needs: "operator.trace.spans.v1" },
  { key: "recall", header: "Recall", needs: "operator.trace.payload.v1" },
  { key: "tools", header: "Tools", needs: "operator.trace.payload.v1" },
] as const

export type ExploreColumnId = "model" | "recall" | "tools"

export const DEFAULT_EXPLORE_COLUMNS: ExploreColumnId[] = ["model", "recall", "tools"]

export function toggleExploreColumn(columns: ExploreColumnId[], id: ExploreColumnId): ExploreColumnId[] {
  if (columns.includes(id)) return columns.filter((column) => column !== id)
  return DEFAULT_EXPLORE_COLUMNS.filter((column) => column === id || columns.includes(column))
}

/* ------------------------------------------------------------- URL state */

/**
 * The Explore address bar (spec §7).
 *
 * Two representations share one URL, because both are already linked from
 * elsewhere in the console:
 *
 * - the request fields `operator.trace-query.v1` accepts (`limit`, `cursor`, the
 *   identifiers, and the legacy `status` / `completeness` / window bounds), so an
 *   existing link keeps filtering the read;
 * - the query language (`q`, `range`, `from`, `to`, `sort`, `group`, `view`), so a
 *   copied URL reproduces the filters, the window and the grouping.
 *
 * On load the request fields are folded into the query state, so there is one
 * source of truth for what the reader sees. On write, the derived fields travel
 * inside `q`/`range` and the request fields are rebuilt from the query state:
 * the reader never sees the same filter twice.
 */
export type ExploreViewState = {
  live: LiveExploreQuery
  query: QueryState
}

const DEFAULT_LIVE: LiveExploreQuery = {
  limit: 50,
  status: null,
  started_after: null,
  started_before: null,
  cursor: null,
  trace_id: null,
  request_id: null,
  run_id: null,
  session_id: null,
  error_code: null,
  completeness: null,
  capture_mode: null,
}

function single(value: unknown): string | null {
  const raw = Array.isArray(value) ? value[0] : value
  return typeof raw === "string" ? raw : null
}

function hasField(clauses: QueryClause[], field: string): boolean {
  return clauses.some((clause) => "field" in clause && clause.field === field && !clause.negated)
}

export function parseExploreView(query: Record<string, unknown>): { state: ExploreViewState; error: string | null } {
  const liveRaw: Record<string, string> = {}
  const pageParams = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    const raw = single(value)
    if (raw === null || raw.trim() === "") continue
    if ((QUERY_PARAMS as readonly string[]).includes(key)) {
      pageParams.set(key, raw)
      continue
    }
    liveRaw[key] = raw
  }

  let error: string | null = null
  let live: LiveExploreQuery = { ...DEFAULT_LIVE }
  try {
    live = parseLiveExploreQuery(liveRaw)
  } catch (failure) {
    error = failure instanceof LiveExploreQueryError ? failure.message : "Invalid Explore query"
  }

  const parsed = queryStateFromSearchParams(pageParams)
  if (error === null && parsed.errors.length > 0) {
    error = parsed.errors.map((entry) => `${entry.raw}: ${entry.reason}`).join("; ")
  }

  const clauses: QueryClause[] = [...parsed.state.clauses]
  if (live.status && !hasField(clauses, "status")) {
    clauses.push({ type: "filter", field: "status", value: live.status, wildcard: false, negated: false })
  }
  if (live.completeness && !hasField(clauses, "evidence")) {
    clauses.push({ type: "filter", field: "evidence", value: live.completeness, wildcard: false, negated: false })
  }

  return {
    state: {
      live: { ...live, status: null, completeness: null, started_after: null, started_before: null },
      query: {
        ...parsed.state,
        clauses,
        range: {
          preset: parsed.state.range.preset,
          from: live.started_after ?? parsed.state.range.from,
          to: live.started_before ?? parsed.state.range.to,
        },
      },
    },
    error,
  }
}

function clauseValues(clauses: QueryClause[], field: string): string[] {
  return clauses.flatMap((clause) => {
    if (!("field" in clause) || clause.field !== field || clause.negated) return []
    if (clause.type === "filter") return [clause.value]
    if (clause.type === "any") return clause.values
    return []
  })
}

/** Exactly one selected value, or null: the request takes one value per field. */
export function singleClauseValue(clauses: QueryClause[], field: string): string | null {
  const values = clauseValues(clauses, field)
  return values.length === 1 ? (values[0] ?? null) : null
}

/** The request the list read sends. Derived fields are single-valued only. */
export function exploreRequest(state: ExploreViewState): URLSearchParams {
  const params = serializeLiveExploreQuery(state.live)
  if (state.live.limit === 50) params.delete("limit")
  const status = singleClauseValue(state.query.clauses, "status")
  if (status === "ok" || status === "error") params.set("status", status)
  const completeness = singleClauseValue(state.query.clauses, "evidence")
  if (completeness) params.set("completeness", completeness)
  if (state.query.range.from) params.set("started_after", state.query.range.from)
  if (state.query.range.to) params.set("started_before", state.query.range.to)
  return params
}

/** The address-bar form: the query language plus the request-scoped fields. */
export function exploreHref(state: ExploreViewState): string {
  const params = queryStateToSearchParams(state.query)
  const live = serializeLiveExploreQuery(state.live)
  for (const key of ["limit", "cursor", "trace_id", "request_id", "run_id", "session_id", "error_code", "capture_mode"]) {
    const value = live.get(key)
    if (value) params.set(key, value)
  }
  const qs = params.toString()
  return qs ? `/explore?${qs}` : "/explore"
}

/* ----------------------------------------------------------- saved views */

export type ExploreSavedView = {
  id: string
  label: string
  note: string
  clauses: QueryClause[]
  limit?: number
}

export const EXPLORE_SAVED_VIEWS: ExploreSavedView[] = [
  { id: "all", label: "All runs", note: "No clause beyond the page size.", clauses: [] },
  {
    id: "failed",
    label: "Failed",
    note: "status:error",
    clauses: [{ type: "filter", field: "status", value: "error", wildcard: false, negated: false }],
  },
  {
    id: "incomplete",
    label: "Incomplete records",
    note: "evidence:partial",
    clauses: [{ type: "filter", field: "evidence", value: "partial", wildcard: false, negated: false }],
  },
  {
    id: "sampled",
    label: "Sampled",
    note: "evidence:sampled",
    clauses: [{ type: "filter", field: "evidence", value: "sampled", wildcard: false, negated: false }],
  },
]

export function savedExploreView(id: string | null): ExploreSavedView | undefined {
  return EXPLORE_SAVED_VIEWS.find((view) => view.id === id)
}

/** Apply a saved view to the current page state, resetting the cursor. */
export function applyExploreView(state: ExploreViewState, view: ExploreSavedView): ExploreViewState {
  return {
    live: { ...state.live, cursor: null, trace_id: null, run_id: null, session_id: null, request_id: null, error_code: null, capture_mode: null },
    query: { ...state.query, clauses: view.clauses, view: view.id },
  }
}

/** The saved view the current state matches, or null when the reader built it by hand. */
export function activeExploreView(state: ExploreViewState): string | null {
  const declared = savedExploreView(state.query.view)
  if (declared && sameClauses(declared.clauses, state.query.clauses)) return declared.id
  return EXPLORE_SAVED_VIEWS.find((view) => sameClauses(view.clauses, state.query.clauses))?.id ?? null
}

function sameClauses(left: QueryClause[], right: QueryClause[]): boolean {
  if (left.length !== right.length) return false
  return left.every((clause, index) => serialiseClause(clause) === serialiseClause(right[index]!))
}

/** The predicate configuration the row filter uses. Unlisted fields never match. */
export const EXPLORE_PREDICATE = {
  fields: { status: "text", agent: "text", evidence: "text", duration: "duration" } as const,
  aliases: { agent: "agentSlug", evidence: "completeness", duration: "durationMs" } as const,
  textFields: ["id", "traceId", "requestId", "agentName", "agentSlug", "errorCode"],
}

/** Toggle one facet value in the query state. A facet is a clause, not a second filter model. */
export function toggleExploreFacet(state: QueryState, field: string, value: string, selected: boolean): QueryState {
  const clauses = state.clauses.filter(
    (clause) => !(clause.type === "filter" && clause.field === field && clause.value === value && !clause.negated),
  )
  if (selected) clauses.push({ type: "filter", field, value, wildcard: false, negated: false })
  return { ...state, clauses, view: null }
}

export function clearExploreFilters(state: QueryState): QueryState {
  return { clauses: [], range: { preset: null, from: null, to: null }, sort: state.sort, group: state.group, view: "all" }
}

/* ----------------------------------------------------------- run detail */

/** The five kind tokens the waterfall legend and the span bars share. */
export type RunSpanKind = "llm" | "retrieval" | "tool" | "policy" | "internal"

export const RUN_SPAN_KINDS: { kind: RunSpanKind; label: string; colour: string }[] = [
  { kind: "internal", label: "internal", colour: "var(--ix-span-internal)" },
  { kind: "retrieval", label: "retrieval", colour: "var(--ix-span-retrieval)" },
  { kind: "llm", label: "llm", colour: "var(--ix-span-llm)" },
  { kind: "tool", label: "tool", colour: "var(--ix-span-tool)" },
  { kind: "policy", label: "policy", colour: "var(--ix-span-policy)" },
]

/**
 * Map a span's free-form `operation_kind` onto the five display kinds.
 *
 * `operation_kind` is a free string on the contract (max 128), so this is a
 * display mapping, not a taxonomy: the row keeps its verbatim name and the
 * mapping only picks a colour. An unrecognised name stays `internal`, which is
 * the neutral token, rather than being guessed into a semantic one.
 */
export function runSpanKind(operationKind: string): RunSpanKind {
  const name = operationKind.toLowerCase()
  if (name.includes("tool")) return "tool"
  if (name.includes("polic") || name.includes("directive") || name.includes("guard") || name.includes("redact")) return "policy"
  if (
    name.includes("retriev") ||
    name.includes("recall") ||
    name.includes("context") ||
    name.includes("embed") ||
    name.includes("rank") ||
    name.includes("pack")
  ) {
    return "retrieval"
  }
  if (
    name.includes("llm") ||
    name.includes("model") ||
    name.includes("provider") ||
    name.includes("complet") ||
    name.includes("generat") ||
    name.includes("chat")
  ) {
    return "llm"
  }
  return "internal"
}

export type RunWaterfallSpan = {
  id: string
  name: string
  /** Milliseconds from the start of the run. */
  start: number
  duration: number
  kind: RunSpanKind
  depth: number
  status: "ok" | "error"
}

export type RunWaterfall = {
  spans: RunWaterfallSpan[]
  /** The run's own observed axis, in ms. */
  total: number
  /** Spans that never recorded an end: drawn nowhere, because open is not zero. */
  open: number
  /** Whether every returned span is drawn. */
  complete: boolean
  errorCount: number
}

/**
 * Position the served span rows on the run's own axis.
 *
 * Offsets and durations are differences of timestamps the proxy wrote; nothing is
 * estimated. A span with no `ended_at` is counted as open and not drawn: a
 * zero-width bar would read as an instantaneous operation, which the record does
 * not say.
 */
export function runWaterfall(detail: OperatorTraceDetail): RunWaterfall {
  const startMs = Date.parse(detail.started_at)
  const byId = new Map(detail.spans.map((span) => [span.span_id, span]))

  const depthCache = new Map<string, number>()
  function depth(spanId: string, seen: Set<string>): number {
    const cached = depthCache.get(spanId)
    if (cached !== undefined) return cached
    const span = byId.get(spanId)
    if (!span?.parent_span_id || seen.has(spanId) || seen.size > 32) return 0
    seen.add(spanId)
    const value = 1 + depth(span.parent_span_id, seen)
    depthCache.set(spanId, value)
    return value
  }

  const closed = detail.spans.flatMap((span) => {
    if (span.ended_at === null) return []
    const started = Date.parse(span.started_at)
    const ended = Date.parse(span.ended_at)
    if (!Number.isFinite(started) || !Number.isFinite(ended) || ended < started) return []
    return [
      {
        id: span.span_id,
        name: span.operation_kind,
        start: Number.isFinite(startMs) ? Math.max(0, started - startMs) : 0,
        duration: ended - started,
        kind: runSpanKind(span.operation_kind),
        depth: depth(span.span_id, new Set()),
        status: span.status === "ok" ? ("ok" as const) : ("error" as const),
      },
    ]
  })

  const ends = closed.map((span) => span.start + span.duration)
  const runEnd = detail.ended_at ? Date.parse(detail.ended_at) : Number.NaN
  if (Number.isFinite(runEnd) && Number.isFinite(startMs)) ends.push(Math.max(0, runEnd - startMs))
  const total = Math.max(1, ...ends)

  return {
    spans: closed.sort((left, right) => left.start - right.start || left.name.localeCompare(right.name)),
    total,
    open: detail.spans.filter((span) => span.ended_at === null).length,
    complete: closed.length === detail.spans.length,
    errorCount: closed.filter((span) => span.status === "error").length,
  }
}

export type RunRecallRow = {
  id: string
  memoryId: string
  shortId: string
  finalRank: number | null
  retrievalRank: number
  category: string | null
  compositeScore: number | null
  scoreLabel: string
  /** Bar width against the strongest candidate on the list, 0–1. */
  scoreShare: number
  tokens: number | null
  exclusion: string
  outcomeLabel: string
  outcomeTone: "ok" | "warn" | "crit" | "neutral"
  /** What can be read from the rank movement, and nothing more. */
  why: string
}

export type RunRecall = {
  rows: RunRecallRow[]
  recalled: number
  packed: number
  excluded: number
  scoreSchema: string | null
}

/**
 * The recall explainability table.
 *
 * `composite_score` and `delta_rank` are whatever the assembler recorded; the
 * score is drawn against the strongest candidate on the list, not against a
 * threshold the console does not have. "Why" states the rank movement and the
 * exclusion code it was given — never a reason the contract does not carry.
 */
export function runRecall(detail: OperatorTraceDetail): RunRecall {
  const candidates = [...detail.candidates].sort(
    (left, right) =>
      (left.final_rank ?? Number.MAX_SAFE_INTEGER) - (right.final_rank ?? Number.MAX_SAFE_INTEGER) ||
      left.retrieval_rank - right.retrieval_rank,
  )
  const strongest = Math.max(0, ...candidates.map((candidate) => Math.abs(candidate.composite_score ?? 0)))
  const rows = candidates.map((candidate) => {
    const movement =
      candidate.delta_rank === null || candidate.delta_rank === 0
        ? "rank unchanged"
        : candidate.delta_rank > 0
          ? `moved up ${candidate.delta_rank}`
          : `moved down ${Math.abs(candidate.delta_rank)}`
    return {
      id: `${candidate.memory_id}:${candidate.retrieval_rank}`,
      memoryId: candidate.memory_id,
      shortId: `${candidate.memory_id.slice(0, 4)}…${candidate.memory_id.slice(-4)}`,
      finalRank: candidate.final_rank,
      retrievalRank: candidate.retrieval_rank,
      category: candidate.category,
      compositeScore: candidate.composite_score,
      scoreLabel: candidate.composite_score === null ? "—" : candidate.composite_score.toFixed(2),
      scoreShare: strongest === 0 || candidate.composite_score === null ? 0 : Math.abs(candidate.composite_score) / strongest,
      tokens: candidate.token_estimate,
      exclusion: candidate.exclusion,
      outcomeLabel: exclusionLabel(candidate.exclusion),
      outcomeTone:
        candidate.exclusion === "included"
          ? ("ok" as const)
          : candidate.exclusion === "failed"
            ? ("crit" as const)
            : candidate.exclusion === "unknown"
              ? ("neutral" as const)
              : ("warn" as const),
      why: movement,
    }
  })
  const packed = candidates.filter((candidate) => candidate.exclusion === "included").length
  return {
    rows,
    recalled: candidates.length,
    packed,
    excluded: candidates.length - packed,
    scoreSchema: candidates[0]?.score_schema ?? null,
  }
}

export type RunEvidenceSection = {
  id: string
  label: string
  value: string
  tone: "ok" | "warn" | "crit" | "muted"
  note: string
}

/** The section states the board shows, each read from a field the detail payload carries. */
export function runEvidenceSections(detail: OperatorTraceDetail): RunEvidenceSection[] {
  const waterfall = runWaterfall(detail)
  const llm = waterfall.spans.filter((span) => span.kind === "llm").length
  const toolSpans = detail.tools.length
  const missing = detail.unavailable_sections.length
  return [
    {
      id: "assembly",
      label: "Assembly",
      value: detail.assembly ? "recorded" : "not recorded",
      tone: detail.assembly ? "ok" : "muted",
      note: "Context assembly timings are recorded when the assembler returned them.",
    },
    {
      id: "model",
      label: "Model call",
      value: llm > 0 ? `${llm} span${llm === 1 ? "" : "s"}` : "not recorded",
      tone: llm > 0 ? "ok" : "muted",
      note: "Read from the span rows; the provider and model name are not part of this contract.",
    },
    {
      id: "tools",
      label: "Tool calls",
      value: toolSpans > 0 ? `${toolSpans} recorded` : "none recorded",
      tone: toolSpans > 0 ? "ok" : "muted",
      note: "A run with no tool rows recorded none; absence is the record, not a gap.",
    },
    {
      id: "delivery",
      label: "Delivery",
      value: PUBLICATION_LABELS[detail.evidence.publication_state],
      tone: BROKEN_PUBLICATION.includes(detail.evidence.publication_state)
        ? "crit"
        : detail.evidence.publication_state === "published"
          ? "ok"
          : "warn",
      note: PUBLICATION_MEANING[detail.evidence.publication_state],
    },
    {
      id: "capture",
      label: "Capture policy",
      value: detail.evidence.capture_mode,
      tone: "muted",
      note: "Which capture path produced this record.",
    },
    {
      id: "sections",
      label: "Unrecorded sections",
      value: missing === 0 ? "none" : String(missing),
      tone: missing === 0 ? "ok" : "warn",
      note: detail.unavailable_sections.map(sectionLabel).join(", ") || "The contract named no unavailable section.",
    },
  ]
}

export type RunKpi = {
  id: string
  label: string
  value: string
  detail: string
  tone: "default" | "warning" | "critical"
}

/** The six figures the run page leads with; each is a field the detail payload returned. */
export function runKpis(detail: OperatorTraceDetail): RunKpi[] {
  const recall = runRecall(detail)
  const failedTools = detail.tools.filter((tool) => tool.status !== "ok").length
  return [
    {
      id: "duration",
      label: "Duration",
      value: detail.duration_ms === null ? "Not recorded" : formatDuration(detail.duration_ms),
      detail: detail.error_code ?? "The proxy's own figure for this run.",
      tone: detail.status === "error" ? "warning" : "default",
    },
    {
      id: "recalled",
      label: "Recalled",
      value: formatGovernNumber(recall.recalled),
      detail: `${formatGovernNumber(recall.packed)} packed · ${formatGovernNumber(recall.excluded)} excluded`,
      tone: "default",
    },
    {
      id: "packed-tokens",
      label: "Packed tokens",
      value: "Not exposed",
      detail: "candidates carry token_estimate; the assembled total is not in this contract",
      tone: "default",
    },
    {
      id: "tools",
      label: "Tools",
      value: formatGovernNumber(detail.tools.length),
      detail: detail.tools.length === 0 ? "none ran" : `${formatGovernNumber(failedTools)} reported a non-ok status`,
      tone: failedTools > 0 ? "warning" : "default",
    },
    {
      id: "evidence",
      label: "Evidence",
      value: COMPLETENESS_LABELS[detail.evidence.completeness],
      detail:
        detail.unavailable_sections.length === 0
          ? "no section marked unrecorded"
          : `${detail.unavailable_sections.length} section${detail.unavailable_sections.length === 1 ? "" : "s"} missing`,
      tone: detail.unavailable_sections.length === 0 ? "default" : "warning",
    },
    {
      id: "delivery",
      label: "Delivery",
      value: PUBLICATION_LABELS[detail.evidence.publication_state],
      detail: PUBLICATION_MEANING[detail.evidence.publication_state],
      tone: BROKEN_PUBLICATION.includes(detail.evidence.publication_state) ? "critical" : "default",
    },
  ]
}

export type ExploreReads = {
  traces: ReadRefresher
  agents: ReadRefresher
  series: ReadRefresher
}

/**
 * The Explore Re-read control: the trace list, the agent-name join and the runs
 * series. The series is required, so a page cannot re-read the table and leave
 * its own chart on the old window.
 */
export function refreshExploreReads(reads: ExploreReads): Promise<void> {
  return refreshReads([reads.traces, reads.agents, reads.series])
}
