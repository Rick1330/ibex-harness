import {
  DRIFT_SEVERITY_LABELS,
  DRIFT_STATE_LABELS,
  driftAgentOptions,
  driftComparison,
  driftOwnerOptions,
  driftSignals,
  filterDriftSignals,
  sortDriftSignals,
  type DriftComparison,
  type DriftComparisonMetric,
  type DriftComparisonPoint,
  type DriftSeverity,
  type DriftSignal,
} from "./drift-preview"
import type { DriftListState } from "./govern-query"

/**
 * Presentation model for the Drift index (board 42).
 *
 * The board's head is a certified baseline versus the current week: one line
 * chart, a five-metric comparison, and a "likely cause" strip that says
 * "correlation only". The list below it is the signal inbox the surface already
 * carried. Both read fixture data, because no drift read model is served, and the
 * page labels them `Preview · fixtures`.
 *
 * The chart geometry is computed here rather than in the component so it can be
 * unit-tested without a DOM.
 */

export type DriftComparisonRow = {
  metric: string
  baseline: string
  observed: string
  changeLabel: string
  state: DriftComparisonMetric["state"]
  stateLabel: string
}

export function formatComparisonValue(value: number, unit: DriftComparisonMetric["unit"]): string {
  if (unit === "tokens") return Math.round(value).toLocaleString("en-US")
  if (unit === "count") return value.toFixed(1)
  if (unit === "seconds") return `${value.toFixed(1)} s`
  if (unit === "percent") return `${value.toFixed(1)}%`
  return value.toFixed(1)
}

export function driftComparisonRows(comparison: DriftComparison = driftComparison): DriftComparisonRow[] {
  return comparison.metrics.map((metric) => ({
    metric: metric.metric,
    baseline: formatComparisonValue(metric.baseline, metric.unit),
    observed: formatComparisonValue(metric.observed, metric.unit),
    changeLabel: metric.changeLabel,
    state: metric.state,
    stateLabel: metric.state === "drifting" ? "drifting" : "stable",
  }))
}

export type DriftChartGeometry = {
  observedPath: string
  baselinePath: string
  yTicks: { value: number; y: number }[]
  markerX: number | null
  budgetY: number | null
}

/**
 * The plot's height in the SVG's own units, which is also the height the chart
 * element is laid out at. The geometry and the HTML overlay share it so a label
 * can be positioned from the same coordinate as the line it explains.
 */
export const DRIFT_PLOT_HEIGHT = 218

/** The dashed budget rule's y coordinate, in the plot's viewBox. */
export function driftBudgetRuleY(comparison: DriftComparison): number | null {
  return driftChartGeometry(comparison, { height: DRIFT_PLOT_HEIGHT }).budgetY
}

/**
 * The budget label's `top`, as a percentage of the plot, derived from the rule's
 * own y. One value, two renderings: the label cannot drift off its line.
 */
export function driftBudgetLabelTop(comparison: DriftComparison): string | null {
  const y = driftBudgetRuleY(comparison)
  if (y === null) return null
  return `${(y / DRIFT_PLOT_HEIGHT) * 100}%`
}

export type DriftChartOptions = {
  width?: number
  height?: number
  paddingLeft?: number
  paddingRight?: number
  paddingTop?: number
  paddingBottom?: number
  ticks?: number
}

function timestampAt(point: DriftComparisonPoint): number {
  return Date.parse(point.at)
}

/**
 * Plot coordinates for the baseline/observed pair, in a fixed viewBox. Missing
 * or unparseable timestamps collapse to the first index, so a malformed fixture
 * renders a flat line instead of a broken path.
 */
