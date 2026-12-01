import { formatGovernNumber } from "@/lib/govern-format"
import {
  AUDIT_RANGES,
  AUDIT_RANGE_LABELS,
  AUDIT_SAVED_VIEWS,
  auditRangeCutoff,
  type AuditRange,
  type AuditResult,
  type AuditSavedViewId,
} from "@/lib/audit-preview"
import type { ProposedAuditLogRow } from "@/lib/audit-content"

/**
 * View model for the Audit log (board 37).
 *
 * The surface is preview, so the rows are the labelled fixture the proposed
 * contract describes; nothing here is a live claim. The URL carries the board's
 * five filters — actor, action, object, outcome, time — as explicit parameters,
 * so a copied link reproduces the view, and the query bar's tokens are derived
 * from them (one editor, one URL).
 *
 * The predicates below are written against the *contract row*, not against the
 * recorded event: when a real route lands, the same filter runs unchanged.
 */

export type AuditLogViewState = {
  q: string
  actor: string
  action: string
  object: string
  outcome: AuditResult | "all"
  range: AuditRange
  view: AuditSavedViewId
}

export const AUDIT_LOG_DEFAULT: AuditLogViewState = {
  q: "",
  actor: "",
  action: "",
  object: "",
  outcome: "all",
  range: "7d",
  view: "all",
}

const MAX_TEXT = 120
const RANGE_SET = new Set<string>(AUDIT_RANGES)
const VIEW_SET = new Set<string>(AUDIT_SAVED_VIEWS.map((entry) => entry.id))
const OUTCOMES = new Set<string>(["applied", "rejected", "retrying", "dead_lettered"])
const KEYS = new Set(["q", "actor", "action", "object", "outcome", "range", "view"])

function firstValue(value: unknown): string {
  if (Array.isArray(value)) return typeof value[0] === "string" ? value[0] : ""
  return typeof value === "string" ? value : ""
}

function text(value: unknown): string {
  return firstValue(value).trim().slice(0, MAX_TEXT)
}

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function auditLogUnacceptableReason(query: Record<string, unknown>): string | null {
  for (const key of Object.keys(query)) {
    if (!KEYS.has(key)) return `unknown field “${key}”`
  }
  const range = firstValue(query.range)
  if (range && !RANGE_SET.has(range)) return `unknown range “${range}”`
  const view = firstValue(query.view)
  if (view && !VIEW_SET.has(view)) return `unknown saved view “${view}”`
  const outcome = firstValue(query.outcome)
  if (outcome && outcome !== "all" && !OUTCOMES.has(outcome)) return `unknown outcome “${outcome}”`
  return null
}

export function parseAuditLogView(query: Record<string, unknown>, strict = false): AuditLogViewState {
  const reason = auditLogUnacceptableReason(query)
  if (strict && reason) throw new Error(reason)
  const range = firstValue(query.range)
  const view = firstValue(query.view)
  const outcome = firstValue(query.outcome)
  return {
    q: text(query.q),
    actor: text(query.actor),
    action: text(query.action),
    object: text(query.object),
    outcome: OUTCOMES.has(outcome) ? (outcome as AuditResult) : AUDIT_LOG_DEFAULT.outcome,
    range: RANGE_SET.has(range) ? (range as AuditRange) : AUDIT_LOG_DEFAULT.range,
    view: VIEW_SET.has(view) ? (view as AuditSavedViewId) : AUDIT_LOG_DEFAULT.view,
  }
}

export function serializeAuditLogView(state: AuditLogViewState): URLSearchParams {
  const params = new URLSearchParams()
  if (state.q) params.set("q", state.q)
  if (state.actor) params.set("actor", state.actor)
  if (state.action) params.set("action", state.action)
  if (state.object) params.set("object", state.object)
  if (state.outcome !== "all") params.set("outcome", state.outcome)
  if (state.range !== "7d") params.set("range", state.range)
  if (state.view !== "all") params.set("view", state.view)
  return params
}

