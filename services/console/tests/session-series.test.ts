import { describe, expect, it } from "vitest"

import { sessionSeries, sessionSeriesSummary } from "../app/lib/session-content"
import type { OperatorTimeseries } from "../shared/operator/contracts"

const FROM = "2026-11-02T12:00:00Z"
const TO = "2026-11-02T15:00:00Z"

function sessionsWindow(coversFrom: string | null = null): OperatorTimeseries {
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
        unit: "sessions",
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
})
