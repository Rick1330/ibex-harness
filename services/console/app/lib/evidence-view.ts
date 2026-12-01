import { formatGovernNumber, formatGovernPercent } from "@/lib/govern-format"
import { DELIVERY_MEANING, unsettledDelivery } from "@/lib/evidence-summary"
import type {
  EvidenceRange,
  OperatorEvidenceDeletions,
  OperatorEvidenceSummary,
} from "~~/shared/operator/contracts"
import {
  EVIDENCE_RANGES,
  EVIDENCE_RANGE_LABELS,
  EVIDENCE_TABS,
  type EvidenceTab,
} from "~~/shared/operator/evidence-query"

/**
 * View model for the v2 Evidence page (board 34).
 *
 * `operator.evidence.summary.v1` answers one window-scoped read, so the page
 * renders totals, not rows; the URL therefore carries the window and the
 * presentation state, never a server-side filter the API cannot honour. The
 * query bar, its saved views and the local text filter act on the two things a
 * reader can actually narrow on this page: the derived "needs action" rows and
 * the per-store receipt rows of the latest erasure.
 *
 * Nothing here invents a value: a number is returned only when a contract
 * returned it, and a derived figure (a percentage, a sum of the counts a
 * contract returned) is named as derived.
 */

export const EVIDENCE_SAVED_VIEWS = ["needs_action", "failed", "poisoned", "erasures", "everything"] as const
export type EvidenceSavedViewId = (typeof EVIDENCE_SAVED_VIEWS)[number]

export const EVIDENCE_SAVED_VIEW_LABELS: Record<EvidenceSavedViewId, string> = {
  needs_action: "Needs action",
  failed: "All failed",
  poisoned: "Poisoned",
  erasures: "Erasures",
  everything: "Everything",
}

export type EvidenceViewState = {
  /** Presentation only: `coverage` renders the board body. */
  tab: EvidenceTab
  /** The one field the API reads. */
  range: EvidenceRange
  /** Free text over the derived rows; applied to the page that was loaded. */
  q: string
  view: EvidenceSavedViewId
}

const KNOWN_KEYS = new Set(["tab", "range", "q", "view"])
const TABS = new Set<string>(EVIDENCE_TABS)
const RANGES = new Set<string>(EVIDENCE_RANGES)
const VIEWS = new Set<string>(EVIDENCE_SAVED_VIEWS)
const MAX_QUERY_LENGTH = 240

export const EVIDENCE_VIEW_DEFAULT: EvidenceViewState = {
  tab: "coverage",
  range: "24h",
  q: "",
  view: "needs_action",
}

function firstValue(value: unknown): string {
  if (Array.isArray(value)) return typeof value[0] === "string" ? value[0] : ""
  return typeof value === "string" ? value : ""
}

function toParams(query: Record<string, unknown>): URLSearchParams {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    const first = Array.isArray(value)
      ? value.find((entry): entry is string => typeof entry === "string")
      : typeof value === "string"
        ? value
        : undefined
    if (first !== undefined) params.set(key, first)
  }
  return params
}

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function evidenceUnacceptableReason(query: Record<string, unknown>): string | null {
  const params = toParams(query)
  for (const key of params.keys()) {
    if (!KNOWN_KEYS.has(key)) return `unknown field “${key}”`
  }
  const tab = params.get("tab")
  if (tab !== null && tab !== "" && !TABS.has(tab)) return `unknown view “${tab}”`
  const range = params.get("range")
  if (range !== null && range !== "" && !RANGES.has(range)) return `unknown range “${range}”`
  const view = params.get("view")
  if (view !== null && view !== "" && !VIEWS.has(view)) return `unknown saved view “${view}”`
  const q = params.get("q")
  if (q !== null && q.length > MAX_QUERY_LENGTH) return "the query is longer than 240 characters"
  return null
}

export function isAcceptableEvidenceUrl(query: Record<string, unknown>): boolean {
  return evidenceUnacceptableReason(query) === null
}

/**
 * Parse the address bar. `strict` refuses anything this page cannot reproduce;
 * `lenient` keeps the fields that parse so a stale link narrows the read rather
 * than silently widening it.
 */
