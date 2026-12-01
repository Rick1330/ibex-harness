import { useSurfaceData, type SurfaceData } from "@/lib/surface-data"
import { BUDGET_RESERVATIONS_CONTRACT } from "@/lib/budget-preview"
import type { BudgetWindow } from "@/lib/budget-preview"

/**
 * The Budgets surface, board 43.
 *
 * `operator.budgets.reservations.v1` is the intended contract, and it is
 * design-only: `shared/operator/surfaces.ts` marks `/budgets` as a platform-tier
 * preview with no served route. Nothing here is fetched. The fixture is labelled,
 * the page renders `Preview · fixtures` at panel level, and the surface banner in
 * the layout announces the same thing before the first figure.
 *
 * The fixture is board-shaped: five agent scopes per window, the committed and
 * held amounts the percentages derive from, and a 24-hour burn series for the
 * scope nearest its limit. Percentages are derived from the amounts rather than
 * stored, because the board's own rows do not reconcile (86% of a $1,600 limit is
 * not $1,204). Deriving keeps every figure on the page consistent with the two
 * numbers it is computed from.
 */

export const BUDGETS_SURFACE_KEY = "budgets" as const

export type BudgetAgentRow = {
  id: string
  agent: string
  /** Single-letter avatar, as the board renders it. */
  initial: string
  period: string
  /** Settled spend for the period. */
  committedUsd: number
  /** Holds in flight that have not settled. */
  reservedUsd: number
  /** The ceiling the scope is measured against. */
  limitUsd: number
}

export type BudgetWindowData = {
  label: string
  agents: BudgetAgentRow[]
}

export type BudgetBurn = {
  agent: string
  /** Spend per hour for the last 24 hours, oldest first. */
  seriesUsdPerHour: number[]
  /** The hourly spend that would consume the limit exactly over the window. */
  paceUsdPerHour: number
  windowStart: string
  windowEnd: string
}

export type BudgetSurface = {
  current: BudgetWindowData
  previous: BudgetWindowData
  burn: BudgetBurn
  observedAt: string
}

/** Shape of the board's chart, downsampled from its 96 quarter-hour points to 24 hours. */
const SUPPORT_BURN_HOURLY = [
  44.7, 45.3, 46.5, 44.8, 42.6, 41.0, 39.3, 39.8, 41.1, 43.4, 44.1, 44.5, 44.7, 44.2, 41.8, 40.7, 38.2,
  40.0, 42.3, 43.8, 46.0, 45.7, 45.0, 41.4,
]

function agentRow(
  id: string,
  agent: string,
  initial: string,
  period: string,
  committedUsd: number,
  reservedUsd: number,
  limitUsd: number,
): BudgetAgentRow {
  return { id, agent, initial, period, committedUsd, reservedUsd, limitUsd }
}

export const BUDGET_FIXTURE: BudgetSurface = {
  current: {
    label: "Nov 2026",
    agents: [
      agentRow("bud_support_concierge", "Support Concierge", "S", "Nov 2026", 1204, 172, 1600),
      agentRow("bud_order_triage", "Order Triage", "O", "Nov 2026", 412, 76, 800),
      agentRow("bud_refund_reviewer", "Refund Reviewer", "R", "Nov 2026", 318, 78, 900),
      agentRow("bud_billing_helper", "Billing Helper", "B", "Nov 2026", 521, 31, 600),
      agentRow("bud_onboarding_guide", "Onboarding Guide", "O", "Nov 2026", 96, 19, 500),
    ],
  },
  previous: {
    label: "Oct 2026",
    // A closed window: everything has settled, so nothing is held.
    agents: [
      agentRow("bud_support_concierge", "Support Concierge", "S", "Oct 2026", 988, 0, 1600),
      agentRow("bud_order_triage", "Order Triage", "O", "Oct 2026", 331, 0, 800),
      agentRow("bud_refund_reviewer", "Refund Reviewer", "R", "Oct 2026", 240, 0, 900),
      agentRow("bud_billing_helper", "Billing Helper", "B", "Oct 2026", 402, 0, 600),
      agentRow("bud_onboarding_guide", "Onboarding Guide", "O", "Oct 2026", 61, 0, 500),
    ],
  },
  burn: {
    agent: "Support Concierge",
    seriesUsdPerHour: SUPPORT_BURN_HOURLY,
    // 1,600 / (30 days × 24 h). The pace line sits near the floor of a 0–55 $/h
    // scale, which is the point: every hour of the plot is above pace.
    paceUsdPerHour: 2.22,
    windowStart: "2026-11-01T09:00:00Z",
    windowEnd: "2026-11-02T09:00:00Z",
  },
  observedAt: "2026-11-02T09:00:00Z",
}

/**
 * The read a served route would perform.
 *
 * No route is served, so this throws instead of returning anything. The seam never
 * calls it while the registry says `preview`; it exists so that a future live read
 * has one place to land and so the failure path is a real function, not a stub that
 * silently succeeds.
 */
export async function readLiveBudgetSurface(): Promise<BudgetSurface> {
  throw new Error(
    `${BUDGET_RESERVATIONS_CONTRACT} is design-only: no operator route is served for budget reservations.`,
  )
}

export function useBudgetSurface(): SurfaceData<BudgetSurface> {
  return useSurfaceData<BudgetSurface>({
    surfaceKey: BUDGETS_SURFACE_KEY,
    readLive: readLiveBudgetSurface,
    fixture: BUDGET_FIXTURE,
  })
}

/** One window of the fixture, chosen by the URL's `window` value. */
export function budgetWindowData(surface: BudgetSurface, window: BudgetWindow): BudgetWindowData {
  return window === "previous" ? surface.previous : surface.current
}

export { BUDGET_RESERVATIONS_CONTRACT }
