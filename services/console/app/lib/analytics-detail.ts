import type { Dimension } from "@/lib/analytics-preview"
import type { AnalyticsAgentRow, AnalyticsHourPoint, AnalyticsRangeTotals, AnalyticsSurface } from "@/lib/analytics-content"

/**
 * Presentation helpers for board 44.
 *
 * Pure: every label and derived figure the analytics page prints comes from here,
 * so "30 d" in the KPI label and the window the totals cover cannot drift apart,
 * and the arithmetic is unit-tested without a DOM.
 */

export type AnalyticsKpiTone = "neutral" | "ok" | "warn" | "crit"

export type AnalyticsKpi = {
  id: string
  label: string
  value: string
  delta?: string
  deltaTone?: AnalyticsKpiTone
  helper?: string
}

const RANGE_SHORT: Record<string, string> = { "7d": "7 d", "14d": "14 d", "30d": "30 d" }

export function rangeShortLabel(range: string): string {
  return RANGE_SHORT[range] ?? range
}

export function formatTokens(tokens: number): string {
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M`
  if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}K`
  return String(tokens)
}

export function formatSpendUsd(value: number): string {
  return `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
}

/** Board table and KPI voice: one decimal of seconds. */
export function formatLatencySeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`
}

/** Axis voice: exact milliseconds with a thousands separator. */
export function formatLatencyMs(ms: number): string {
  return `${ms.toLocaleString("en-US")} ms`
}

function signedPercent(value: number): string {
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value)}%`
}

export function costPerSession(totals: AnalyticsRangeTotals): number {
  return totals.sessions > 0 ? totals.spendUsd / totals.sessions : 0
}

export function analyticsKpis(totals: AnalyticsRangeTotals, range: string): AnalyticsKpi[] {
  const span = rangeShortLabel(range)
  return [
    {
      id: "spend",
      label: `Spend, ${span}`,
      value: formatSpendUsd(totals.spendUsd),
      delta: signedPercent(totals.deltas.spendPercent),
      deltaTone: "neutral",
    },
    {
      id: "tokens",
      label: `Tokens, ${span}`,
      value: formatTokens(totals.tokens),
      delta: signedPercent(totals.deltas.tokensPercent),
      deltaTone: "neutral",
    },
    {
      id: "p95",
      label: "p95 latency",
      value: formatLatencySeconds(totals.p95Ms),
      delta: `${totals.deltas.latencySeconds > 0 ? "+" : "−"}${Math.abs(totals.deltas.latencySeconds).toFixed(1)} s`,
      deltaTone: totals.deltas.latencySeconds > 0 ? "warn" : "ok",
      helper: `${span} window · whole proxy path`,
    },
    {
      id: "cost_per_session",
      label: "Cost per session",
      value: `$${costPerSession(totals).toFixed(2)}`,
      helper: `${totals.sessions.toLocaleString("en-US")} sessions in the range`,
    },
    {
      id: "memory_share",
      label: "Memory share of prompt",
      value: `${totals.memorySharePercent}%`,
      delta: `${totals.deltas.memoryPoints > 0 ? "+" : "−"}${Math.abs(totals.deltas.memoryPoints)} pt`,
      deltaTone: totals.deltas.memoryPoints > 0 ? "warn" : "neutral",
    },
  ]
}

export type AnalyticsAgentView = {
  id: string
  agent: string
  initial: string
  sessionsLabel: string
  tokensLabel: string
  spendLabel: string
  latencyLabel: string
}

export function analyticsAgentViews(rows: AnalyticsAgentRow[]): AnalyticsAgentView[] {
  return rows.map((row) => ({
    id: row.id,
    agent: row.agent,
    initial: row.initial,
    sessionsLabel: row.sessions.toLocaleString("en-US"),
    tokensLabel: formatTokens(row.tokens),
    spendLabel: formatSpendUsd(row.spendUsd),
    latencyLabel: formatLatencySeconds(row.p95Ms),
  }))
}

/** The first column's header follows the selected grouping. */
export const ANALYTICS_DIMENSION_HEADERS: Record<Dimension, string> = {
  agent: "Agent",
  model: "Model",
  provider: "Provider",
}

/** The board's token axis: 0–19 million in the board's five marks. */
export const ANALYTICS_TOKEN_Y_TICKS = [
  { value: 19, label: "19" },
  { value: 14, label: "14" },
  { value: 9, label: "9" },
  { value: 5, label: "5" },
  { value: 0, label: "0" },
]

/** The board's latency axis, labelled in milliseconds. */
export const ANALYTICS_LATENCY_Y_TICKS = [
  { value: 4114, label: "4,114 ms" },
  { value: 3086, label: "3,086 ms" },
  { value: 2057, label: "2,057 ms" },
  { value: 1029, label: "1,029 ms" },
  { value: 0, label: "0 ms" },
]

/** Every six hours across the 24-hour window the charts plot. */
export const ANALYTICS_X_TICKS = ["09:00", "15:00", "21:00", "03:00", "09:00"]

export function tokenSeries(hours: AnalyticsHourPoint[]) {
  return [
    { key: "input", label: "input", values: hours.map((point) => point.inputTokensM), tone: "viz-1" as const },
    { key: "output", label: "output", values: hours.map((point) => point.outputTokensM), tone: "viz-2" as const },
  ]
}

export function latencySeries(hours: AnalyticsHourPoint[]) {
  return [
    { key: "p50", label: "p50", values: hours.map((point) => point.p50Ms), tone: "viz-1" as const },
    { key: "p95", label: "p95", values: hours.map((point) => point.p95Ms), tone: "viz-3" as const },
  ]
}

export function tokensChartLabel(hours: AnalyticsHourPoint[]): string {
  const peak = hours.reduce((max, point) => Math.max(max, point.inputTokensM + point.outputTokensM), 0)
  return `Tokens over the last 24 hours, input and output: ${hours.length} hourly buckets, peak ${peak.toFixed(1)} million tokens in an hour.`
}

export function latencyChartLabel(hours: AnalyticsHourPoint[]): string {
  const peak = hours.reduce((max, point) => Math.max(max, point.p95Ms), 0)
  return `Latency over the last 24 hours, p50 and p95: ${hours.length} hourly buckets, peak p95 ${formatLatencyMs(peak)}.`
}

/** Which groupings the fixture actually models. */
export function dimensionModelled(dimension: Dimension): boolean {
  return dimension === "agent"
}

export function analyticsTotalSpend(surface: AnalyticsSurface): number {
  return surface.agents.reduce((sum, row) => sum + row.spendUsd, 0)
}
