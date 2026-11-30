import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"
import type { AnalyticsRange } from "@/lib/analytics-preview"

/**
 * The Analytics surface, board 44.
 *
 * `operator.analytics.usage.v1` is the intended contract and `shared/operator/surfaces.ts`
 * records `/analytics` as a platform-tier preview with no served route, so nothing
 * is fetched here. Analytics would be a ClickHouse-backed projection even when it
 * is served, and a projection can show a trend; it cannot certify billing, deletion,
 * or audit completeness. The About disclosure says so.
 *
 * Two windows are modelled, because the board mixes them:
 * - the KPI row covers the selected range (7 / 14 / 30 days);
 * - both charts plot the last 24 hours, which is what their axis labels say.
 * Every panel states its own window, so neither figure is read against the wrong
 * one.
 *
 * The four agent scopes are the fixture's breakdown. The KPI totals cover every
 * scope, so the rows do not sum to them, and the About disclosure says that rather
 * than implying the table is the organization total.
 */

export const ANALYTICS_SURFACE_KEY = "analytics" as const
export const ANALYTICS_USAGE_CONTRACT = "operator.analytics.usage.v1"

export type AnalyticsRangeTotals = {
  spendUsd: number
  tokens: number
  p95Ms: number
  sessions: number
  memorySharePercent: number
  deltas: {
    spendPercent: number
    tokensPercent: number
    /** Seconds of change in p95; negative is faster. */
    latencySeconds: number
    /** Percentage points of change in the memory share of the prompt. */
    memoryPoints: number
  }
}

export type AnalyticsHourPoint = {
  hour: string
  /** Tokens in millions for the hour, which is the board's axis unit. */
  inputTokensM: number
  outputTokensM: number
  p50Ms: number
  p95Ms: number
}

export type AnalyticsAgentRow = {
  id: string
  agent: string
  initial: string
  sessions: number
  tokens: number
  spendUsd: number
  p95Ms: number
}

export type AnalyticsSurface = {
  ranges: Record<AnalyticsRange, AnalyticsRangeTotals>
  hours: AnalyticsHourPoint[]
  agents: AnalyticsAgentRow[]
  observedAt: string
}

const HOURS = [
  "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00",
  "17:00", "18:00", "19:00", "20:00", "21:00", "22:00", "23:00", "00:00",
  "01:00", "02:00", "03:00", "04:00", "05:00", "06:00", "07:00", "08:00",
]

const INPUT_TOKENS_M = [
  12.4, 13.1, 14.8, 16.2, 15.4, 14.1, 12.9, 11.6, 10.8, 9.7, 8.9, 8.2, 7.6, 8.1, 9.3, 11.0, 12.8, 14.5,
  16.1, 17.4, 16.8, 15.2, 13.9, 12.6,
]

const OUTPUT_TOKENS_M = [
  3.9, 4.2, 4.8, 5.3, 5.0, 4.6, 4.2, 3.8, 3.5, 3.1, 2.9, 2.6, 2.4, 2.6, 3.0, 3.6, 4.1, 4.7, 5.2, 5.6,
  5.4, 4.9, 4.5, 4.1,
]

const P50_MS = [
  720, 760, 810, 880, 840, 790, 730, 690, 650, 620, 600, 590, 580, 600, 630, 680, 730, 790, 850, 910, 870,
  810, 760, 730,
]

const P95_MS = [
  3020, 3110, 3200, 3280, 3240, 3160, 3080, 3000, 2940, 2900, 2880, 2860, 2850, 2870, 2910, 2980, 3050,
  3140, 3220, 3300, 3260, 3170, 3080, 3030,
]

export const ANALYTICS_FIXTURE: AnalyticsSurface = {
  ranges: {
    "30d": {
      spendUsd: 2551,
      tokens: 31_000_000,
      p95Ms: 3100,
      sessions: 13426,
      memorySharePercent: 18,
      deltas: { spendPercent: 6, tokensPercent: 4, latencySeconds: -0.3, memoryPoints: 2 },
    },
    "14d": {
      spendUsd: 1190,
      tokens: 14_480_000,
      p95Ms: 3200,
      sessions: 6263,
      memorySharePercent: 17,
      deltas: { spendPercent: 3, tokensPercent: 2, latencySeconds: -0.1, memoryPoints: 1 },
    },
    "7d": {
      spendUsd: 595,
      tokens: 7_240_000,
      p95Ms: 3040,
      sessions: 3132,
      memorySharePercent: 16,
      deltas: { spendPercent: 1, tokensPercent: -1, latencySeconds: -0.4, memoryPoints: 1 },
    },
  },
  hours: HOURS.map((hour, index) => ({
    hour,
    inputTokensM: INPUT_TOKENS_M[index]!,
    outputTokensM: OUTPUT_TOKENS_M[index]!,
    p50Ms: P50_MS[index]!,
    p95Ms: P95_MS[index]!,
  })),
  agents: [
    { id: "ag_support_concierge", agent: "Support Concierge", initial: "S", sessions: 1284, tokens: 14_200_000, spendUsd: 1204, p95Ms: 3100 },
    { id: "ag_order_triage", agent: "Order Triage", initial: "O", sessions: 962, tokens: 9_100_000, spendUsd: 412, p95Ms: 2200 },
    { id: "ag_refund_reviewer", agent: "Refund Reviewer", initial: "R", sessions: 411, tokens: 5_800_000, spendUsd: 318, p95Ms: 3900 },
    { id: "ag_billing_helper", agent: "Billing Helper", initial: "B", sessions: 388, tokens: 3_200_000, spendUsd: 521, p95Ms: 1800 },
  ],
  observedAt: "2026-11-02T09:00:00Z",
}

/**
 * The read a served route would perform. No route is served, so it throws; the
 * seam never calls it while the registry says `preview`.
 */
export async function readLiveAnalyticsSurface(): Promise<AnalyticsSurface> {
  throw new Error(`${ANALYTICS_USAGE_CONTRACT} is design-only: no operator route is served for usage analytics.`)
}

export function useAnalyticsSurface(): SurfaceData<AnalyticsSurface> {
  return useSurfaceData<AnalyticsSurface>({
    surfaceKey: ANALYTICS_SURFACE_KEY,
    readLive: readLiveAnalyticsSurface,
    fixture: ANALYTICS_FIXTURE,
  })
}
