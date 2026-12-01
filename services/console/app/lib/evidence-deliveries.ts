import { formatGovernNumber } from "@/lib/govern-format"
import { DELIVERY_MEANING, unsettledDelivery } from "@/lib/evidence-summary"
import type { EvidenceRange, OperatorEvidenceSummary } from "~~/shared/operator/contracts"
import { EVIDENCE_RANGES, EVIDENCE_RANGE_LABELS } from "~~/shared/operator/evidence-query"
import type { ProposedDeliveryState, ProposedEvidenceDelivery } from "@/lib/evidence-content"

/**
 * View model for `/evidence/deliveries` (board 35).
 *
 * The live half is `operator.evidence.summary.v1`: the KPI row and the delivery
 * chain are counts that contract returns. The per-delivery rows, their attempt
 * history and the retry schedule are not served, so they come from the proposed
 * contract in `evidence-content.ts` and are labelled wherever they render.
 *
 * The URL carries the window, the state filter and a local text filter. Nothing
 * is sent upstream except `range`, because the summary accepts nothing else.
 */

export const DELIVERY_STATES = ["pending", "in_flight", "failed", "poison", "delivered"] as const

/** The state filter the URL carries: one state, or one named set. */
export const DELIVERY_FILTERS = ["all", "needs_action", "pending", "in_flight", "failed", "poison", "delivered"] as const
export type DeliveryFilter = (typeof DELIVERY_FILTERS)[number]

export const DELIVERY_FILTER_LABELS: Record<DeliveryFilter, string> = {
  all: "Everything",
  needs_action: "Needs action",
  pending: "Pending",
  in_flight: "In flight",
  failed: "Retrying",
  poison: "Dead-lettered",
  delivered: "Delivered",
}

const FILTER_MATCHES: Record<DeliveryFilter, ProposedDeliveryState[] | null> = {
  all: null,
  needs_action: ["failed", "poison"],
  pending: ["pending"],
  in_flight: ["in_flight"],
  failed: ["failed"],
  poison: ["poison"],
  delivered: ["delivered"],
}

export const DELIVERY_STATE_LABELS: Record<ProposedDeliveryState, string> = {
  pending: "Pending",
  in_flight: "In flight",
  failed: "Retrying",
  poison: "Dead-lettered",
  delivered: "Delivered",
}

export type DeliveryRowTone = "ok" | "warn" | "crit" | "neutral"

export const DELIVERY_STATE_TONE: Record<ProposedDeliveryState, DeliveryRowTone> = {
  pending: "warn",
  in_flight: "neutral",
  failed: "warn",
  poison: "crit",
  delivered: "ok",
}

/** The board's row vocabulary, with the contract's meaning beside it. */
export const DELIVERY_STATE_MEANING: Record<ProposedDeliveryState, string> = {
  pending: DELIVERY_MEANING.pending,
  in_flight: DELIVERY_MEANING.in_flight,
  failed: DELIVERY_MEANING.failed,
  poison: DELIVERY_MEANING.poison,
  delivered: DELIVERY_MEANING.delivered,
}

export type DeliveriesViewState = {
  range: EvidenceRange
  /** Which delivery state (or named set) the table shows. */
  state: DeliveryFilter
  q: string
}

export const DELIVERIES_VIEW_DEFAULT: DeliveriesViewState = { range: "24h", state: "needs_action", q: "" }

const MAX_QUERY_LENGTH = 240
const RANGES = new Set<string>(EVIDENCE_RANGES)
const FILTERS = new Set<string>(DELIVERY_FILTERS)

function firstValue(value: unknown): string {
  if (Array.isArray(value)) return typeof value[0] === "string" ? value[0] : ""
  return typeof value === "string" ? value : ""
}

/** Why a hand-edited link is not a state this page can reproduce, or null. */
export function deliveriesUnacceptableReason(query: Record<string, unknown>): string | null {
  for (const key of Object.keys(query)) {
    if (key !== "range" && key !== "state" && key !== "q") return `unknown field “${key}”`
  }
  const range = firstValue(query.range)
  if (range && !RANGES.has(range)) return `unknown range “${range}”`
  const state = firstValue(query.state)
  if (state && !FILTERS.has(state)) return `unknown delivery state “${state}”`
  const q = firstValue(query.q)
  if (q.length > MAX_QUERY_LENGTH) return "the query is longer than 240 characters"
  return null
}

