import { z } from "zod"

import { resolveSurfaceResult, type SurfaceDataStatus, type SurfaceResolution, type SurfaceSource } from "@/lib/surface-data"
import { ProposedTimestamp } from "@/lib/v2-contracts"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed half of the Evidence family (plan D1/D2).
 *
 * `operator.evidence.summary.v1` is live but it is a *summary*: it returns
 * counts per delivery state, not one row per outbox event, and no per-store
 * receipt identifiers, no completeness series and no erasure subject. The v2
 * boards draw all three, so they are modelled here as design-only sub-contracts
 * of a live surface and resolved through the seam with `availability: "preview"`.
 *
 * The seam's rule is preserved in both directions: these never resolve as live,
 * and the live Evidence reads never fall back to them. Every consumer renders
 * "Proposed contract" next to the values, and names the contract the real route
 * would carry.
 *
 * This is the only module the Evidence pages import for fixture data.
 */

/** The contract a served per-delivery route would be published under. */
export const PROPOSED_DELIVERIES_CONTRACT = "operator.evidence.deliveries.v1"
/**
 * The contract a served completeness series would be published under.
 *
 * The series has no route. `operator.timeseries.read.v1` exists but enumerates
 * `runs`, `latency` and `sessions` only, so naming it here would claim a metric
 * that route cannot serve; `operator.evidence.summary.v1` is served but reports
 * one window's counts, not buckets. The chip therefore names
 * `operator.platform.history.v1`, the repository's existing name for the
 * timestamped-history route the Console waits on, rather than inventing a third
 * identifier.
 */
export const PROPOSED_COMPLETENESS_CONTRACT = "operator.platform.history.v1"
/** The contract a served erasure detail would be published under. */
export const PROPOSED_ERASURE_DETAIL_CONTRACT = "operator.evidence.erasure.detail.v1"

const ProposedDeliveryState = z.enum(["pending", "in_flight", "delivered", "failed", "poison"])

/** One delivery attempt and the sink's answer to it. */
export const ProposedEvidenceDeliveryAttempt = z.object({
  at: ProposedTimestamp,
  result: z.string().min(1),
})

/** One outbox event, as board 35's outbox table lists it. */
export const ProposedEvidenceDelivery = z.object({
  delivery_id: z.string().min(1),
  run_id: z.string().min(1),
  agent: z.string().min(1),
  destination: z.string().min(1),
  state: ProposedDeliveryState,
  outbox_id: z.string().min(1),
  outbox_seq: z.number().int().nonnegative().nullable(),
  payload_bytes: z.number().int().nonnegative().nullable(),
  attempts: z.array(ProposedEvidenceDeliveryAttempt).max(10),
  last_error: z.string().min(1).nullable(),
  next_attempt_at: ProposedTimestamp.nullable(),
  backoff_seconds: z.number().int().nonnegative().nullable(),
})

export const ProposedEvidenceDeliveries = z.object({
  window: z.object({ from: ProposedTimestamp, to: ProposedTimestamp }),
  sampled: z.boolean(),
  rows: z.array(ProposedEvidenceDelivery),
  total: z.number().int().nonnegative(),
})

export type ProposedEvidenceDelivery = z.infer<typeof ProposedEvidenceDelivery>
export type ProposedEvidenceDeliveries = z.infer<typeof ProposedEvidenceDeliveries>
export type ProposedDeliveryState = z.infer<typeof ProposedDeliveryState>

export const ProposedCompletenessPoint = z.object({
  at: ProposedTimestamp,
  complete: z.number().int().nonnegative(),
  partial: z.number().int().nonnegative(),
})

/** Board 34's "share of runs per 15 min" chart. */
export const ProposedEvidenceCompleteness = z.object({
  bucket: z.string().min(1),
  window: z.object({ from: ProposedTimestamp, to: ProposedTimestamp }),
  points: z.array(ProposedCompletenessPoint),
})

export type ProposedEvidenceCompleteness = z.infer<typeof ProposedEvidenceCompleteness>

/** Board 36's receipt fields the served deletion contract does not carry. */
export const ProposedErasureDetail = z.object({
  job_id: z.string().min(1),
  subject: z.string().min(1),
  requested_by: z.string().min(1),
  session_count: z.number().int().nonnegative(),
  memory_count: z.number().int().nonnegative(),
  vector_count: z.number().int().nonnegative(),
  analytics_rows_pending: z.number().int().nonnegative().nullable(),
  fence_version: z.number().int().positive().nullable(),
})

export type ProposedErasureDetail = z.infer<typeof ProposedErasureDetail>

/* -------------------------------------------------------------------------- */
/* Fixtures                                                                   */
/* -------------------------------------------------------------------------- */

/**
 * Board 35's outbox rows, typed against the proposed contract. Two poisoned
 * rows, two failed, one retrying, three delivered; the errors and destinations
 * are the board's. No real tenant, run or agent id.
 */
