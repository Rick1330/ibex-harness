import { z } from "zod"

import {
  resolveSurfaceResult,
  type SurfaceDataStatus,
  type SurfaceResolution,
  type SurfaceSource,
} from "@/lib/surface-data"
import type { SurfaceKey } from "~~/shared/operator/surfaces"

/**
 * The proposed-contract half of the Agents pages (boards 25–30, plan D1/D2).
 *
 * `operator.agents.read.v1` is a live surface, but it is a metadata projection:
 * it carries identity, status, provider, model, tags and all-time counters. It
 * carries **no** 24-hour series, no error rate, no latency percentile, no
 * directive text, no capture policy and no tool limits. Those shapes are modelled
 * here as one typed, labelled fixture bundle and handed to the views through the
 * seam with `availability: "preview"`, so the resolution is always reported as
 * `fixture` and every panel that renders it carries "Proposed contract".
 *
 * Two rules keep that honest:
 *
 * - the bundle names **one** agent (`support-concierge`, the board's subject) plus
 *   the organization totals. A view renders a proposed figure for another agent
 *   only with `proposedAgentMismatch` beside it, the same way the session detail
 *   labels a fixture transcript;
 * - a live surface never falls back to this bundle: a failed agents read renders
 *   the error verdict and no rows, so no proposed number is joined to it.
 */

/** The proposed shapes, named so the source label can be printed verbatim. */
export const AGENT_ACTIVITY_CONTRACT = "agent.activity.v1"
export const AGENT_DIRECTIVE_CONTRACT = "agent.directive.v1"
export const AGENT_CONFIGURATION_CONTRACT = "agent.configuration.v1"

export const AgentMetricSeriesSchema = z.object({
  /** 24 hourly points, oldest first. A sparkline, not a chart. */
  sessions: z.array(z.number()),
  errors: z.array(z.number()),
  latency_ms: z.array(z.number()),
})
export type AgentMetricSeries = z.infer<typeof AgentMetricSeriesSchema>

export const AgentActivityRowSchema = z.object({
  sessions_24h: z.number(),
  error_rate_pct: z.number(),
  p95_ms: z.number(),
  sessions_delta: z.string(),
  error_delta: z.string(),
  latency_delta: z.string(),
  spark: AgentMetricSeriesSchema,
})
export type AgentActivityRow = z.infer<typeof AgentActivityRowSchema>

export const AgentAnnotationSchema = z.object({
  at: z.string(),
  kind: z.enum(["directive", "config"]),
  label: z.string(),
})
export type AgentAnnotation = z.infer<typeof AgentAnnotationSchema>

export const AgentVersionSeriesSchema = z.object({
  version: z.string(),
  latency_ms: z.array(z.number()),
})
export type AgentVersionSeries = z.infer<typeof AgentVersionSeriesSchema>

export const AgentOutcomeRowSchema = z.object({
  label: z.string(),
  from: z.string(),
  to: z.string(),
})
export type AgentOutcomeRow = z.infer<typeof AgentOutcomeRowSchema>

export const ProposedAgentActivitySchema = z.object({
  /** The agent the detail fixtures describe. */
  agent_slug: z.string(),
  from: z.string(),
  to: z.string(),
  bucket_minutes: z.number(),
  sessions: z.array(z.number()),
  errors: z.array(z.number()),
  annotations: z.array(AgentAnnotationSchema),
  latency_by_version: z.array(AgentVersionSeriesSchema),
  latency_budget_ms: z.number(),
  sessions_by_version: z.array(z.object({ version: z.string(), sessions: z.number() })),
  memory_writes: z.array(z.number()),
  outcome_compare: z.array(AgentOutcomeRowSchema),
  outcome_versions: z.object({ from: z.string(), to: z.string() }),
  needs_review: z.object({
    quarantined: z.number(),
    never_retrieved: z.number(),
    merged_this_week: z.number(),
  }),
  org_24h: z.object({
    sessions: z.number(),
    sessions_delta: z.string(),
    tokens_label: z.string(),
    tokens_delta: z.string(),
    sessions_spark: z.array(z.number()),
    tokens_spark: z.array(z.number()),
  }),
  agents: z.record(z.string(), AgentActivityRowSchema),
})
export type ProposedAgentActivity = z.infer<typeof ProposedAgentActivitySchema>