export function parseDeliveriesView(query: Record<string, unknown>, strict = false): DeliveriesViewState {
  const reason = deliveriesUnacceptableReason(query)
  if (strict && reason) throw new Error(reason)
  const range = firstValue(query.range)
  const state = firstValue(query.state)
  return {
    range: RANGES.has(range) ? (range as EvidenceRange) : DELIVERIES_VIEW_DEFAULT.range,
    state: FILTERS.has(state) ? (state as DeliveryFilter) : DELIVERIES_VIEW_DEFAULT.state,
    q: firstValue(query.q).trim().slice(0, MAX_QUERY_LENGTH),
  }
}

export function serializeDeliveriesView(state: DeliveriesViewState): URLSearchParams {
  const params = new URLSearchParams()
  params.set("range", state.range)
  if (state.state !== DELIVERIES_VIEW_DEFAULT.state) params.set("state", state.state)
  if (state.q) params.set("q", state.q)
  return params
}

export function deliveriesViewQueryString(state: DeliveriesViewState): string {
  return serializeDeliveriesView(state).toString()
}

export function deliveriesRangeLabel(range: EvidenceRange): string {
  return EVIDENCE_RANGE_LABELS[range]
}

/* -------------------------------------------------------------------------- */
/* Figures                                                                    */
/* -------------------------------------------------------------------------- */

export type DeliveriesKpi = {
  id: "pending" | "in_flight" | "failed" | "poison" | "delivered"
  label: string
  value: string
  helper: string
  tone?: "neutral" | "ok" | "warn" | "crit"
}

/**
 * Board 35's KPI row, from the five delivery states the contract returns.
 *
 * The board's fourth figure is "Poisoned · need action"; the contract calls that
 * state `poison`, and the row keeps the contract's word with the board's
 * emphasis. No figure is the difference of two others.
 */
export function deliveriesKpis(summary: OperatorEvidenceSummary | null): DeliveriesKpi[] {
  if (!summary) return []
  const delivery = summary.delivery
  return [
    {
      id: "pending",
      label: "Pending",
      value: formatGovernNumber(delivery.pending),
      helper: "queued, not claimed",
    },
    {
      id: "in_flight",
      label: "In flight",
      value: formatGovernNumber(delivery.in_flight),
      helper: "claimed, not acknowledged",
    },
    {
      id: "failed",
      label: "Retrying",
      value: formatGovernNumber(delivery.failed),
      helper: "attempt failed · relay retries",
      tone: delivery.failed > 0 ? "warn" : "neutral",
    },
    {
      id: "poison",
      label: "Dead-lettered",
      value: formatGovernNumber(delivery.poison),
      helper: "poison state · needs a person",
      tone: delivery.poison > 0 ? "crit" : "neutral",
    },
    {
      id: "delivered",
      label: "Delivered",
      value: formatGovernNumber(delivery.delivered),
      helper: `${EVIDENCE_RANGE_LABELS[summary.range]} window`,
      tone: "ok",
    },
  ]
}

export type DeliveriesVerdict = { tone: "healthy" | "attention" | "unknown"; title: string; body: string }

export function deliveriesVerdict(input: {
  summary: OperatorEvidenceSummary | null
  loading: boolean
  authIssue: boolean
  failed: boolean
}): DeliveriesVerdict {
  if (input.loading) {
    return { tone: "unknown", title: "Reading the delivery counts", body: "Asking the operator API for the selected window." }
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
      title: "Delivery counts unavailable",
      body: "The upstream read failed. No counts are inferred and no per-delivery rows are claimed.",
    }
  }
  const delivery = input.summary.delivery
  const unsettled = unsettledDelivery(delivery)
  if (unsettled === 0) {
    return {
      tone: "healthy",
      title: "Every outbox event in this window settled.",
      body: `${formatGovernNumber(delivery.delivered)} events were delivered and none is waiting, retrying or dead-lettered.`,
    }
  }
  const parts = [
    `${formatGovernNumber(delivery.pending)} pending, ${formatGovernNumber(delivery.in_flight)} in flight, ${formatGovernNumber(delivery.failed)} retrying and ${formatGovernNumber(delivery.poison)} dead-lettered.`,
  ]
  if (delivery.poison > 0) parts.push("A dead-lettered event is not retried; it needs a person to decide.")
  if (input.summary.oldest_unsettled_at) parts.push(`The oldest unsettled event is from ${input.summary.oldest_unsettled_at}.`)
  return { tone: "attention", title: `${formatGovernNumber(unsettled)} deliveries did not settle.`, body: parts.join(" ") }
}