export function parseEvidenceView(query: Record<string, unknown>, strict = false): EvidenceViewState {
  const reason = evidenceUnacceptableReason(query)
  if (strict && reason) throw new Error(reason)

  const tab = firstValue(query.tab)
  const range = firstValue(query.range)
  const view = firstValue(query.view)
  return {
    tab: TABS.has(tab) ? (tab as EvidenceTab) : EVIDENCE_VIEW_DEFAULT.tab,
    range: RANGES.has(range) ? (range as EvidenceRange) : EVIDENCE_VIEW_DEFAULT.range,
    q: firstValue(query.q).trim().slice(0, MAX_QUERY_LENGTH),
    view: VIEWS.has(view) ? (view as EvidenceSavedViewId) : EVIDENCE_VIEW_DEFAULT.view,
  }
}

export function serializeEvidenceView(state: EvidenceViewState): URLSearchParams {
  const params = new URLSearchParams()
  params.set("range", state.range)
  if (state.tab !== "coverage") params.set("tab", state.tab)
  if (state.q) params.set("q", state.q)
  if (state.view !== "needs_action") params.set("view", state.view)
  return params
}

export function evidenceViewQueryString(state: EvidenceViewState): string {
  return serializeEvidenceView(state).toString()
}

export function rangeLabel(range: EvidenceRange): string {
  return EVIDENCE_RANGE_LABELS[range]
}

/* -------------------------------------------------------------------------- */
/* Derived rows                                                               */
/* -------------------------------------------------------------------------- */

export type EvidenceActionKind =
  | "erasure_failed"
  | "erasure_hold"
  | "delivery_poison"
  | "delivery_failed"
  | "delivery_pending"

export type EvidenceActionTone = "crit" | "warn"

export type EvidenceActionItem = {
  kind: EvidenceActionKind
  tone: EvidenceActionTone
  title: string
  detail: string
  /** Present only when a page exists to open; the row renders a link only then. */
  href: string | null
  actionLabel: string | null
}

function plural(count: number, one: string, many = `${one}s`): string {
  return count === 1 ? one : many
}

/**
 * A hold block is explained by the capture policy's legal-hold state when that
 * read returned. The summary is the only contract that carries it, so a missing
 * summary says so rather than asserting the hold state.
 */
function holdDetail(summary: OperatorEvidenceSummary | null): string {
  if (!summary) return "the legal-hold state is read from the summary contract, which did not settle"
  if (!summary.legal_hold.active) return "the erasure was blocked while no legal hold is active"
  return summary.legal_hold.since
    ? `a legal hold has been active since ${summary.legal_hold.since}`
    : "a legal hold is active for this organization"
}

/**
 * The "needs action" rows.
 *
 * Every row is derived from a count a contract returned; the row exists only
 * when the count is greater than zero, so the list never claims work that a
 * read did not report. A zero therefore produces no row, not a plausible one.
 */