export const proposedDeliveriesFixture: ProposedEvidenceDeliveries = {
  window: { from: "2026-11-29T12:00:00Z", to: "2026-11-30T12:00:00Z" },
  sampled: false,
  total: 1184,
  rows: [
    {
      delivery_id: "5e1a7c39",
      run_id: "5e1a7c39",
      agent: "support-concierge",
      destination: "clickhouse.runs",
      state: "poison",
      outbox_id: "ob_91a2f7",
      outbox_seq: 48207,
      payload_bytes: 14540,
      attempts: [
        { at: "2026-11-30T11:48:02Z", result: "schema mismatch: unknown column" },
        { at: "2026-11-30T11:48:12Z", result: "schema mismatch: unknown column" },
        { at: "2026-11-30T11:48:32Z", result: "schema mismatch, moved to poison queue" },
      ],
      last_error: "schema mismatch: unknown column",
      next_attempt_at: null,
      backoff_seconds: null,
    },
    {
      delivery_id: "20f6c1e9",
      run_id: "20f6c1e9",
      agent: "support-concierge",
      destination: "clickhouse.runs",
      state: "poison",
      outbox_id: "ob_91a31c",
      outbox_seq: 48211,
      payload_bytes: 13120,
      attempts: [
        { at: "2026-11-30T11:20:01Z", result: "schema mismatch: unknown column" },
        { at: "2026-11-30T11:20:11Z", result: "schema mismatch: unknown column" },
        { at: "2026-11-30T11:20:31Z", result: "schema mismatch, moved to poison queue" },
      ],
      last_error: "schema mismatch: unknown column",
      next_attempt_at: null,
      backoff_seconds: null,
    },
    {
      delivery_id: "8b2d3f01",
      run_id: "8b2d3f01",
      agent: "billing-assistant",
      destination: "clickhouse.turns",
      state: "failed",
      outbox_id: "ob_91a2e4",
      outbox_seq: 48204,
      payload_bytes: 9870,
      attempts: [
        { at: "2026-11-30T11:12:00Z", result: "timeout after 10 s" },
        { at: "2026-11-30T11:17:00Z", result: "timeout after 10 s" },
      ],
      last_error: "timeout after 10 s",
      next_attempt_at: "2026-11-30T11:27:00Z",
      backoff_seconds: 300,
    },
    {
      delivery_id: "c14a9e70",
      run_id: "c14a9e70",
      agent: "billing-assistant",
      destination: "clickhouse.turns",
      state: "failed",
      outbox_id: "ob_91a2c1",
      outbox_seq: 48201,
      payload_bytes: 11040,
      attempts: [{ at: "2026-11-30T11:09:00Z", result: "connection reset" }],
      last_error: "connection reset",
      next_attempt_at: "2026-11-30T11:14:00Z",
      backoff_seconds: 240,
    },
    {
      delivery_id: "e62f0b18",
      run_id: "e62f0b18",
      agent: "support-concierge",
      destination: "clickhouse.runs",
      state: "failed",
      outbox_id: "ob_91a2a8",
      outbox_seq: 48198,
      payload_bytes: 12010,
      attempts: [{ at: "2026-11-30T11:05:00Z", result: "upstream 503" }],
      last_error: "upstream 503",
      next_attempt_at: "2026-11-30T11:05:08Z",
      backoff_seconds: 8,
    },
    {
      delivery_id: "7c3f9e21",
      run_id: "7c3f9e21",
      agent: "support-concierge",
      destination: "clickhouse.runs",
      state: "delivered",
      outbox_id: "ob_91a2ff",
      outbox_seq: 48213,
      payload_bytes: 15220,
      attempts: [{ at: "2026-11-30T11:46:00Z", result: "delivered" }],
      last_error: null,
      next_attempt_at: null,
      backoff_seconds: null,
    },
    {
      delivery_id: "1b72d0a9",
      run_id: "1b72d0a9",
      agent: "order-triage",
      destination: "clickhouse.runs",
      state: "delivered",
      outbox_id: "ob_91a2f2",
      outbox_seq: 48212,
      payload_bytes: 11880,
      attempts: [{ at: "2026-11-30T11:50:00Z", result: "delivered" }],
      last_error: null,
      next_attempt_at: null,
      backoff_seconds: null,
    },
    {
      delivery_id: "90d4c1b8",
      run_id: "90d4c1b8",
      agent: "order-triage",
      destination: "clickhouse.turns",
      state: "delivered",
      outbox_id: "ob_91a2d0",
      outbox_seq: 48206,
      payload_bytes: 7740,
      attempts: [{ at: "2026-11-30T11:41:00Z", result: "delivered" }],
      last_error: null,
      next_attempt_at: null,
      backoff_seconds: null,
    },
  ],
}