export const ProposedAgentDirectiveSchema = z.object({
  directive_id: z.string(),
  agent_slug: z.string(),
  version: z.string(),
  previous_version: z.string(),
  text: z.string(),
  text_captured: z.boolean(),
  injection: z.enum(["full", "pinned", "off"]),
  promoted_at: z.string(),
  source: z.enum(["operator", "agent", "import"]),
  diff: z.array(
    z.object({
      kind: z.enum(["same", "added", "removed"]),
      text: z.string(),
      left: z.number().nullable(),
      right: z.number().nullable(),
    }),
  ),
  added: z.number().int().nonnegative(),
  removed: z.number().int().nonnegative(),
})
export type ProposedAgentDirective = z.infer<typeof ProposedAgentDirectiveSchema>

export const ProposedAgentConfigurationSchema = z.object({
  agent_slug: z.string(),
  temperature: z.string(),
  max_output_tokens: z.string(),
  fallback_model: z.string(),
  extraction: z.string(),
  categories: z.string(),
  recall_budget: z.string(),
  rerank_threshold: z.string(),
  dedup_threshold: z.string(),
  max_memories_per_turn: z.string(),
  redaction: z.string(),
  reveal: z.string(),
  tool_allowlist: z.string(),
  max_turns: z.string(),
  idle_timeout: z.string(),
  retention: z.string(),
})
export type ProposedAgentConfiguration = z.infer<typeof ProposedAgentConfigurationSchema>

const FROM = "2026-11-23T12:00:00Z"
const TO = "2026-11-24T12:00:00Z"
const BUCKETS = 96
const BUCKET_MINUTES = 15

/**
 * A deterministic wave. Fixtures must render identically on the server and in the
 * browser, so nothing here reads a clock or a random source: the same index always
 * produces the same value.
 */
function wave(length: number, base: number, amplitude: number, phase: number, secondary: number): number[] {
  return Array.from({ length }, (_, index) =>
    Math.max(0, Math.round(base + amplitude * Math.sin((index + phase) / 6) + secondary * Math.sin((index + phase) / 2.5))),
  )
}

const SESSIONS = wave(BUCKETS, 29, 20, 2, 6)
const ERRORS = Array.from({ length: BUCKETS }, (_, index) => (index * 7) % 6 === 0 ? 2 : (index * 5) % 11 === 0 ? 1 : 0)

function latencySeries(base: number): number[] {
  return Array.from({ length: BUCKETS }, (_, index) =>
    Math.round(base + 520 * Math.sin(index / 8.5) + 280 * Math.cos(index / 3.2)),
  )
}

function spark(seed: number, base: number, amplitude: number): number[] {
  return Array.from({ length: 24 }, (_, index) =>
    Math.max(0, Math.round(base + amplitude * Math.sin((index + seed) / 3.2) + amplitude * 0.4 * Math.cos((index + seed) / 1.4))),
  )
}