export function auditLogViewQueryString(state: AuditLogViewState): string {
  return serializeAuditLogView(state).toString()
}

export function auditRangeLabel(range: AuditRange): string {
  return AUDIT_RANGE_LABELS[range]
}

export function auditSavedViewLabel(view: AuditSavedViewId): string {
  return AUDIT_SAVED_VIEWS.find((entry) => entry.id === view)?.label ?? "All events"
}

/* -------------------------------------------------------------------------- */
/* Tokens                                                                     */
/* -------------------------------------------------------------------------- */

export type AuditToken = { field: string; value: string; negated: boolean; kind: "filter" }

/**
 * The query bar's token list is a projection of the URL, not a second state.
 * Editing a token rewrites the matching parameter; the bar never holds a filter
 * the address bar does not.
 */
export function auditTokens(state: AuditLogViewState): AuditToken[] {
  const tokens: AuditToken[] = []
  if (state.actor) tokens.push({ field: "actor", value: state.actor, negated: false, kind: "filter" })
  if (state.action) tokens.push({ field: "action", value: state.action, negated: false, kind: "filter" })
  if (state.object) tokens.push({ field: "object", value: state.object, negated: false, kind: "filter" })
  if (state.outcome !== "all") tokens.push({ field: "outcome", value: state.outcome, negated: false, kind: "filter" })
  tokens.push({ field: "range", value: state.range, negated: false, kind: "filter" })
  return tokens
}

/** The fields the `F` filter builder offers, in the order the board lists them. */
export const AUDIT_FILTER_FIELDS = [
  { group: "Who", field: "actor", label: "Actor" },
  { group: "What", field: "action", label: "Action" },
  { group: "What", field: "object", label: "Target object" },
  { group: "Outcome", field: "outcome", label: "Outcome" },
  { group: "When", field: "range", label: "Time range" },
] as const

/** Apply one typed clause (`actor:maria`) to the state. */
export function applyAuditClause(state: AuditLogViewState, field: string, value: string): AuditLogViewState {
  const trimmed = value.trim()
  if (field === "actor") return { ...state, actor: trimmed.slice(0, MAX_TEXT) }
  if (field === "action") return { ...state, action: trimmed.slice(0, MAX_TEXT) }
  if (field === "object") return { ...state, object: trimmed.slice(0, MAX_TEXT) }
  if (field === "outcome" && OUTCOMES.has(trimmed)) return { ...state, outcome: trimmed as AuditResult }
  if (field === "range" && RANGE_SET.has(trimmed)) return { ...state, range: trimmed as AuditRange }
  return state
}

/* -------------------------------------------------------------------------- */
/* Filtering                                                                  */
/* -------------------------------------------------------------------------- */

function includes(haystack: string, needle: string): boolean {
  return haystack.toLowerCase().includes(needle.toLowerCase())
}

/** `directive.*` matches `directive.promote`; a bare value is an exact-or-prefix test. */
function actionMatches(action: string, pattern: string): boolean {
  if (pattern.endsWith("*")) return action.startsWith(pattern.slice(0, -1))
  return action === pattern || includes(action, pattern)
}

/**
 * The saved-view predicates, written against the contract row.
 *
 * They mirror the views the recorded event set supports. The board's
 * reveal/export views are absent because no recorded event is a content reveal
 * or an export: a view over an empty class would be a filter that can only ever
 * return zero, which reads as a defect rather than a state.
 */
export function auditRowMatchesView(row: ProposedAuditLogRow, view: AuditSavedViewId): boolean {
  switch (view) {
    case "all":
      return true
    case "attention":
      return row.outcome === "retrying" || row.outcome === "dead_lettered"
    case "rejected":
      return row.outcome === "rejected"
    case "privileged":
      return false
    case "config":
      return ["directive.", "policy.", "agent."].some((prefix) => row.action.startsWith(prefix))
    case "credentials":
      return ["api_key.", "provider.credential.", "credential."].some((prefix) => row.action.startsWith(prefix))
    case "deletion":
      return row.action === "memory.tombstone" || row.action.endsWith(".delete")
    case "mine":
      return row.actor.display === "Jon Park"
  }
}