export function buildEvidenceActionItems(input: {
  summary: OperatorEvidenceSummary | null
  deletions: OperatorEvidenceDeletions | null
}): EvidenceActionItem[] {
  const items: EvidenceActionItem[] = []
  const { summary, deletions } = input

  if (deletions) {
    const failedJobs = deletions.jobs.filter((job) => job.status === "failed")
    const failedReceipts = deletions.jobs.flatMap((job) =>
      job.receipts.filter((receipt) => receipt.status === "failed").map((receipt) => ({ job, receipt })),
    )
    if (deletions.erasures.failed > 0) {
      const stores = [...new Set(failedReceipts.map((entry) => entry.receipt.store))]
      items.push({
        kind: "erasure_failed",
        tone: "crit",
        title: `${formatGovernNumber(deletions.erasures.failed)} ${plural(deletions.erasures.failed, "erasure")} failed`,
        detail: stores.length
          ? `failed in ${stores.join(", ")} · ${formatGovernNumber(failedJobs.length)} ${plural(failedJobs.length, "job")} in the window`
          : "a store reported failure; the receipt is not sealed",
        href: failedJobs[0] ? `/evidence/erasure/${failedJobs[0].id}` : null,
        actionLabel: failedJobs[0] ? "Open receipt" : null,
      })
    }
    if (deletions.erasures.hold_blocked > 0) {
      items.push({
        kind: "erasure_hold",
        tone: "warn",
        title: `${formatGovernNumber(deletions.erasures.hold_blocked)} ${plural(deletions.erasures.hold_blocked, "erasure")} blocked by a legal hold`,
        detail: holdDetail(summary),
        href: null,
        actionLabel: null,
      })
    }
  }

  if (summary) {
    const delivery = summary.delivery
    if (delivery.poison > 0) {
      items.push({
        kind: "delivery_poison",
        tone: "crit",
        title: `${formatGovernNumber(delivery.poison)} ${plural(delivery.poison, "delivery", "deliveries")} poisoned`,
        detail: `${DELIVERY_MEANING.poison} The relay does not retry these.`,
        href: "/evidence/deliveries?state=poison",
        actionLabel: "Open deliveries",
      })
    }
    if (delivery.failed > 0) {
      items.push({
        kind: "delivery_failed",
        tone: "warn",
        title: `${formatGovernNumber(delivery.failed)} ${plural(delivery.failed, "delivery", "deliveries")} failed, retrying`,
        detail: summary.oldest_unsettled_at
          ? `oldest unsettled ${summary.oldest_unsettled_at} · ${DELIVERY_MEANING.failed}`
          : DELIVERY_MEANING.failed,
        href: "/evidence/deliveries?state=failed",
        actionLabel: "Open deliveries",
      })
    }
    const waiting = delivery.pending + delivery.in_flight
    if (waiting > 0) {
      items.push({
        kind: "delivery_pending",
        tone: "warn",
        title: `${formatGovernNumber(waiting)} ${plural(waiting, "delivery", "deliveries")} not settled`,
        detail: `${formatGovernNumber(delivery.pending)} pending · ${formatGovernNumber(delivery.in_flight)} in flight`,
        href: "/evidence/deliveries?state=pending",
        actionLabel: "Open deliveries",
      })
    }
  }

  return items
}

/** Count of rows in the attention list, for the tab badge and the verdict. */
export function evidenceAttentionCount(summary: OperatorEvidenceSummary | null, deletions: OperatorEvidenceDeletions | null): number {
  return buildEvidenceActionItems({ summary, deletions }).length
}

function rowMatchesQuery(item: EvidenceActionItem, needle: string): boolean {
  if (!needle) return true
  return `${item.title} ${item.detail} ${item.kind}`.toLowerCase().includes(needle)
}

export function viewMatchesAction(item: EvidenceActionItem, view: EvidenceSavedViewId): boolean {
  switch (view) {
    case "needs_action":
    case "everything":
      return true
    case "failed":
      return item.kind === "delivery_failed" || item.kind === "erasure_failed"
    case "poisoned":
      return item.kind === "delivery_poison"
    case "erasures":
      return item.kind.startsWith("erasure")
  }
}

/** Apply the saved view and the free-text filter to the derived rows. */
export function filterEvidenceActions(items: EvidenceActionItem[], state: Pick<EvidenceViewState, "q" | "view">): EvidenceActionItem[] {
  const needle = state.q.trim().toLowerCase()
  return items.filter((item) => viewMatchesAction(item, state.view) && rowMatchesQuery(item, needle))
}

export function evidenceActionCounts(items: EvidenceActionItem[]): Record<EvidenceSavedViewId, number> {
  return {
    needs_action: items.filter((item) => viewMatchesAction(item, "needs_action")).length,
    failed: items.filter((item) => viewMatchesAction(item, "failed")).length,
    poisoned: items.filter((item) => viewMatchesAction(item, "poisoned")).length,
    erasures: items.filter((item) => viewMatchesAction(item, "erasures")).length,
    everything: items.length,
  }
}

/* -------------------------------------------------------------------------- */
/* The empty attention list                                                   */
/* -------------------------------------------------------------------------- */

/** The two reads that produce the attention rows. */
export type EvidenceAttentionRead = "delivery summary" | "deletion record"

/**
 * What the attention panel can say when it holds no row.
 *
 * Four different facts used to be one sentence. A panel that says "nothing needs
 * a person in this window" is making a claim about the whole window, so it may
 * only say it when both reads returned **and** nothing was hidden: a read that
 * failed, a read still in flight, or a filter hiding every row are all "no row is
 * shown", and none of them is "nothing happened".
 */
export type EvidenceAttentionState =
  | { kind: "rows" }
  | { kind: "hidden"; hidden: number }
  | { kind: "attention-free" }
  | { kind: "pending" }
  | { kind: "unread"; reads: EvidenceAttentionRead[] }

