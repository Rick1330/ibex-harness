import { describe, expect, it } from "vitest"

import { foldRunSeries, seriesOverlapsWindow } from "../app/lib/run-series"
import type { ProposedTimeseries } from "../app/lib/v2-contracts"

const FROM = "2026-11-23T12:00:00Z"
const TO = "2026-11-23T15:00:00Z"

function series(overrides: Partial<ProposedTimeseries> = {}): ProposedTimeseries {
  return {
    from: FROM,
    to: TO,
    sampled: false,
    series: [
      {
        key: "runs",
        label: "Runs",
        unit: "runs",
        bucket: "1h",
        points: [
          { at: "2026-11-23T12:00:00Z", value: 10, complete: true },
          { at: "2026-11-23T13:00:00Z", value: 6, complete: true },
          { at: "2026-11-23T14:00:00Z", value: 4, complete: false },
        ],
      },
      {
        key: "errors",
        label: "Errored",
        unit: "runs",
        bucket: "1h",
        points: [
          { at: "2026-11-23T12:00:00Z", value: 1, complete: true },
          { at: "2026-11-23T13:00:00Z", value: 0, complete: true },
          { at: "2026-11-23T14:00:00Z", value: 2, complete: false },
        ],
      },
    ],
    ...overrides,
  }
}

describe("run series fold", () => {
  it("draws the error share inside the bar, not on a second axis", () => {
    const folded = foldRunSeries(series())
    expect(folded.buckets.map((bucket) => [bucket.total, bucket.ok, bucket.error])).toEqual([
      [10, 9, 1],
      [6, 6, 0],
      [4, 2, 2],
    ])
    expect(folded.maximum).toBe(10)
    expect(folded.totals).toEqual({ ok: 17, error: 3, total: 20 })
  })

  it("names the bucket that is still filling instead of drawing the drop as a decline", () => {
    const folded = foldRunSeries(series())
    expect(folded.endsAt).toBe("2026-11-23T14:00:00Z")
    expect(folded.bucket).toBe("1h")
    expect(folded.sampled).toBe(false)
  })

  it("clamps an impossible error count rather than drawing a negative ok segment", () => {
    const folded = foldRunSeries(
      series({
        series: [
          { key: "runs", label: "Runs", unit: "runs", bucket: "1h", points: [{ at: FROM, value: 2, complete: true }] },
          { key: "errors", label: "Errored", unit: "runs", bucket: "1h", points: [{ at: FROM, value: 5, complete: true }] },
        ],
      }),
    )
    expect(folded.buckets[0]).toEqual({ at: FROM, total: 2, ok: 0, error: 2, complete: true })
  })

  it("returns an empty fold rather than a zero-maximum series when no bucket was returned", () => {
    const folded = foldRunSeries({ from: FROM, to: TO, sampled: true, series: [] })
    expect(folded.buckets).toEqual([])
    expect(folded.maximum).toBe(0)
    expect(folded.endsAt).toBeNull()
    expect(folded.sampled).toBe(true)
  })

  it("reports whether a selected window contains any bucket", () => {
    const folded = foldRunSeries(series())
    expect(seriesOverlapsWindow(folded, null, null)).toBe(true)
    expect(seriesOverlapsWindow(folded, "2026-11-23T12:30:00Z", "2026-11-23T13:30:00Z")).toBe(true)
    expect(seriesOverlapsWindow(folded, "2026-11-20T00:00:00Z", "2026-11-21T00:00:00Z")).toBe(false)
  })
})