const AGENT_ROWS: Record<string, AgentActivityRow> = {
  "support-concierge": {
    sessions_24h: 1284,
    error_rate_pct: 0.8,
    p95_ms: 3100,
    sessions_delta: "+5%",
    error_delta: "−0.2 pt",
    latency_delta: "−0.3 s",
    spark: {
      sessions: spark(1, 46, 18),
      errors: spark(4, 1.2, 0.8),
      latency_ms: spark(7, 3100, 850),
    },
  },
  "order-triage": {
    sessions_24h: 962,
    error_rate_pct: 0.5,
    p95_ms: 2200,
    sessions_delta: "+2%",
    error_delta: "−0.1 pt",
    latency_delta: "−0.1 s",
    spark: {
      sessions: spark(2, 39, 14),
      errors: spark(5, 0.8, 0.5),
      latency_ms: spark(8, 2200, 620),
    },
  },
  "refund-reviewer": {
    sessions_24h: 411,
    error_rate_pct: 1.4,
    p95_ms: 3900,
    sessions_delta: "−3%",
    error_delta: "+0.4 pt",
    latency_delta: "+0.2 s",
    spark: {
      sessions: spark(3, 17, 8),
      errors: spark(6, 1.9, 1.1),
      latency_ms: spark(9, 3900, 900),
    },
  },
  "billing-helper": {
    sessions_24h: 388,
    error_rate_pct: 0.3,
    p95_ms: 1800,
    sessions_delta: "+1%",
    error_delta: "−0.1 pt",
    latency_delta: "−0.2 s",
    spark: {
      sessions: spark(4, 16, 6),
      errors: spark(7, 0.6, 0.4),
      latency_ms: spark(10, 1800, 420),
    },
  },
  "onboarding-guide": {
    sessions_24h: 305,
    error_rate_pct: 0.9,
    p95_ms: 2600,
    sessions_delta: "+4%",
    error_delta: "+0.1 pt",
    latency_delta: "−0.1 s",
    spark: {
      sessions: spark(5, 12, 5),
      errors: spark(8, 1.0, 0.6),
      latency_ms: spark(11, 2600, 600),
    },
  },
  "catalog-assistant": {
    sessions_24h: 274,
    error_rate_pct: 0,
    p95_ms: 1600,
    sessions_delta: "−1%",
    error_delta: "0 pt",
    latency_delta: "−0.3 s",
    spark: {
      sessions: spark(6, 11, 4),
      errors: spark(9, 0, 0),
      latency_ms: spark(12, 1600, 380),
    },
  },
  "fraud-sentinel": {
    sessions_24h: 120,
    error_rate_pct: 2.1,
    p95_ms: 4400,
    sessions_delta: "−6%",
    error_delta: "+0.7 pt",
    latency_delta: "+0.4 s",
    spark: {
      sessions: spark(7, 5, 3),
      errors: spark(10, 2.6, 1.4),
      latency_ms: spark(13, 4400, 1000),
    },
  },
  "warranty-desk": {
    sessions_24h: 1904,
    error_rate_pct: 0,
    p95_ms: 0,
    sessions_delta: "",
    error_delta: "",
    latency_delta: "",
    spark: {
      sessions: spark(8, 62, 20),
      errors: spark(11, 0, 0),
      latency_ms: spark(14, 0, 0),
    },
  },
}

/**
 * The labelled fixture bundle.
 *
 * Nothing in this object is a tenant record: it is the design board's sample,
 * typed. It is only reachable through `useProposedAgentActivity`, which the seam
 * reports as a fixture.
 */
export const AGENT_ACTIVITY_FIXTURE: ProposedAgentActivity = {
  agent_slug: "support-concierge",
  from: FROM,
  to: TO,
  bucket_minutes: BUCKET_MINUTES,
  sessions: SESSIONS,
  errors: ERRORS,
  annotations: [
    { at: "2026-11-24T09:00:00Z", kind: "directive", label: "directive v4" },
    { at: "2026-11-24T03:00:00Z", kind: "config", label: "model change" },
  ],
  latency_by_version: [
    { version: "v3", latency_ms: latencySeries(3400) },
    { version: "v4", latency_ms: latencySeries(3050) },
  ],
  latency_budget_ms: 4000,
  sessions_by_version: [
    { version: "v4", sessions: 1042 },
    { version: "v3", sessions: 242 },
  ],
  memory_writes: wave(BUCKETS, 6, 4, 5, 2),
  outcome_compare: [
    { label: "Error rate", from: "1.1%", to: "0.8%" },
    { label: "p95 latency", from: "3.4 s", to: "3.1 s" },
    { label: "Avg memories packed", from: "3.4", to: "3.8" },
    { label: "Escalations", from: "4.1%", to: "3.7%" },
    { label: "Abandoned", from: "3.0%", to: "2.6%" },
  ],
  outcome_versions: { from: "v3", to: "v4" },
  needs_review: { quarantined: 6, never_retrieved: 39, merged_this_week: 21 },
  org_24h: {
    sessions: 2931,
    sessions_delta: "+3.8%",
    tokens_label: "28.4M",
    tokens_delta: "+6%",
    sessions_spark: SESSIONS,
    tokens_spark: wave(24, 74, 18, 3, 8),
  },
  agents: AGENT_ROWS,
}