/** The retry policy board 35's detail names: 8 s, then 5 min, then poison. */
export const PROPOSED_BACKOFF_POLICY = {
  schedule: ["8 s", "5 min", "poison"],
  maxAttempts: 3,
  contract: PROPOSED_DELIVERIES_CONTRACT,
} as const

function completenessPoint(at: string, complete: number, partial: number) {
  return { at, complete, partial }
}

/**
 * Board 34's completeness series: 30 buckets of 15 minutes, with the board's
 * degraded stretch around 03:00 UTC where the partial share rises.
 */
export const proposedCompletenessFixture: ProposedEvidenceCompleteness = {
  bucket: "15m",
  window: { from: "2026-11-29T12:00:00Z", to: "2026-11-30T12:00:00Z" },
  points: Array.from({ length: 30 }, (_, index) => {
    const minutes = index * 15
    const at = new Date(Date.parse("2026-11-30T03:00:00Z") + minutes * 60_000).toISOString()
    const degraded = index >= 19 && index <= 21
    return completenessPoint(at, degraded ? 74 : 96 + (index % 4), degraded ? 22 : 3 + (index % 3))
  }),
}

/**
 * The proposed erasure detail, keyed by the served job id it would be joined to.
 * A job that has no entry is reported as absent, not reconstructed.
 */
export const proposedErasureDetailsFixture: ProposedErasureDetail[] = [
  {
    job_id: "7a31c0d4-6b52-4f18-9d0e-2a4c5b6d7e8f",
    subject: "u_22be…c4",
    requested_by: "owner · privacy request",
    session_count: 3,
    memory_count: 14,
    vector_count: 14,
    analytics_rows_pending: 212,
    fence_version: 4,
  },
]

/* -------------------------------------------------------------------------- */
/* Seam                                                                       */
/* -------------------------------------------------------------------------- */

type ProposedResolution<T> = {
  data: T
  status: SurfaceDataStatus
  source: SurfaceSource
}

/**
 * Resolve a proposed read once per request.
 *
 * `useAsyncData` needs one value per key, and the resolver is synchronous for a
 * preview availability, so this is a hydration-stable resolve, not a fetch. The
 * seam is asked for `availability: "preview"` explicitly, which is the only
 * thing that makes it return a labelled fixture instead of reading live.
 */
function proposed<T>(options: { cacheKey: string; surfaceKey: SurfaceKey; fixture: T; what: string }): ProposedResolution<T> {
  const resolved = useAsyncData<SurfaceResolution<T>>(
    `proposed-contract:${options.cacheKey}`,
    () =>
      resolveSurfaceResult<T>({
        surfaceKey: options.surfaceKey,
        availability: "preview",
        readLive: async () => {
          throw new Error(`${options.what} is not part of a served contract yet.`)
        },
        fixture: () => options.fixture,
      }),
    { immediate: true, server: true, watch: [] },
  )
  const resolution: SurfaceResolution<T> = resolved.data.value ?? {
    status: "fixture",
    data: options.fixture,
    source: { kind: "fixture", surfaceKey: options.surfaceKey, label: "Preview · fixtures" },
    error: null,
  }
  return {
    data: resolution.data ?? options.fixture,
    status: resolution.status,
    source: resolution.source,
  }
}

/** The proposed per-delivery rows (board 35). */
export function useProposedDeliveries(): ProposedResolution<ProposedEvidenceDeliveries> {
  return proposed({
    cacheKey: "evidence-deliveries",
    surfaceKey: "evidence",
    fixture: proposedDeliveriesFixture,
    what: "Per-delivery rows",
  })
}

/** The proposed completeness series (board 34). */
export function useProposedCompleteness(): ProposedResolution<ProposedEvidenceCompleteness> {
  return proposed({
    cacheKey: "evidence-completeness",
    surfaceKey: "evidence",
    fixture: proposedCompletenessFixture,
    what: "Capture completeness over time",
  })
}

/** The proposed erasure detail (board 36). */
export function useProposedErasureDetails(): ProposedResolution<ProposedErasureDetail[]> {
  return proposed({
    cacheKey: "evidence-erasure-details",
    surfaceKey: "evidence",
    fixture: proposedErasureDetailsFixture,
    what: "Erasure subject and scope",
  })
}

export function erasureDetailFor(details: ProposedErasureDetail[], jobId: string): ProposedErasureDetail | null {
  return details.find((detail) => detail.job_id === jobId) ?? null
}

/** Parse the proposed fixtures against their schemas; exported for the tests. */
export function parseProposedEvidenceFixtures(): {
  deliveries: ProposedEvidenceDeliveries
  completeness: ProposedEvidenceCompleteness
  erasureDetails: ProposedErasureDetail[]
} {
  return {
    deliveries: ProposedEvidenceDeliveries.parse(proposedDeliveriesFixture),
    completeness: ProposedEvidenceCompleteness.parse(proposedCompletenessFixture),
    erasureDetails: z.array(ProposedErasureDetail).parse(proposedErasureDetailsFixture),
  }
}
