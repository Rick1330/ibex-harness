import { describe, expect, it } from "vitest"

import { foldLatencySeries, hasCoveredPoint, latencyEmptyState } from "../app/lib/latency-series"
import type { OperatorTimeseries } from "../shared/operator/contracts"

const FROM = "2026-10-30T12:00:00Z"
const TO = "2026-10-30T15:00:00Z"

function latencyWindow(coversFrom: string | null): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "latency",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: FROM,
    to: TO,
    observed_at: TO,
    series: [
      {
        key: "latency_p50",
        label: "p50",
        unit: "ms",
        bucket: "1h",
        covers_from: coversFrom,
        points: [
          { at: "2026-10-30T12:00:00Z", value: 400, n: 4, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 500, n: 4, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 600, n: 4, complete: true },
        ],
      },
      {
        key: "latency_p95",
        label: "p95",
        unit: "ms",
        bucket: "1h",
        covers_from: coversFrom,
        points: [
          { at: "2026-10-30T12:00:00Z", value: 1_000, n: 4, complete: true },
          { at: "2026-10-30T13:00:00Z", value: 3_000, n: 4, complete: true },
          { at: "2026-10-30T14:00:00Z", value: 2_500, n: 4, complete: true },
        ],
      },
    ],
  }
}

function emptyWindow(coversFrom: string | null): OperatorTimeseries {
  const window = latencyWindow(coversFrom)
  return {
    ...window,
    series: window.series.map((entry) => ({ ...entry, points: [] })),
  }
}

describe("latency series coverage", () => {
  it("reports a covered point when one reading is inside retention", () => {
    const folded = foldLatencySeries(latencyWindow("2026-10-30T13:00:00Z"))

    expect(folded.points.map((point) => point.covered)).toEqual([false, true, true])
    expect(hasCoveredPoint(folded)).toBe(true)
  })

  it("reports no covered point when every reading predates retention, so the panel draws no chart", () => {
    const folded = foldLatencySeries(latencyWindow("2026-10-30T16:00:00Z"))

    expect(folded.points.every((point) => !point.covered)).toBe(true)
    expect(hasCoveredPoint(folded)).toBe(false)
    expect(hasCoveredPoint(null)).toBe(false)
  })
})

describe("latency empty state", () => {
  it("calls a fully covered window with no readings a read that found nothing", () => {
    const folded = foldLatencySeries(emptyWindow("2026-10-30T09:00:00Z"))

    expect(folded.points).toEqual([])
    expect(latencyEmptyState(folded)).toBe("no-readings")
  })

  it("calls a window that starts before retention a retention gap", () => {
    const folded = foldLatencySeries(emptyWindow("2026-10-30T13:00:00Z"))

    expect(folded.points).toEqual([])
    expect(latencyEmptyState(folded)).toBe("retention")
  })

  it("has no empty state when a covered point was reported or the series did not resolve", () => {
    expect(latencyEmptyState(foldLatencySeries(latencyWindow(null)))).toBeNull()
    expect(latencyEmptyState(null)).toBeNull()
  })
})