export const AGENT_DIRECTIVE_FIXTURE: ProposedAgentDirective = {
  directive_id: "dir_support_concierge",
  agent_slug: "support-concierge",
  version: "v4",
  previous_version: "v3",
  text: [
    "You are Support Concierge for Helio Commerce.",
    "Always confirm the order number before any refund.",
    "+ Refund to the original payment method unless the customer asks otherwise.",
    "− Offer store credit first.",
    "Escalate chargebacks over $500 to a human reviewer.",
  ].join("\n"),
  text_captured: true,
  injection: "full",
  promoted_at: "2026-11-18T09:00:00Z",
  source: "operator",
  diff: [
    { kind: "same", text: "You are Support Concierge for Helio Commerce.", left: 1, right: 1 },
    { kind: "same", text: "Always confirm the order number before any refund.", left: 2, right: 2 },
    { kind: "added", text: "Refund to the original payment method unless the customer asks otherwise.", left: null, right: 3 },
    { kind: "removed", text: "Offer store credit first.", left: 3, right: null },
    { kind: "added", text: "Escalate chargebacks over $500 to a human reviewer.", left: null, right: 5 },
  ],
  added: 2,
  removed: 1,
}

export const AGENT_CONFIGURATION_FIXTURE: ProposedAgentConfiguration = {
  agent_slug: "support-concierge",
  temperature: "0.2",
  max_output_tokens: "2,048",
  fallback_model: "gpt-4.1-mini",
  extraction: "on · extract_v2 · gpt-4.1-mini",
  categories: "factual, preference, episodic, procedural",
  recall_budget: "4,096 tokens",
  rerank_threshold: "0.60",
  dedup_threshold: "0.88",
  max_memories_per_turn: "5",
  redaction: "email, phone, card number",
  reveal: "audited · reason required",
  tool_allowlist: "lookup_order, reroute_parcel, issue_refund",
  max_turns: "20",
  idle_timeout: "30 min",
  retention: "30 days · erasure on request",
}

function proposed<T>(options: { cacheKey: string; surfaceKey: SurfaceKey; data: T; what: string }): SurfaceResolution<T> {
  // The preview availability makes the resolver synchronous, so this is a
  // hydration-stable resolve rather than a request.
  const asyncData = useAsyncData<SurfaceResolution<T>>(
    `proposed-contract:${options.cacheKey}`,
    () =>
      resolveSurfaceResult<T>({
        surfaceKey: options.surfaceKey,
        availability: "preview",
        readLive: async () => {
          throw new Error(`${options.what} is not part of a served contract yet.`)
        },
        fixture: () => options.data,
      }),
    { immediate: true, server: true, watch: [] },
  )
  return (
    asyncData.data.value ?? {
      status: "fixture",
      data: options.data,
      source: { kind: "fixture", surfaceKey: options.surfaceKey, label: "Preview · fixtures" },
      error: null,
    }
  )
}

export type ProposedAgentBundle<T> = { data: T; status: SurfaceDataStatus; source: SurfaceSource }

/** The proposed 24-hour activity series, resolved once per request. */
export function useProposedAgentActivity(): ProposedAgentBundle<ProposedAgentActivity> {
  const resolution = proposed({
    cacheKey: "agent-activity",
    surfaceKey: "agents",
    data: AGENT_ACTIVITY_FIXTURE,
    what: "Agent activity series",
  })
  return { data: resolution.data ?? AGENT_ACTIVITY_FIXTURE, status: resolution.status, source: resolution.source }
}

/** The proposed directive body and diff, resolved once per request. */
export function useProposedAgentDirective(): ProposedAgentBundle<ProposedAgentDirective> {
  const resolution = proposed({
    cacheKey: "agent-directive",
    surfaceKey: "agents",
    data: AGENT_DIRECTIVE_FIXTURE,
    what: "Directive text",
  })
  return { data: resolution.data ?? AGENT_DIRECTIVE_FIXTURE, status: resolution.status, source: resolution.source }
}

/** The proposed configuration projection, resolved once per request. */
export function useProposedAgentConfiguration(): ProposedAgentBundle<ProposedAgentConfiguration> {
  const resolution = proposed({
    cacheKey: "agent-configuration",
    surfaceKey: "agents",
    data: AGENT_CONFIGURATION_FIXTURE,
    what: "Agent configuration",
  })
  return {
    data: resolution.data ?? AGENT_CONFIGURATION_FIXTURE,
    status: resolution.status,
    source: resolution.source,
  }
}

/* ------------------------------------------------------------------ */
/* Selectors                                                           */
/* ------------------------------------------------------------------ */

/** The per-agent 24-hour figures the proposed contract models, or null. */
export function proposedActivityFor(activity: ProposedAgentActivity, slug: string): AgentActivityRow | null {
  return activity.agents[slug] ?? null
}

