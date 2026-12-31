import { describe, expect, it } from "vitest"

import {
  sessionBucketReadout,
  sessionSeries,
  sessionSeriesSummary,
  type SessionBucket,
} from "../app/lib/session-content"
import type { OperatorTimeseries } from "../shared/operator/contracts"

const FROM = "2026-11-02T12:00:00Z"
const TO = "2026-11-02T15:00:00Z"

function sessionsWindow(coversFrom: string = FROM): OperatorTimeseries {
  return {
    schema_version: "operator.timeseries.read.v1",
    metric: "sessions",
    bucket: "1h",
    sampled: false,
    sample_reason: null,
    from: FROM,
    to: TO,
    observed_at: TO,
    series: [
      {
        key: "sessions",
        label: "Sessions",
        unit: "count",
        bucket: "1h",
        covers_from: coversFrom,
        points: [
          { at: "2026-11-02T12:00:00Z", value: 1, n: 2, complete: true },
          { at: "2026-11-02T13:00:00Z", value: 1, n: 2, complete: true },
          { at: "2026-11-02T14:00:00Z", value: 1, n: 2, complete: true },
        ],
      },
    ],
  }
}

describe("sessions-over-time summary", () => {
  it("calls the sum a count across buckets, not a distinct session total", () => {
    // One session active in three buckets contributes three to the sum; the
    // chart cannot know whether it was one session or three.
    const summary = sessionSeriesSummary(sessionSeries(sessionsWindow()))

    expect(summary).toContain("peak 1 per bucket")
    expect(summary).toContain("3 counted across buckets, not distinct sessions")
    expect(summary).not.toContain("3 sessions")
  })

  it("keeps the retention gap explicit instead of counting the gap as zero sessions", () => {
    const folded = sessionSeries(sessionsWindow("2026-11-02T13:00:00Z"))

    expect(folded.buckets.map((bucket) => bucket.covered)).toEqual([false, true, true])
    expect(sessionSeriesSummary(folded)).toContain(
      "Retention begins at 2026-11-02T13:00:00Z; earlier buckets are a gap, not zero sessions.",
    )
  })

  it("calls the window cut when retention begins after its start and no leading bucket came back", () => {
    const window = sessionsWindow("2026-11-02T13:00:00Z")
    const cut: OperatorTimeseries = {
      ...window,
      series: window.series.map((entry) => ({ ...entry, points: entry.points.slice(1) })),
    }

    const folded = sessionSeries(cut)
    expect(folded.buckets.every((bucket) => bucket.covered)).toBe(true)
    expect(sessionSeriesSummary(folded)).toContain(
      "Retention begins at 2026-11-02T13:00:00Z; earlier buckets are a gap, not zero sessions.",
    )
  })

  it("announces a selected bucket's range, session count and single-series state", () => {
    const summary = sessionSeries(sessionsWindow())
    expect(sessionBucketReadout(null, "1h")).toBe("Select a bucket to inspect · use Left and Right arrow keys")
    expect(sessionBucketReadout(summary.buckets[0]!, "1h")).toBe(
      "02 Nov 2026, 12:00 UTC–13:00 UTC · 1 session · covered",
    )
    const folded = sessionSeries(sessionsWindow("2026-11-02T13:00:00Z"))
    expect(sessionBucketReadout(folded.buckets[0]!, "1h")).toBe(
      "02 Nov 2026, 12:00 UTC–13:00 UTC · gap before retention",
    )
    expect(sessionBucketReadout(summary.buckets[1]!, "1h")).not.toContain("error")
    const base = summary.buckets[1]!
    expect(sessionBucketReadout({ ...base, value: 3, status: "partial" } as SessionBucket, "1h")).toBe(
      "02 Nov 2026, 13:00 UTC–14:00 UTC · 3 sessions · partial bucket",
    )
    expect(sessionBucketReadout({ ...base, value: 2, status: "still-open" } as SessionBucket, "1h")).toBe(
      "02 Nov 2026, 13:00 UTC–14:00 UTC · 2 sessions · still open",
    )
  })

  it("calls a finished clipped bucket partial instead of still open", () => {
    const window = sessionsWindow()
    const clipped: OperatorTimeseries = {
      ...window,
      from: "2026-11-02T12:05:00Z",
      to: "2026-11-02T12:10:00Z",
      observed_at: "2026-11-02T18:00:00Z",
      series: window.series.map((entry) => ({
        ...entry,
        points: [{ at: "2026-11-02T12:00:00Z", value: 1, n: 2, complete: false }],
      })),
    }

    const folded = sessionSeries(clipped)
    expect(folded.buckets[0]?.status).toBe("partial")
    const summary = sessionSeriesSummary(folded)
    expect(summary).toContain("The bucket at 2026-11-02T12:00:00Z is partial.")
    expect(summary).not.toContain("still open")
  })
})