export function driftChartGeometry(
  comparison: DriftComparison = driftComparison,
  options: DriftChartOptions = {},
): DriftChartGeometry {
  const width = options.width ?? 1100
  const height = options.height ?? 240
  const left = options.paddingLeft ?? 58
  const right = options.paddingRight ?? 8
  const top = options.paddingTop ?? 10
  const bottom = options.paddingBottom ?? 22
  const ticks = options.ticks ?? 5
  const points = comparison.points
  const plotWidth = Math.max(1, width - left - right)
  const plotHeight = Math.max(1, height - top - bottom)
  const yMax = Math.max(1, comparison.yMax)

  const y = (value: number): number => top + plotHeight - Math.min(1, Math.max(0, value / yMax)) * plotHeight
  const times = points.map(timestampAt)
  const first = Number.isFinite(times[0]) ? times[0]! : 0
  const last = Number.isFinite(times.at(-1)) ? times.at(-1)! : first
  const span = last - first || 1
  const x = (index: number): number => {
    const time = times[index]
    const fraction = Number.isFinite(time) ? (time! - first) / span : index / Math.max(1, points.length - 1)
    return left + Math.min(1, Math.max(0, fraction)) * plotWidth
  }

  const line = (key: "observed" | "baseline"): string =>
    points.map((point, index) => `${index === 0 ? "M" : "L"}${x(index).toFixed(1)},${y(point[key]).toFixed(1)}`).join(" ")

  const markerTime = comparison.marker ? Date.parse(comparison.marker.at) : Number.NaN
  const markerX = Number.isFinite(markerTime)
    ? left + Math.min(1, Math.max(0, (markerTime - first) / span)) * plotWidth
    : null

  return {
    observedPath: line("observed"),
    baselinePath: line("baseline"),
    yTicks: Array.from({ length: ticks }, (_, index) => {
      const value = Math.round((yMax / (ticks - 1)) * (ticks - 1 - index))
      return { value, y: y(value) }
    }),
    markerX,
    budgetY: comparison.budgetShare === null ? null : y(comparison.budgetShare),
  }
}

export function driftComparisonTone(state: DriftComparisonMetric["state"]): "warn" | "ok" {
  return state === "drifting" ? "warn" : "ok"
}

/** Signals in the URL's filter and order, open first within the sort. */
export function driftSignalRows(state: DriftListState): DriftSignal[] {
  return sortDriftSignals(filterDriftSignals(driftSignals, state), state.sort)
}

export type DriftFacetValue = {
  value: string
  label: string
  count: number
  selected?: boolean
}

export type DriftFacet = {
  field: string
  label: string
  values: DriftFacetValue[]
  bars?: boolean
}

function countWith(state: DriftListState, patch: Partial<DriftListState>): DriftSignal[] {
  return driftSignals.filter((signal) => filterDriftSignals([signal], { ...state, ...patch }).length > 0)
}

export function driftFacets(state: DriftListState): DriftFacet[] {
  const stateValues = (["open", "acknowledged", "snoozed", "expected", "resolved"] as const).map((entry) => ({
    value: entry,
    label: DRIFT_STATE_LABELS[entry],
    count: countWith(state, { state: entry }).length,
    selected: state.state === entry,
  })).filter((entry) => entry.count > 0 || entry.selected)

  const severityValues = (["critical", "warning", "info"] as DriftSeverity[]).map((entry) => ({
    value: entry,
    label: DRIFT_SEVERITY_LABELS[entry],
    count: countWith(state, { severity: entry }).length,
    selected: state.severity === entry,
  })).filter((entry) => entry.count > 0 || entry.selected)

  const ownerValues = driftOwnerOptions()
    .map((owner) => ({
      value: owner,
      label: owner,
      count: countWith(state, { owner }).length,
      selected: state.owner === owner,
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  const agentValues = driftAgentOptions()
    .map((agent) => ({
      value: agent.id,
      label: agent.label,
      count: countWith(state, { agent: agent.id }).length,
      selected: state.agent === agent.id,
    }))
    .filter((entry) => entry.count > 0 || entry.selected)

  return [
    { field: "state", label: "State", values: stateValues, bars: true },
    { field: "severity", label: "Severity", values: severityValues, bars: true },
    { field: "owner", label: "Owner", values: ownerValues, bars: true },
    { field: "agent", label: "Agent", values: agentValues, bars: true },
  ]
}

export type DriftStats = {
  open: number
  acknowledged: number
  critical: number
  unowned: number
}

export function driftStats(rows: DriftSignal[]): DriftStats {
  return {
    open: rows.filter((row) => row.state === "open").length,
    acknowledged: rows.filter((row) => row.state === "acknowledged").length,
    critical: rows.filter((row) => row.severity === "critical").length,
    unowned: rows.filter((row) => row.owner === null).length,
  }
}