export const EVIDENCE_ATTENTION_NOTHING =
  "Nothing needs a person in this window: every delivery settled and no erasure is waiting on a store."

export function evidenceAttentionState(input: {
  /** Every row the reads produced, before the saved view and the free-text filter. */
  total: number
  /** The rows left after the filter. */
  visible: number
  summaryRead: boolean
  deletionsRead: boolean
  loading: boolean
}): EvidenceAttentionState {
  const unread: EvidenceAttentionRead[] = []
  if (!input.summaryRead) unread.push("delivery summary")
  if (!input.deletionsRead) unread.push("deletion record")
  if (input.loading) return { kind: "pending" }
  if (unread.length > 0) return { kind: "unread", reads: unread }
  if (input.total === 0) return { kind: "attention-free" }
  if (input.visible === 0) return { kind: "hidden", hidden: input.total }
  return { kind: "rows" }
}

/** The sentence for a state with no rows, or null when the rows speak for themselves. */
export function evidenceAttentionMessage(state: EvidenceAttentionState): string | null {
  switch (state.kind) {
    case "rows":
      return null
    case "hidden":
      return `${formatGovernNumber(state.hidden)} hidden by your filter`
    case "attention-free":
      return EVIDENCE_ATTENTION_NOTHING
    case "pending":
      return "A read is still in flight, so no row is claimed."
    case "unread":
      return `The ${state.reads.join(" and the ")} did not return, so no row is claimed.`
  }
}

/* -------------------------------------------------------------------------- */
/* Verdict and figures                                                        */
/* -------------------------------------------------------------------------- */

export type EvidenceVerdict = {
  tone: "healthy" | "attention" | "unknown"
  title: string
  body: string
}

/** Share of runs whose record holds a complete capture. Null when no run was read. */
export function completenessShare(summary: OperatorEvidenceSummary | null): number | null {
  if (!summary || summary.runs_total === 0) return null
  return summary.capture_complete_runs / summary.runs_total
}

export function evidenceVerdict(input: {
  summary: OperatorEvidenceSummary | null
  deletions: OperatorEvidenceDeletions | null
  loading: boolean
  authIssue: boolean
  failed: boolean
}): EvidenceVerdict {
  if (input.loading) {
    return {
      tone: "unknown",
      title: "Reading the evidence summary for this organization",
      body: "Asking the operator API for the selected window.",
    }
  }
  if (input.authIssue) {
    return {
      tone: "unknown",
      title: "The operator session cannot read this organization",
      body: "Sign in again with an account that holds metadata-read permission.",
    }
  }
  if (input.failed || !input.summary) {
    return {
      tone: "unknown",
      title: "Evidence summary unavailable",
      body: "The upstream read failed. No values are inferred, and no earlier snapshot is shown.",
    }
  }

  const summary = input.summary
  const delivery = summary.delivery
  const unsettled = unsettledDelivery(delivery)
  const incomplete = summary.runs_total - summary.capture_complete_runs
  const share = completenessShare(summary)
  const erasuresBad = input.deletions
    ? input.deletions.erasures.failed + input.deletions.erasures.hold_blocked
    : 0
  const deletionGap = input.deletions === null

  const headline =
    summary.runs_total === 0
      ? "No evidence run was recorded in this window."
      : incomplete === 0 && unsettled === 0 && erasuresBad === 0
        ? "Every run in this window holds a complete capture and every delivery settled."
        : share !== null && share >= 0.9
          ? "Capture is mostly complete."
          : "Capture is incomplete in this window."

  const parts: string[] = []
  if (summary.runs_total > 0) {
    parts.push(
      `${formatGovernNumber(summary.capture_complete_runs)} of ${formatGovernNumber(summary.runs_total)} runs hold a complete capture.`,
    )
  }
  if (unsettled > 0) {
    parts.push(
      `${formatGovernNumber(delivery.failed)} ${plural(delivery.failed, "delivery", "deliveries")} failed and ${formatGovernNumber(delivery.poison)} ${plural(delivery.poison, "was", "were")} poisoned, so those runs may be missing from stores that read the outbox.`,
    )
  } else if (summary.runs_total > 0) {
    parts.push("Every outbox event in the window settled.")
  }
  if (erasuresBad > 0) {
    parts.push(`${formatGovernNumber(erasuresBad)} ${plural(erasuresBad, "erasure")} need a person.`)
  }
  if (deletionGap) {
    parts.push("The deletion record was not read on this visit, so erasure state and the audit chain are not claimed.")
  }

  const tone =
    incomplete === 0 && unsettled === 0 && erasuresBad === 0 && !deletionGap
      ? "healthy"
      : "attention"
  return { tone, title: headline, body: parts.join(" ") }
}