/* -------------------------------------------------------------------------- */
/* Rows                                                                       */
/* -------------------------------------------------------------------------- */

export type DeliveryRow = {
  id: string
  runId: string
  agent: string
  destination: string
  state: ProposedDeliveryState
  stateLabel: string
  tone: DeliveryRowTone
  attemptCount: number
  /** The recorded attempts, oldest first, each with the sink's answer. */
  attempts: Array<{ at: string; result: string }>
  lastError: string | null
  lastAttemptAt: string | null
  nextAttemptAt: string | null
  backoffSeconds: number | null
  payloadBytes: number | null
  outboxId: string
  outboxSeq: number | null
}

/** Newest attempt first; the board's "When" column is the last attempt. */
function lastAttempt(row: ProposedEvidenceDelivery): { at: string | null; result: string | null } {
  const attempt = row.attempts[row.attempts.length - 1]
  return { at: attempt?.at ?? null, result: attempt?.result ?? null }
}

export function toDeliveryRow(row: ProposedEvidenceDelivery): DeliveryRow {
  const last = lastAttempt(row)
  return {
    id: row.delivery_id,
    runId: row.run_id,
    agent: row.agent,
    destination: row.destination,
    state: row.state,
    stateLabel: DELIVERY_STATE_LABELS[row.state],
    tone: DELIVERY_STATE_TONE[row.state],
    attemptCount: row.attempts.length,
    attempts: row.attempts.map((attempt) => ({ at: attempt.at, result: attempt.result })),
    lastError: row.last_error ?? (row.state === "delivered" ? null : last.result),
    lastAttemptAt: last.at,
    nextAttemptAt: row.next_attempt_at,
    backoffSeconds: row.backoff_seconds,
    payloadBytes: row.payload_bytes,
    outboxId: row.outbox_id,
    outboxSeq: row.outbox_seq,
  }
}

export function toDeliveryRows(rows: ProposedEvidenceDelivery[]): DeliveryRow[] {
  return rows.map(toDeliveryRow)
}

function rowMatchesQuery(row: DeliveryRow, needle: string): boolean {
  if (!needle) return true
  return [row.runId, row.destination, row.agent, row.lastError ?? "", row.stateLabel]
    .join(" ")
    .toLowerCase()
    .includes(needle)
}

export function filterDeliveryRows(rows: DeliveryRow[], state: DeliveriesViewState): DeliveryRow[] {
  const needle = state.q.trim().toLowerCase()
  const allowed = FILTER_MATCHES[state.state]
  return rows.filter((row) => {
    if (allowed && !allowed.includes(row.state)) return false
    return rowMatchesQuery(row, needle)
  })
}

/** Rows whose retries were exhausted: the dead-letter view the board asks for. */
export function deadLetterRows(rows: DeliveryRow[]): DeliveryRow[] {
  return rows.filter((row) => row.state === "poison")
}

export type DeliveryFacet = { field: string; label: string; values: Array<{ value: string; label: string; count: number; selected: boolean }> }

/** Facets over the proposed rows: state and destination, the two the board filters by. */
export function deliveryFacets(rows: DeliveryRow[], state: Pick<DeliveriesViewState, "state">): DeliveryFacet[] {
  const count = (matches: (row: DeliveryRow) => boolean): number => rows.filter(matches).length
  const selectedStates = FILTER_MATCHES[state.state]
  const states = DELIVERY_STATES.map((key) => ({
    value: key,
    label: DELIVERY_STATE_LABELS[key],
    count: count((row) => row.state === key),
    selected: selectedStates ? selectedStates.includes(key) : false,
  })).filter((entry) => entry.count > 0)

  const destinations = [...new Set(rows.map((row) => row.destination))].sort()
  return [
    { field: "state", label: "State", values: states },
    {
      field: "destination",
      label: "Destination",
      values: destinations.map((destination) => ({
        value: destination,
        label: destination,
        count: count((row) => row.destination === destination),
        selected: false,
      })),
    },
  ]
}

/** "8 s" / "5 min" / null, for the retry column and the detail panel. */
export function formatBackoff(seconds: number | null): string | null {
  if (seconds === null) return null
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.round(seconds / 60)
  return `${minutes} min`
}
