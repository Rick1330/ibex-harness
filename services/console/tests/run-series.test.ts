import { describe, expect, it } from "vitest"

import {
  exploreSeriesWindow,
  foldRunSeries,
  runSeriesSummary,
  seriesOverlapsWindow,
} from "../app/lib/run-series"
import type { OperatorTimeseries } from "../shared/operator/contracts"
import { serializeLiveTimeseriesQuery } from "../shared/operator/timeseries-query"

const FROM = "2026-11-23T12:00:00Z"
const TO = "2026-11-23T15:00:00Z"

function series(overrides: Partial<OperatorTimeseries> = {}): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "runs",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: FROM,
    to: TO,
    observed_at: "2026-11-23T15:05:00Z",
    series: [
      {
        key: "runs",
        label: "Runs",
        unit: "runs",
        bucket: "1h",
        covers_from: null,
        points: [
          { at: "2026-11-23T12:00:00Z", value: 10, n: 10, complete: true },
          { at: "2026-11-23T13:00:00Z", value: 6, n: 6, complete: true },
          { at: "2026-11-23T14:00:00Z", value: 4, n: 4, complete: false },
        ],
      },
      {
        key: "errors",
        label: "Errored",
        unit: "runs",
        bucket: "1h",
        covers_from: null,
        points: [
          { at: "2026-11-23T12:00:00Z", value: 1, n: 1, complete: true },
          { at: "2026-11-23T13:00:00Z", value: 0, n: 0, complete: true },
          { at: "2026-11-23T14:00:00Z", value: 2, n: 2, complete: false },
        ],
      },
    ],
    ...overrides,
  }
}