export type EvidenceKpi = {
  id: "runs" | "complete" | "partial" | "delivery" | "erasures" | "audit"
  label: string
  value: string
  helper?: string
  delta?: string
  deltaTone?: "neutral" | "ok" | "warn" | "crit"
}

function summaryKpis(summary: OperatorEvidenceSummary): EvidenceKpi[] {
  const delivery = summary.delivery
  const unsettled = unsettledDelivery(delivery)
  const completeRuns = summary.capture_complete_runs
  const share = completenessShare(summary)
  return [
    {
      id: "runs",
      label: "Runs",
      value: formatGovernNumber(summary.runs_total),
      helper: `${EVIDENCE_RANGE_LABELS[summary.range]} window`,
    },
    {
      id: "complete",
      label: "Complete",
      value: share === null ? "—" : formatGovernPercent(share * 100, 1),
      helper: `${formatGovernNumber(completeRuns)} of ${formatGovernNumber(summary.runs_total)} runs`,
      deltaTone: "neutral",
    },
    {
      id: "partial",
      label: "Partial",
      value: formatGovernNumber(summary.completeness.partial),
      helper: "record says what is missing",
      deltaTone: summary.completeness.partial > 0 ? "warn" : "neutral",
    },
    {
      id: "delivery",
      label: "Delivery unsettled",
      value: formatGovernNumber(unsettled),
      helper: `${formatGovernNumber(delivery.pending + delivery.in_flight)} waiting · ${formatGovernNumber(delivery.failed + delivery.poison)} failed`,
      deltaTone: delivery.poison > 0 ? "crit" : unsettled > 0 ? "warn" : "ok",
    },
  ]
}

function deletionKpis(deletions: OperatorEvidenceDeletions): EvidenceKpi[] {
  const needingAction = deletions.erasures.failed + deletions.erasures.hold_blocked
  return [
    {
      id: "erasures",
      label: "Erasures needing action",
      value: formatGovernNumber(needingAction),
      helper: `${formatGovernNumber(deletions.erasures.failed)} failed · ${formatGovernNumber(deletions.erasures.hold_blocked)} hold-blocked`,
      deltaTone: needingAction > 0 ? "crit" : "ok",
    },
    {
      id: "audit",
      label: "Audit chain",
      value: deletions.audit.continuity_ok ? "ok" : "broken",
      helper: `${formatGovernNumber(deletions.audit.entries)} entries`,
      deltaTone: deletions.audit.continuity_ok ? "ok" : "crit",
    },
  ]
}

/**
 * The KPI strip. A figure appears only when the read that serves it returned;
 * `missing` names the group that did not, so the strip can say so instead of
 * rendering a blank cell or a zero.
 */
export function evidenceKpis(input: {
  summary: OperatorEvidenceSummary | null
  deletions: OperatorEvidenceDeletions | null
}): { kpis: EvidenceKpi[]; missing: Array<"summary" | "deletions"> } {
  const kpis: EvidenceKpi[] = []
  const missing: Array<"summary" | "deletions"> = []
  if (input.summary) kpis.push(...summaryKpis(input.summary))
  else missing.push("summary")
  if (input.deletions) kpis.push(...deletionKpis(input.deletions))
  else missing.push("deletions")
  return { kpis, missing }
}

/* -------------------------------------------------------------------------- */
/* Delivery chain                                                             */
/* -------------------------------------------------------------------------- */

export type DeliveryChainNode = {
  id: "capture" | "outbox" | "relay" | "projection"
  label: string
  value: string
  detail: string
  tone: "ok" | "warn" | "crit"
}

/**
 * The four stages a run passes through, as the board names them.
 *
 * The stage labels are the board's; the counts are the four delivery states the
 * contract returns, folded into the stage that owns them. There is no fifth
 * number: nothing here is an estimate.
 */
