import { describe, expect, it } from "vitest"
import { ANALYTICS_FIXTURE, readLiveAnalyticsSurface } from "../app/lib/analytics-content"
import {
  ANALYTICS_DIMENSION_HEADERS,
  ANALYTICS_LATENCY_Y_TICKS,
  analyticsAgentViews,
  analyticsKpis,
  analyticsTotalSpend,
  costPerSession,
  dimensionModelled,
  formatLatencyMs,
  formatLatencySeconds,
  formatSpendUsd,
  formatTokens,
  latencyChartLabel,
  latencySeries,
  rangeShortLabel,
  tokenAxis,
  tokenBarHeight,
  tokenSeries,
  tokensChartLabel,
} from "../app/lib/analytics-detail"

describe("analytics formatting", () => {
  it("speaks in the board's units", () => {
    expect(formatTokens(31_000_000)).toBe("31.0M")
    expect(formatTokens(14_480_000)).toBe("14.5M")
    expect(formatTokens(900)).toBe("900")
    expect(formatSpendUsd(2551)).toBe("$2,551")
    expect(formatLatencySeconds(3100)).toBe("3.1 s")
    expect(formatLatencyMs(4114)).toBe("4,114 ms")
    expect(rangeShortLabel("30d")).toBe("30 d")
  })
})

describe("analytics KPI row", () => {
  it("matches the board's five figures for the 30-day window", () => {
    const kpis = analyticsKpis(ANALYTICS_FIXTURE.ranges["30d"], "30d")
    expect(kpis.map((kpi) => kpi.label)).toEqual([
      "Spend, 30 d",
      "Tokens, 30 d",
      "p95 latency",
      "Cost per session",
      "Memory share of prompt",
    ])
    expect(kpis.map((kpi) => kpi.value)).toEqual(["$2,551", "31.0M", "3.1 s", "$0.19", "18%"])
    expect(kpis.map((kpi) => kpi.delta)).toEqual(["+6%", "+4%", "−0.3 s", undefined, "+2 pt"])
  })

  it("derives cost per session from the same totals it prints", () => {
    for (const totals of Object.values(ANALYTICS_FIXTURE.ranges)) {
      expect(costPerSession(totals).toFixed(2)).toBe("0.19")
    }
  })

  it("tones a slower p95 as a warning and a faster one as good", () => {
    const fast = analyticsKpis(ANALYTICS_FIXTURE.ranges["30d"], "30d").find((kpi) => kpi.id === "p95")
    expect(fast?.deltaTone).toBe("ok")
    const slow = analyticsKpis(
      {
        ...ANALYTICS_FIXTURE.ranges["30d"],
        deltas: { ...ANALYTICS_FIXTURE.ranges["30d"].deltas, latencySeconds: 0.4 },
      },
      "30d",
    ).find((kpi) => kpi.id === "p95")
    expect(slow?.deltaTone).toBe("warn")
    expect(slow?.delta).toBe("+0.4 s")
  })
})

describe("analytics series", () => {
  it("plots 24 hourly buckets with the board's two series each", () => {
    const hours = ANALYTICS_FIXTURE.hours
    expect(hours).toHaveLength(24)
    expect(tokenSeries(hours).map((series) => [series.label, series.values.length])).toEqual([
      ["input", 24],
      ["output", 24],
    ])
    expect(latencySeries(hours).map((series) => series.label)).toEqual(["p50", "p95"])
    expect(latencySeries(hours)[1]?.tone).toBe("viz-3")
  })

  it("keeps every plotted value inside the axis it is drawn against", () => {
    const tokenMax = tokenAxis(ANALYTICS_FIXTURE.hours).max
    const latencyMax = ANALYTICS_LATENCY_Y_TICKS[0]!.value
    for (const point of ANALYTICS_FIXTURE.hours) {
      expect(point.inputTokensM + point.outputTokensM).toBeLessThanOrEqual(tokenMax)
      expect(point.p95Ms).toBeLessThanOrEqual(latencyMax)
      expect(point.p50Ms).toBeLessThanOrEqual(point.p95Ms)
    }
  })

  it("scales the token axis to the stacked peak, so the bar is not shrunk", () => {
    const hours = ANALYTICS_FIXTURE.hours
    const peak = hours.reduce(
      (highest, point) => Math.max(highest, point.inputTokensM + point.outputTokensM),
      0,
    )
    // The peak hour the board drew: 17.4M input + 5.6M output.
    expect(peak).toBeCloseTo(23, 5)

    const axis = tokenAxis(hours)
    expect(axis.max).toBeGreaterThanOrEqual(peak)
    expect(axis.ticks[0]!.value).toBe(axis.max)
    expect(axis.ticks.at(-1)!.value).toBe(0)

    const peakHour = hours.find(
      (point) => point.inputTokensM + point.outputTokensM === peak,
    )!
    const input = tokenBarHeight(peakHour.inputTokensM, axis.max)
    const output = tokenBarHeight(peakHour.outputTokensM, axis.max)
    expect(input + output).toBeLessThanOrEqual(100)
    expect(input + output).toBeCloseTo((peak / axis.max) * 100, 5)
  })

  it("describes the plot in words a screen reader can use", () => {
    expect(tokensChartLabel(ANALYTICS_FIXTURE.hours)).toContain("Tokens over the last 24 hours, input and output")
    expect(latencyChartLabel(ANALYTICS_FIXTURE.hours)).toContain("peak p95")
  })
})

describe("analytics breakdown", () => {
  it("labels the first column by the requested grouping", () => {
    expect(ANALYTICS_DIMENSION_HEADERS.agent).toBe("Agent")
    expect(ANALYTICS_DIMENSION_HEADERS.model).toBe("Model")
    expect(dimensionModelled("agent")).toBe(true)
    expect(dimensionModelled("model")).toBe(false)
    expect(dimensionModelled("provider")).toBe(false)
  })

  it("renders the board's four agent rows with their figures", () => {
    const views = analyticsAgentViews(ANALYTICS_FIXTURE.agents)
    expect(views.map((view) => view.agent)).toEqual([
      "Support Concierge",
      "Order Triage",
      "Refund Reviewer",
      "Billing Helper",
    ])
    expect(views[0]).toMatchObject({
      sessionsLabel: "1,284",
      tokensLabel: "14.2M",
      spendLabel: "$1,204",
      latencyLabel: "3.1 s",
    })
  })

  it("says in one number what the rows spend, without claiming it is the range total", () => {
    expect(analyticsTotalSpend(ANALYTICS_FIXTURE)).toBe(2455)
    expect(analyticsTotalSpend(ANALYTICS_FIXTURE)).toBeLessThan(ANALYTICS_FIXTURE.ranges["30d"].spendUsd)
  })
})

describe("analytics live read", () => {
  it("fails closed because no route is served", async () => {
    await expect(readLiveAnalyticsSurface()).rejects.toThrow(/design-only/)
  })
})