describe("explore chart window", () => {
  function request(range: { from: string | null; to: string | null }) {
    return serializeLiveTimeseriesQuery({ metric: "runs", ...exploreSeriesWindow(range), bucket: null })
  }

  it("sends whichever bound exists and lets the API fill the other", () => {
    const onlyFrom = request({ from: FROM, to: null })
    expect(onlyFrom.get("from")).toBe(FROM)
    expect(onlyFrom.get("to")).toBeNull()

    const onlyTo = request({ from: null, to: TO })
    expect(onlyTo.get("to")).toBe(TO)
    expect(onlyTo.get("from")).toBeNull()

    const neither = request({ from: null, to: null })
    expect(neither.get("from")).toBeNull()
    expect(neither.get("to")).toBeNull()
  })
})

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
    /* Observed inside the 14:00 bucket, so the last bar has not elapsed. */
    const folded = foldRunSeries(series({ observed_at: "2026-11-23T14:30:00Z" }))
    expect(folded.endsAt).toBe("2026-11-23T14:00:00Z")
    expect(folded.buckets.at(-1)?.status).toBe("still-open")
    expect(folded.bucket).toBe("1h")
    expect(folded.sampled).toBe(false)
    expect(folded.sampleReason).toBeNull()
  })

  it("calls a finished clipped bucket partial instead of still open", () => {
    const folded = foldRunSeries(
      series({
        from: "2026-11-23T12:05:00Z",
        to: "2026-11-23T12:10:00Z",
        observed_at: "2026-11-23T18:00:00Z",
        series: [
          {
            key: "runs",
            label: "Runs",
            unit: "runs",
            bucket: "1h",
            covers_from: null,
            points: [{ at: "2026-11-23T12:00:00Z", value: 3, n: 3, complete: false }],
          },
          {
            key: "errors",
            label: "Errored",
            unit: "runs",
            bucket: "1h",
            covers_from: null,
            points: [{ at: "2026-11-23T12:00:00Z", value: 1, n: 1, complete: false }],
          },
        ],
      }),
    )
    expect(folded.buckets.map((bucket) => bucket.status)).toEqual(["partial"])
    expect(folded.endsAt).toBeNull()
    const summary = runSeriesSummary(folded, "Runs over time")
    expect(summary).toContain("The bucket at 2026-11-23T12:00:00Z is partial.")
    expect(summary).not.toContain("still open")
  })

  it("reports a fully covered bucket complete and adds no status clause", () => {
    const folded = foldRunSeries(
      series({
        series: series().series.map((entry) => ({
          ...entry,
          points: entry.points.map((point) => ({ ...point, complete: true })),
        })),
      }),
    )
    expect(folded.buckets.map((bucket) => bucket.status)).toEqual(["complete", "complete", "complete"])
    const summary = runSeriesSummary(folded, "Runs over time")
    expect(summary).not.toContain("still open")
    expect(summary).not.toContain("is partial")
  })

  it("clamps an impossible error count rather than drawing a negative ok segment", () => {
    const folded = foldRunSeries(
      series({
        series: [
          {
            key: "runs",
            label: "Runs",
            unit: "runs",
            bucket: "1h",
            covers_from: null,
            points: [{ at: FROM, value: 2, n: 2, complete: true }],
          },
          {
            key: "errors",
            label: "Errored",
            unit: "runs",
            bucket: "1h",
            covers_from: null,
            points: [{ at: FROM, value: 5, n: 5, complete: true }],
          },
        ],
      }),
    )
    expect(folded.buckets[0]).toEqual({
      at: FROM,
      total: 2,
      ok: 0,
      error: 2,
      complete: true,
      covered: true,
      status: "complete",
    })
  })

  it("marks buckets before covers_from as a gap instead of zero runs", () => {
    const folded = foldRunSeries(
      series({
        series: series().series.map((entry) => ({
          ...entry,
          covers_from: "2026-11-23T13:00:00Z",
          points: [
            { at: "2026-11-23T12:00:00Z", value: 0, n: 0, complete: true },
            ...entry.points.slice(1),
          ],
        })),
      }),
    )
    expect(folded.coversFrom).toBe("2026-11-23T13:00:00Z")
    expect(folded.buckets.map((bucket) => bucket.covered)).toEqual([false, true, true])
    expect(folded.buckets[0]?.total).toBe(0)
    expect(folded.maximum).toBe(6)
    expect(folded.totals).toEqual({ ok: 8, error: 2, total: 10 })
  })

  it("calls the window cut when retention begins after its start and no leading bucket came back", () => {
    /* The API omits empty buckets: every returned bucket is covered, yet the
       12:00 hour was never read because retention begins at 13:00. */
    const folded = foldRunSeries(
      series({
        series: series().series.map((entry) => ({
          ...entry,
          covers_from: "2026-11-23T13:00:00Z",
          points: entry.points.slice(1),
        })),
      }),
    )

    expect(folded.buckets.every((bucket) => bucket.covered)).toBe(true)
    expect(runSeriesSummary(folded, "Runs over time")).toContain(
      "Retention begins at 2026-11-23T13:00:00Z; earlier buckets are a gap, not zero runs.",
    )
    expect(runSeriesSummary(foldRunSeries(series()), "Runs over time")).not.toContain("Retention begins")
  })

  it("reports a sampled window with the API's reason", () => {
    const folded = foldRunSeries(series({ sampled: true, sample_reason: "window exceeded 1000 buckets" }))
    expect(folded.sampled).toBe(true)
    expect(folded.sampleReason).toBe("window exceeded 1000 buckets")
  })

  it("returns an empty fold rather than a zero-maximum series when no bucket was returned", () => {
    const folded = foldRunSeries(series({ series: [], sampled: true }))
    expect(folded.buckets).toEqual([])
    expect(folded.maximum).toBe(0)
    expect(folded.endsAt).toBeNull()
    expect(folded.sampled).toBe(true)
  })

  it("reports whether a selected window contains any covered bucket", () => {
    const folded = foldRunSeries(series())
    expect(seriesOverlapsWindow(folded, null, null)).toBe(true)
    expect(seriesOverlapsWindow(folded, "2026-11-23T12:30:00Z", "2026-11-23T13:30:00Z")).toBe(true)
    expect(seriesOverlapsWindow(folded, "2026-11-20T00:00:00Z", "2026-11-21T00:00:00Z")).toBe(false)
  })

  it("does not treat a retention gap as a matching window", () => {
    const folded = foldRunSeries(
      series({
        series: series().series.map((entry) => ({
          ...entry,
          covers_from: "2026-11-23T14:00:00Z",
          points: [
            { at: "2026-11-23T12:00:00Z", value: 0, n: 0, complete: true },
            { at: "2026-11-23T13:00:00Z", value: 0, n: 0, complete: true },
            ...entry.points.slice(2),
          ],
        })),
      }),
    )
    expect(seriesOverlapsWindow(folded, "2026-11-23T12:00:00Z", "2026-11-23T13:30:00Z")).toBe(false)
    expect(seriesOverlapsWindow(folded, "2026-11-23T14:00:00Z", TO)).toBe(true)
  })
})