/**
 * Whether a proposed contract describes the agent being viewed.
 *
 * Each of the three agent contracts names one agent (`support-concierge`). A tab
 * that rendered one for a different agent would present the board's sample as that
 * agent's telemetry, configuration or directive text. The page asks here and
 * withholds the sample when the slug differs; `null` (no agent read yet) withholds
 * it too, because nothing is known to match.
 */
export function proposedAgentCovers(
  fixture: { agent_slug: string },
  agentSlug: string | null | undefined,
): boolean {
  return Boolean(agentSlug) && fixture.agent_slug === agentSlug
}

/** The proposed activity contract for this agent, or null when it describes another. */
export function proposedActivityForRecord(
  activity: ProposedAgentActivity,
  agentSlug: string | null | undefined,
): ProposedAgentActivity | null {
  return proposedAgentCovers(activity, agentSlug) ? activity : null
}

/** The proposed directive contract for this agent, or null when it describes another. */
export function proposedDirectiveForRecord(
  directive: ProposedAgentDirective,
  agentSlug: string | null | undefined,
): ProposedAgentDirective | null {
  return proposedAgentCovers(directive, agentSlug) ? directive : null
}

/** The proposed configuration contract for this agent, or null when it describes another. */
export function proposedConfigurationForRecord(
  configuration: ProposedAgentConfiguration,
  agentSlug: string | null | undefined,
): ProposedAgentConfiguration | null {
  return proposedAgentCovers(configuration, agentSlug) ? configuration : null
}

/**
 * What to say when the proposed fixture is not this agent's series.
 *
 * The seam already reports the fixture as a fixture; that is a different claim
 * from "this agent's telemetry", so the page states both facts when the slugs
 * differ — the same rule the session detail applies to its transcript.
 */
export function proposedAgentMismatch(activity: ProposedAgentActivity, agentSlug: string): string | null {
  if (activity.agent_slug === agentSlug) return null
  return `No route serves an agent activity series. The 24-hour figures and charts here are the labelled fixture for the proposed ${AGENT_ACTIVITY_CONTRACT} contract (${activity.agent_slug}), not a record of ${agentSlug}.`
}

/** The same statement for the proposed directive text. */
export function proposedDirectiveMismatch(directive: ProposedAgentDirective, agentSlug: string): string | null {
  if (directive.agent_slug === agentSlug) return null
  return `Directive text has no served route. The text and diff are the labelled fixture for the proposed ${AGENT_DIRECTIVE_CONTRACT} contract (${directive.agent_slug}), not this agent's directive.`
}

/** ... and for the proposed configuration projection. */
export function proposedConfigurationMismatch(
  configuration: ProposedAgentConfiguration,
  agentSlug: string,
): string | null {
  if (configuration.agent_slug === agentSlug) return null
  return `Agent configuration has no served route. These values are the labelled fixture for the proposed ${AGENT_CONFIGURATION_CONTRACT} contract (${configuration.agent_slug}), not this agent's configuration.`
}

/**
 * The bucket timestamps of a proposed series, derived from the window and width.
 *
 * The arrays carry values only; the labels are a pure function of the window, so
 * the server and the browser draw the same axis.
 */
export function bucketTimestamps(from: string, bucketMinutes: number, count: number): string[] {
  const start = Date.parse(from)
  if (!Number.isFinite(start)) return []
  const step = bucketMinutes * 60_000
  return Array.from({ length: count }, (_, index) => new Date(start + index * step).toISOString())
}

/** Axis ticks at a fixed share of the window, for a chart with no tick marks. */
export function axisTicks(from: string, to: string, count = 5): string[] {
  const start = Date.parse(from)
  const end = Date.parse(to)
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return []
  return Array.from({ length: count }, (_, index) => {
    const at = start + ((end - start) * index) / (count - 1)
    return new Date(at).toISOString()
  })
}

/** Position of a timestamp inside a window, as a percentage. */
export function positionPercent(at: string, from: string, to: string): number {
  const start = Date.parse(from)
  const end = Date.parse(to)
  const time = Date.parse(at)
  if (![start, end, time].every(Number.isFinite) || end <= start) return 0
  return Math.min(100, Math.max(0, ((time - start) / (end - start)) * 100))
}
