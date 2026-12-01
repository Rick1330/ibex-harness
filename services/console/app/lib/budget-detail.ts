import type { BudgetAgentRow, BudgetBurn } from "@/lib/budget-content"
import type { BudgetListState } from "@/lib/govern-query"

/**
 * Presentation helpers for board 43.
 *
 * Pure functions only: given fixture rows they return the strings and states the
 * table renders. That keeps the derivation testable without a DOM and keeps the
 * component free of arithmetic, which is where a percentage and the dollars under
 * it can silently disagree.
 */

export type BudgetState = "ok" | "near_limit" | "over_limit"

export const BUDGET_STATE_LABELS: Record<BudgetState, string> = {
  ok: "ok",
  near_limit: "near limit",
  over_limit: "over limit",
}

export const BUDGET_STATE_TONES: Record<BudgetState, "ok" | "warn" | "crit"> = {
  ok: "ok",
  near_limit: "warn",
  over_limit: "crit",
}

/** The board's threshold: a scope at or above 85% of its ceiling is "near limit". */
export const BUDGET_NEAR_LIMIT_PERCENT = 85

export function budgetUsd(value: number): string {
  return `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
}

/** A rate, not an amount: the pace needs its cents to be readable at all. */
export function budgetUsdRate(value: number): string {
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** Share of the ceiling consumed by settled spend plus open holds. */
export function budgetUsedPercent(row: BudgetAgentRow): number {
  if (row.limitUsd <= 0) return 0
  return ((row.committedUsd + row.reservedUsd) / row.limitUsd) * 100
}

export function budgetState(row: BudgetAgentRow): BudgetState {
  const used = budgetUsedPercent(row)
  if (used >= 100) return "over_limit"
  if (used >= BUDGET_NEAR_LIMIT_PERCENT) return "near_limit"
  return "ok"
}

export function budgetHeadroomUsd(row: BudgetAgentRow): number {
  return Math.max(0, row.limitUsd - row.committedUsd - row.reservedUsd)
}

export type BudgetRowView = {
  id: string
  agent: string
  initial: string
  period: string
  usedPercent: number
  usedLabel: string
  committedLabel: string
  reservedLabel: string
  limitLabel: string
  headroomLabel: string
  state: BudgetState
  stateLabel: string
  stateTone: "ok" | "warn" | "crit"
  /** True only when the scope is at or past its ceiling. */
  overBudget: boolean
}

export function budgetRowView(row: BudgetAgentRow): BudgetRowView {
  const state = budgetState(row)
  const used = budgetUsedPercent(row)
  return {
    id: row.id,
    agent: row.agent,
    initial: row.initial,
    period: row.period,
    usedPercent: used,
    usedLabel: `${Math.round(used)}%`,
    committedLabel: budgetUsd(row.committedUsd),
    reservedLabel: budgetUsd(row.reservedUsd),
    limitLabel: budgetUsd(row.limitUsd),
    headroomLabel: budgetUsd(budgetHeadroomUsd(row)),
    state,
    stateLabel: BUDGET_STATE_LABELS[state],
    stateTone: BUDGET_STATE_TONES[state],
    overBudget: state === "over_limit",
  }
}

export function budgetRowViews(rows: BudgetAgentRow[]): BudgetRowView[] {
  return rows.map(budgetRowView)
}

/**
 * The amount each right-aligned column renders.
 *
 * `Reserved` is the open holds, `Limit` the ceiling, and the settled spend is a
 * third figure that belongs under `Used` only. Reading each column through its own
 * field keeps a heading and the number beneath it from being two different things.
 */
export const BUDGET_AMOUNT_CELLS: Record<"reserved" | "limit", (row: BudgetRowView) => string> = {
  reserved: (row) => row.reservedLabel,
  limit: (row) => row.limitLabel,
}

/**
 * The state after the reader empties the query bar.
 *
 * The bar emits `empty` rather than an empty `submit`, so a page that handled only
 * `submit` kept the old filter after its text was deleted.
 */
export function clearedBudgetQuery(state: BudgetListState): BudgetListState {
  return { ...state, q: "" }
}

export function budgetTotals(rows: BudgetAgentRow[]) {
  const limit = rows.reduce((sum, row) => sum + row.limitUsd, 0)
  const committed = rows.reduce((sum, row) => sum + row.committedUsd, 0)
  const reserved = rows.reduce((sum, row) => sum + row.reservedUsd, 0)
  return {
    limit,
    committed,
    reserved,
    headroom: Math.max(0, limit - committed - reserved),
    agents: rows.length,
    nearLimit: rows.filter((row) => budgetState(row) === "near_limit").length,
    overLimit: rows.filter((row) => budgetState(row) === "over_limit").length,
  }
}

/** Free-text filter over the agent name and the period label. */
export function filterBudgetRows(rows: BudgetAgentRow[], q: string): BudgetAgentRow[] {
  const needle = q.trim().toLowerCase()
  if (!needle) return rows
  return rows.filter((row) => `${row.agent} ${row.period} ${row.id}`.toLowerCase().includes(needle))
}

/** The board's five axis marks: 55, 41, 27, 14, 0 dollars per hour. */
export const BUDGET_BURN_Y_TICKS = [
  { value: 55, label: "55" },
  { value: 41, label: "41" },
  { value: 27, label: "27" },
  { value: 14, label: "14" },
  { value: 0, label: "0" },
]

/** Every six hours across a 24-hour window, ending where it starts. */
export const BUDGET_BURN_X_TICKS = ["09:00", "15:00", "21:00", "03:00", "09:00"]

export function budgetBurnLabel(burn: BudgetBurn): string {
  const peak = Math.max(...burn.seriesUsdPerHour)
  return `Burn rate for ${burn.agent} over 24 hours: ${burn.seriesUsdPerHour.length} hourly buckets, peak ${budgetUsd(peak)} per hour, against a limit pace of ${budgetUsd(burn.paceUsdPerHour)} per hour.`
}

/** True when every plotted hour is above the pace the limit allows. */
export function burnIsOverPace(burn: BudgetBurn): boolean {
  return burn.seriesUsdPerHour.every((value) => value >= burn.paceUsdPerHour)
}
