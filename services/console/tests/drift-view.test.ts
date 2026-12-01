import { describe, expect, it } from "vitest"

import {
  DRIFT_PLOT_HEIGHT,
  driftBudgetLabelTop,
  driftBudgetRuleY,
  driftChartGeometry,
  driftComparisonRows,
  driftFacets,
  driftSignalRows,
  driftStats,
  formatComparisonValue,
} from "../app/lib/drift-view"
import { driftComparison, driftSignals } from "../app/lib/drift-preview"
import { DRIFT_LIST_DEFAULT, parseDriftListQuery } from "../app/lib/govern-query"

describe("drift view", () => {
  it("formats each metric in its own unit", () => {
    expect(formatComparisonValue(2410, "tokens")).toBe("2,410")
    expect(formatComparisonValue(0.8, "count")).toBe("0.8")
    expect(formatComparisonValue(3.2, "seconds")).toBe("3.2 s")
    expect(formatComparisonValue(1.1, "percent")).toBe("1.1%")
    expect(formatComparisonValue(1.4, "calls")).toBe("1.4")
  })

  it("keeps the board's five comparison rows in order", () => {
    const rows = driftComparisonRows()
    expect(rows).toHaveLength(driftComparison.metrics.length)
    expect(rows.map((row) => row.metric)).toEqual([
      "Recall packed tokens / turn",
      "Memories inserted / session",
      "Median latency",
      "Error rate",
      "Tool calls / turn",
    ])
    expect(rows[0]).toMatchObject({ baseline: "2,410", observed: "3,096", changeLabel: "+28%", stateLabel: "drifting" })
  })

  it("plots both series inside the viewBox", () => {
    const geometry = driftChartGeometry(driftComparison)
    expect(geometry.observedPath.startsWith("M")).toBe(true)
    expect(geometry.baselinePath.startsWith("M")).toBe(true)
    expect(geometry.observedPath).not.toContain("NaN")
    expect(geometry.baselinePath).not.toContain("NaN")
    for (const match of geometry.observedPath.matchAll(/[ML]([\d.]+),([\d.]+)/g)) {
      expect(Number(match[1])).toBeGreaterThanOrEqual(58)
      expect(Number(match[1])).toBeLessThanOrEqual(1092)
      expect(Number(match[2])).toBeGreaterThanOrEqual(10)
      expect(Number(match[2])).toBeLessThanOrEqual(218)
    }
    expect(geometry.yTicks).toHaveLength(5)
    expect(geometry.yTicks[0]!.value).toBe(driftComparison.yMax)
    expect(geometry.yTicks.at(-1)!.value).toBe(0)
  })

  it("places the directive marker inside the window, not off the edge", () => {
    const geometry = driftChartGeometry(driftComparison)
    expect(geometry.markerX).not.toBeNull()
    expect(geometry.markerX!).toBeGreaterThan(58)
    expect(geometry.markerX!).toBeLessThan(1092)
    expect(geometry.budgetY).not.toBeNull()
  })

  it("puts the budget label on the budget line's own coordinate", () => {
    const y = driftBudgetRuleY(driftComparison)
    const top = driftBudgetLabelTop(driftComparison)
    expect(y).not.toBeNull()
    expect(top).not.toBeNull()

    // The label is positioned as a percentage of the plot; converting it back has
    // to land on the y of the dashed rule, in the plot's own units.
    const backToY = (Number.parseFloat(top!) / 100) * DRIFT_PLOT_HEIGHT
    expect(backToY).toBeCloseTo(y!, 6)
    expect(Number.parseFloat(top!)).toBeGreaterThanOrEqual(0)
    expect(Number.parseFloat(top!)).toBeLessThanOrEqual(100)
  })

  it("has no label when the comparison records no budget share", () => {
    const withoutBudget = { ...driftComparison, budgetShare: null }
    expect(driftBudgetRuleY(withoutBudget)).toBeNull()
    expect(driftBudgetLabelTop(withoutBudget)).toBeNull()
  })

  it("returns the URL's filter and order", () => {
    const defaults = driftSignalRows(DRIFT_LIST_DEFAULT)
    expect(defaults.length).toBeGreaterThan(0)
    expect(defaults.every((signal) => signal.state === "open" || signal.state === "acknowledged")).toBe(true)

    const critical = driftSignalRows(parseDriftListQuery({ severity: "critical" }))
    expect(critical.every((signal) => signal.severity === "critical")).toBe(true)

    const all = driftSignalRows(parseDriftListQuery({ state: "all" }))
    expect(all.length).toBe(driftSignals.length)
  })

  it("builds facets whose values are URL-backed", () => {
    const facets = driftFacets(parseDriftListQuery({ severity: "warning" }))
    expect(facets.map((facet) => facet.field)).toEqual(["state", "severity", "owner", "agent"])
    expect(facets[1]!.values.find((value) => value.value === "warning")?.selected).toBe(true)
  })

  it("summarises the rows it was given, not the whole fixture", () => {
    const open = driftSignalRows(DRIFT_LIST_DEFAULT)
    const stats = driftStats(open)
    expect(stats.open + stats.acknowledged).toBe(open.length)
    expect(stats.critical).toBe(open.filter((signal) => signal.severity === "critical").length)
    expect(stats.unowned).toBe(open.filter((signal) => signal.owner === null).length)
  })
})