export function filterAuditRows(
  rows: ProposedAuditLogRow[],
  state: AuditLogViewState,
  now: number,
): ProposedAuditLogRow[] {
  const cutoff = Date.parse(auditRangeCutoff(state.range, now))
  const needle = state.q.trim().toLowerCase()
  return rows.filter((row) => {
    if (Date.parse(row.at) < cutoff) return false
    if (!auditRowMatchesView(row, state.view)) return false
    if (state.outcome !== "all" && row.outcome !== state.outcome) return false
    if (state.actor && !includes(row.actor.display, state.actor)) return false
    if (state.action && !actionMatches(row.action, state.action)) return false
    if (
      state.object &&
      !includes(`${row.target.name} ${row.target.id} ${row.target.type}`, state.object)
    ) {
      return false
    }
    if (!needle) return true
    return [row.action, row.actor.display, row.target.name, row.target.id, row.detail, row.outcome]
      .join(" ")
      .toLowerCase()
      .includes(needle)
  })
}

/** Newest first, then the board's day grouping. */
export function sortAuditRows(rows: ProposedAuditLogRow[]): ProposedAuditLogRow[] {
  return [...rows].sort((left, right) => Date.parse(right.at) - Date.parse(left.at))
}

export type AuditGroup = { key: string; label: string; rows: ProposedAuditLogRow[] }

export function groupAuditRows(rows: ProposedAuditLogRow[], locale = "en-GB"): AuditGroup[] {
  const groups = new Map<string, ProposedAuditLogRow[]>()
  for (const row of rows) {
    const day = new Date(Date.parse(row.at)).toLocaleDateString(locale, {
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    })
    groups.set(day, [...(groups.get(day) ?? []), row])
  }
  return [...groups.entries()].map(([day, entries]) => ({ key: day, label: day, rows: entries }))
}

/* -------------------------------------------------------------------------- */
/* Facets and figures                                                         */
/* -------------------------------------------------------------------------- */

export type AuditFacet = {
  field: string
  label: string
  values: Array<{ value: string; label: string; count: number; selected: boolean }>
}

export const AUDIT_OUTCOME_LABELS: Record<AuditResult, string> = {
  applied: "Applied",
  rejected: "Rejected",
  retrying: "Retrying",
  dead_lettered: "Dead-lettered",
}

/** Facets over the rows in the window: actor, action namespace and outcome. */
export function auditFacets(rows: ProposedAuditLogRow[], state: AuditLogViewState): AuditFacet[] {
  const tally = (pick: (row: ProposedAuditLogRow) => string): Array<{ value: string; count: number }> => {
    const counts = new Map<string, number>()
    for (const row of rows) {
      const key = pick(row)
      counts.set(key, (counts.get(key) ?? 0) + 1)
    }
    return [...counts.entries()]
      .map(([value, count]) => ({ value, count }))
      .sort((left, right) => right.count - left.count || left.value.localeCompare(right.value))
  }

  return [
    {
      field: "action",
      label: "Action",
      values: tally((row) => row.action_namespace).map((entry) => ({
        ...entry,
        label: entry.value,
        selected: state.action === entry.value || state.action === `${entry.value}.*`,
      })),
    },
    {
      field: "actor",
      label: "Actor",
      values: tally((row) => row.actor.display).map((entry) => ({
        ...entry,
        label: entry.value,
        selected: state.actor === entry.value,
      })),
    },
    {
      field: "outcome",
      label: "Outcome",
      values: tally((row) => row.outcome).map((entry) => ({
        ...entry,
        label: AUDIT_OUTCOME_LABELS[entry.value as AuditResult] ?? entry.value,
        selected: state.outcome === entry.value,
      })),
    },
  ]
}

export function auditResultText(shown: number, total: number, range: AuditRange): string {
  return `${formatGovernNumber(shown)} of ${formatGovernNumber(total)} events · ${auditRangeLabel(range).toLowerCase()}`
}
