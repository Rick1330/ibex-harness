import { describe, expect, it } from "vitest"

import { bucketRangeLabel } from "../app/lib/timeseries-buckets"

describe("bucketRangeLabel", () => {
  it("includes the start date and omits the date on a same-day end", () => {
    expect(bucketRangeLabel("2026-10-30T00:00:00.000Z", "15m")).toBe(
      "30 Oct 2026, 00:00 UTC–00:15 UTC",
    )
  })

  it("keeps consecutive daily buckets distinguishable", () => {
    const first = bucketRangeLabel("2026-10-30T00:00:00.000Z", "1d")
    const second = bucketRangeLabel("2026-10-31T00:00:00.000Z", "1d")
    expect(first).toBe("30 Oct 2026, 00:00 UTC–31 Oct 2026, 00:00 UTC")
    expect(second).toBe("31 Oct 2026, 00:00 UTC–01 Nov 2026, 00:00 UTC")
    expect(first).not.toBe(second)
  })

  it("shows the end date when a bucket crosses UTC midnight", () => {
    expect(bucketRangeLabel("2026-10-30T23:00:00.000Z", "1h")).toBe(
      "30 Oct 2026, 23:00 UTC–31 Oct 2026, 00:00 UTC",
    )
  })

  it("falls back to the start stamp for an unknown bucket width", () => {
    expect(bucketRangeLabel("2026-10-30T00:00:00.000Z", "7m")).toBe(
      "30 Oct 2026, 00:00 UTC bucket",
    )
  })
})