export function deliveryChain(summary: OperatorEvidenceSummary): DeliveryChainNode[] {
  const delivery = summary.delivery
  const waiting = delivery.pending + delivery.in_flight
  const projectionBad = delivery.failed + delivery.poison
  return [
    {
      id: "capture",
      label: "Capture",
      value: formatGovernNumber(summary.runs_total),
      detail: "runs recorded",
      tone: "ok",
    },
    {
      id: "outbox",
      label: "Outbox",
      value: formatGovernNumber(waiting),
      detail: `${formatGovernNumber(delivery.pending)} pending · ${formatGovernNumber(delivery.in_flight)} in flight`,
      tone: waiting > 0 ? "warn" : "ok",
    },
    {
      id: "relay",
      label: "Relay",
      value: formatGovernNumber(delivery.delivered),
      detail: "delivered",
      tone: "ok",
    },
    {
      id: "projection",
      label: "Projection",
      value: formatGovernNumber(projectionBad),
      detail: `${formatGovernNumber(delivery.failed)} failed · ${formatGovernNumber(delivery.poison)} poison`,
      tone: delivery.poison > 0 ? "crit" : projectionBad > 0 ? "warn" : "ok",
    },
  ]
}

/* -------------------------------------------------------------------------- */
/* Completeness series (proposed)                                             */
/* -------------------------------------------------------------------------- */

export type CompletenessBand = {
  at: string
  /** Share of the runs this bucket counts, 0..1. */
  completeShare: number
  partialShare: number
  total: number
}

/**
 * The proposed series states counts per bucket; the board plots a *share*, so
 * the fold converts one to the other and never mixes the two on one axis. A
 * bucket that counted no run is a zero, not a gap: the series is complete by
 * construction and the panel says what it counts.
 */
export function completenessBands(points: Array<{ at: string; complete: number; partial: number }>): CompletenessBand[] {
  return points.map((point) => {
    const total = point.complete + point.partial
    return {
      at: point.at,
      total,
      completeShare: total === 0 ? 0 : point.complete / total,
      partialShare: total === 0 ? 0 : point.partial / total,
    }
  })
}

/* -------------------------------------------------------------------------- */
/* Policy and deletion rows                                                   */
/* -------------------------------------------------------------------------- */

export type EvidenceKvRow = {
  label: string
  value: string
  mono?: boolean
  tone?: "default" | "ok" | "warn" | "crit" | "muted"
}

const CAPTURE_MODE_LABELS: Record<NonNullable<OperatorEvidenceSummary["capture_policy"]["mode"]>, string> = {
  none: "none",
  metadata_only: "metadata_only",
  redacted: "redacted",
  full: "full",
}

export function capturePolicyRows(summary: OperatorEvidenceSummary | null): EvidenceKvRow[] {
  if (!summary) return []
  const policy = summary.capture_policy
  const rows: EvidenceKvRow[] = [
    {
      label: "Default",
      value: policy.mode ? CAPTURE_MODE_LABELS[policy.mode] : "no organization default set",
      mono: Boolean(policy.mode),
      tone: policy.mode ? "default" : "muted",
    },
    { label: "Agent overrides", value: formatGovernNumber(policy.agent_overrides), mono: true },
    {
      label: "Legal hold",
      value: summary.legal_hold.active
        ? summary.legal_hold.since
          ? `active since ${summary.legal_hold.since}`
          : "active"
        : "inactive",
      tone: summary.legal_hold.active ? "warn" : "default",
    },
  ]
  return rows
}

export function deletionsRows(deletions: OperatorEvidenceDeletions | null): EvidenceKvRow[] {
  if (!deletions) return []
  const tombstones = deletions.tombstones
  return [
    { label: "Forgotten", value: formatGovernNumber(tombstones.events.forgotten), mono: true },
    { label: "Expired", value: formatGovernNumber(tombstones.events.expired), mono: true },
    { label: "Purged", value: formatGovernNumber(tombstones.events.purged), mono: true },
    {
      label: "Pending",
      value: formatGovernNumber(tombstones.pending),
      mono: true,
      tone: tombstones.pending > 0 ? "warn" : "default",
    },
    { label: "Tombstoned memories", value: formatGovernNumber(tombstones.tombstoned_memories), mono: true },
  ]
}
